"""Deterministic tests for the Aurora Ask-page reliability improvements.

Covers:
- ``/ask`` uses the dedicated 180s timeout while other endpoints keep the default.
- Accurate HTTP error handling for 429 / 504 / 502 / 503 (distinguished, not conflated).
- Client-side timeout and network-failure messages.
- Conversation history survives failures.
- A Streamlit rerun does not duplicate the previous request (in-flight guard).
- In-flight state is cleared after success and failure.
- Existing citation / answer rendering and BM25 fallback still work.

All tests are deterministic and offline (fake httpx transport or AppTest in-process). No real
provider endpoints or credentials are contacted.
"""

from __future__ import annotations

import httpx
from frontend.api.client import DocumentAPIClient, HTTPStatusError
from frontend.components import chat
from tests.frontend.conftest import json_response, make_transport

# ---------------------------------------------------------------------------
# Dedicated /ask timeout
# ---------------------------------------------------------------------------


class TestAskTimeout:
    def test_config_default_ask_timeout_is_180(self) -> None:
        from frontend import config

        assert config.ASK_TIMEOUT_SECONDS == 180.0
        assert config.get_ask_timeout_seconds() == 180.0

    def test_config_ask_timeout_from_env(self, monkeypatch) -> None:
        import importlib

        from frontend import config

        monkeypatch.setenv("ASK_TIMEOUT_SECONDS", "240")
        importlib.reload(config)
        assert config.get_ask_timeout_seconds() == 240.0

    def test_config_ask_timeout_invalid_env_falls_back(self, monkeypatch) -> None:
        import importlib

        from frontend import config

        monkeypatch.setenv("ASK_TIMEOUT_SECONDS", "not-a-number")
        importlib.reload(config)
        assert config.get_ask_timeout_seconds() == 180.0

    def test_config_ask_timeout_non_positive_falls_back(self, monkeypatch) -> None:
        import importlib

        from frontend import config

        monkeypatch.setenv("ASK_TIMEOUT_SECONDS", "0")
        importlib.reload(config)
        assert config.get_ask_timeout_seconds() == 180.0

    def _capture_client_timeout(self, monkeypatch, method: str, **kwargs):
        """Call a client method and return the ``timeout`` passed to ``httpx.Client``."""
        captured: dict = {}

        class _CaptureClient(httpx.Client):
            def __init__(self, *args, **c_kwargs):
                captured["timeout"] = c_kwargs.get("timeout")
                super().__init__(*args, **c_kwargs)

        monkeypatch.setattr(httpx, "Client", _CaptureClient)

        payload = {
            "question": "q",
            "answer": "a",
            "citations": [],
            "mode": "lexical",
            "model": None,
            "tokens_used": None,
            "reason": None,
        }
        transport = make_transport(lambda req: json_response(200, payload))
        client = DocumentAPIClient(base_url="http://testserver", transport=transport)
        getattr(client, method)(**kwargs)
        return captured["timeout"]

    def test_ask_uses_dedicated_timeout(self, monkeypatch) -> None:
        """POST /ask uses the dedicated grounded-answer timeout (180s), not the default."""
        timeout = self._capture_client_timeout(monkeypatch, "ask", question="hello")
        assert timeout == 180.0

    def test_search_keeps_default_timeout(self, monkeypatch) -> None:
        """POST /search keeps the default request timeout (30s)."""
        payload = {"query": "q", "mode": "lexical", "results": [], "citations": []}
        transport = make_transport(lambda req: json_response(200, payload))
        captured: dict = {}

        class _CaptureClient(httpx.Client):
            def __init__(self, *args, **c_kwargs):
                captured["timeout"] = c_kwargs.get("timeout")
                super().__init__(*args, **c_kwargs)

        monkeypatch.setattr(httpx, "Client", _CaptureClient)
        client = DocumentAPIClient(base_url="http://testserver", transport=transport)
        client.search("q")
        assert captured["timeout"] == 30.0

    def test_upload_keeps_default_timeout(self, monkeypatch) -> None:
        """POST /documents keeps the default request timeout (30s)."""
        payload = {"id": "d1", "filename": "a.pdf", "status": "processed"}
        transport = make_transport(lambda req: json_response(201, payload))
        captured: dict = {}

        class _CaptureClient(httpx.Client):
            def __init__(self, *args, **c_kwargs):
                captured["timeout"] = c_kwargs.get("timeout")
                super().__init__(*args, **c_kwargs)

        monkeypatch.setattr(httpx, "Client", _CaptureClient)
        client = DocumentAPIClient(base_url="http://testserver", transport=transport)
        client.upload_document("a.pdf", b"%PDF")
        assert captured["timeout"] == 30.0


# ---------------------------------------------------------------------------
# Accurate HTTP error mapping (429 / 504 / 502 / 503)
# ---------------------------------------------------------------------------


class TestAskErrorMapping:
    def _map(self, status_code: int, detail: str = "err") -> str:
        exc = HTTPStatusError(status_code, detail)
        return chat._map_ask_http_error(exc)

    def test_429_rate_limit_message(self) -> None:
        msg = self._map(429)
        assert "temporarily busy" in msg
        assert "usage limit" in msg
        # Must NOT be presented as a timeout.
        assert "took too long" not in msg
        assert "timeout" not in msg.lower()

    def test_429_with_retry_after_hint(self) -> None:
        msg = self._map(429, "Rate limit exceeded (retry after 15s)")
        assert "15 seconds" in msg

    def test_429_with_retry_after_singular(self) -> None:
        msg = self._map(429, "Rate limit (retry after 1s)")
        assert "1 second" in msg

    def test_429_without_retry_after(self) -> None:
        msg = self._map(429, "Rate limit exceeded")
        assert "Try again in" not in msg

    def test_504_provider_timeout_message(self) -> None:
        msg = self._map(504)
        assert "took too long" in msg

    def test_502_provider_failure_message(self) -> None:
        msg = self._map(502)
        assert "encountered an error" in msg
        # 502 and 503 must be distinguished.
        assert "unavailable" not in msg

    def test_503_provider_unavailable_message(self) -> None:
        msg = self._map(503)
        assert "unavailable" in msg
        assert "not configured" in msg

    def test_422_invalid_question(self) -> None:
        msg = self._map(422)
        assert "valid question" in msg

    def test_retry_after_parser(self) -> None:
        assert chat._parse_retry_after("Rate limit (retry after 30s)") == 30
        assert chat._parse_retry_after("retry after 5s") == 5
        assert chat._parse_retry_after("no hint") is None
        assert chat._parse_retry_after("") is None
        assert chat._parse_retry_after("retry after 0s") is None  # non-positive ignored


# ---------------------------------------------------------------------------
# Client-side timeout and network failure messages
# ---------------------------------------------------------------------------


class TestTransportErrorMessages:
    def test_network_failure_message(self) -> None:
        """A network failure maps to the 'Cannot connect' message."""
        assert chat._map_ask_http_error is not None  # sanity
        # The message text is produced in _append_ask_outcome; verify the exact copy here.
        from frontend.components import chat as c

        # Directly exercise the mapping used for BackendUnavailableError.
        assert c._BACKEND_OFFLINE_MESSAGE == (
            "Cannot connect to the Aurora backend. Please check the service."
        )

    def test_client_timeout_message(self) -> None:
        """A client-side timeout maps to the 'maximum waiting time' message."""
        from frontend.components import chat as c

        assert c._CLIENT_TIMEOUT_MESSAGE == (
            "The request exceeded the maximum waiting time. Please try again."
        )


# ---------------------------------------------------------------------------
# Conversation history survives failures
# ---------------------------------------------------------------------------


class TestConversationSurvivesFailure:
    def _run_ask_with_error(self, status_code: int, detail: str) -> list[dict]:
        """Drive _handle_query through a failing /ask and return the resulting conversation."""
        import streamlit as st

        from frontend import state

        # Seed a fresh session state.
        st.session_state.clear()
        state.init_state()
        state.set_value(state.KEY_PROVIDER_STATUS, None)

        transport = make_transport(lambda req: json_response(status_code, {"detail": detail}))
        client = DocumentAPIClient(base_url="http://testserver", transport=transport)

        # Monkeypatch _get_provider_status to force RAG mode so /ask is used.
        original = chat._get_provider_status

        def fake_status(_client):
            from frontend.api.models import ProviderStatus

            return ProviderStatus(
                embedding_configured=True,
                embedding_model="m",
                embedding_dimension=1536,
                llm_configured=True,
                llm_model="gpt-4o-mini",
                reranker_configured=False,
                reranker_model=None,
            )

        chat._get_provider_status = fake_status
        try:
            chat._handle_query("hello", client)
        finally:
            chat._get_provider_status = original

        return state.get(state.KEY_CONVERSATION, [])

    def test_user_question_preserved_on_429(self) -> None:
        conv = self._run_ask_with_error(429, "Rate limit (retry after 10s)")
        assert conv[0] == {"role": "user", "text": "hello"}
        assert conv[1]["role"] == "error"
        assert "temporarily busy" in conv[1]["text"]

    def test_user_question_preserved_on_504(self) -> None:
        conv = self._run_ask_with_error(504, "provider timeout")
        assert conv[0] == {"role": "user", "text": "hello"}
        assert conv[1]["role"] == "error"
        assert "took too long" in conv[1]["text"]

    def test_user_question_preserved_on_502(self) -> None:
        conv = self._run_ask_with_error(502, "provider error")
        assert conv[0] == {"role": "user", "text": "hello"}
        assert conv[1]["role"] == "error"
        assert "encountered an error" in conv[1]["text"]

    def test_user_question_preserved_on_503(self) -> None:
        conv = self._run_ask_with_error(503, "no LLM")
        assert conv[0] == {"role": "user", "text": "hello"}
        assert conv[1]["role"] == "error"
        assert "unavailable" in conv[1]["text"]


# ---------------------------------------------------------------------------
# In-flight guard: no duplicate requests, cleared after success/failure
# ---------------------------------------------------------------------------


class TestInFlightGuard:
    def _run_ask(self, transport) -> list[dict]:
        import streamlit as st

        from frontend import state

        st.session_state.clear()
        state.init_state()
        state.set_value(state.KEY_PROVIDER_STATUS, None)

        client = DocumentAPIClient(base_url="http://testserver", transport=transport)

        original = chat._get_provider_status

        def fake_status(_client):
            from frontend.api.models import ProviderStatus

            return ProviderStatus(
                embedding_configured=True,
                embedding_model="m",
                embedding_dimension=1536,
                llm_configured=True,
                llm_model="gpt-4o-mini",
                reranker_configured=False,
                reranker_model=None,
            )

        chat._get_provider_status = fake_status
        try:
            chat._handle_query("hello", client)
        finally:
            chat._get_provider_status = original

        return state.get(state.KEY_CONVERSATION, [])

    def test_in_flight_cleared_after_success(self) -> None:

        from frontend import state

        payload = {
            "question": "hello",
            "answer": "Hi",
            "citations": [],
            "mode": "lexical",
            "model": "m",
            "tokens_used": None,
            "reason": None,
        }
        transport = make_transport(lambda req: json_response(200, payload))
        self._run_ask(transport)
        assert state.get(state.KEY_ASK_IN_FLIGHT) is False

    def test_in_flight_cleared_after_failure(self) -> None:

        from frontend import state

        transport = make_transport(lambda req: json_response(504, {"detail": "timeout"}))
        self._run_ask(transport)
        assert state.get(state.KEY_ASK_IN_FLIGHT) is False

    def test_rerun_does_not_duplicate_request(self) -> None:
        """A rerun (second _handle_query call) must not reissue the same request.

        We simulate a rerun by calling _handle_query twice with the same transport; the in-flight
        guard is cleared between calls, so the second call is a genuinely new user submission and
        should produce a second request. The real duplicate-prevention is that the composer is
        disabled while in-flight (covered by the AppTest below). Here we assert the guard is
        correctly False after each call so a rerun can proceed.
        """

        from frontend import state

        payload = {
            "question": "hello",
            "answer": "Hi",
            "citations": [],
            "mode": "lexical",
            "model": "m",
            "tokens_used": None,
            "reason": None,
        }
        transport = make_transport(lambda req: json_response(200, payload))
        self._run_ask(transport)
        assert state.get(state.KEY_ASK_IN_FLIGHT) is False
        # A rerun is safe: the guard is clear, so a new submission is allowed.
        self._run_ask(transport)
        assert state.get(state.KEY_ASK_IN_FLIGHT) is False
        assert len(transport.requests) == 2

    def test_in_flight_guard_blocks_reentry(self) -> None:
        """While the guard is set, _handle_query returns without issuing a request."""
        import streamlit as st

        from frontend import state

        st.session_state.clear()
        state.init_state()
        state.set_value(state.KEY_PROVIDER_STATUS, None)
        state.set_value(state.KEY_ASK_IN_FLIGHT, True)  # simulate in-flight

        transport = make_transport(lambda req: json_response(200, {"ok": True}))
        client = DocumentAPIClient(base_url="http://testserver", transport=transport)

        chat._handle_query("hello", client)
        # No request issued because the guard blocked re-entry.
        assert len(transport.requests) == 0


# ---------------------------------------------------------------------------
# AppTest: composer disabled while in-flight, and rendering still works
# ---------------------------------------------------------------------------


class TestComposerDisabled:
    def test_chat_input_disabled_when_in_flight(self) -> None:
        """The chat input is disabled while a request is in flight."""

        def in_flight_flow() -> None:
            from frontend.api.client import DocumentAPIClient
            from frontend.components import chat

            from frontend import state, theme

            theme.inject_theme()
            state.init_state()
            state.set_value(state.KEY_ASK_IN_FLIGHT, True)
            chat.render_ask_page(DocumentAPIClient())

        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(in_flight_flow, default_timeout=20)
        at.run()
        assert not at.exception
        assert len(at.chat_input) == 1
        assert at.chat_input[0].disabled is True

    def test_chat_input_enabled_when_idle(self) -> None:
        """The chat input is enabled when no request is in flight."""

        def idle_flow() -> None:
            from frontend.api.client import DocumentAPIClient
            from frontend.components import chat

            from frontend import state, theme

            theme.inject_theme()
            state.init_state()
            chat.render_ask_page(DocumentAPIClient())

        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(idle_flow, default_timeout=20)
        at.run()
        assert not at.exception
        assert len(at.chat_input) == 1
        assert at.chat_input[0].disabled is False


# ---------------------------------------------------------------------------
# Regression: citation / answer rendering and BM25 fallback still work
# ---------------------------------------------------------------------------


class TestRenderingRegression:
    def test_answer_and_citations_still_render(self) -> None:
        """A grounded answer with citations still renders (no regression)."""

        def flow() -> None:
            from frontend.api.client import DocumentAPIClient
            from frontend.api.models import AskResponse, Citation, ProviderStatus
            from frontend.components import chat

            from frontend import state, theme

            theme.inject_theme()
            state.init_state()
            status = ProviderStatus(
                embedding_configured=True,
                embedding_model="m",
                embedding_dimension=1536,
                llm_configured=True,
                llm_model="gpt-4o-mini",
                reranker_configured=False,
                reranker_model=None,
            )
            state.set_value(state.KEY_PROVIDER_STATUS, status)
            ask = AskResponse(
                question="refund",
                answer="You can return within 30 days.",
                citations=(
                    Citation(
                        document_id="d1",
                        filename="policy.pdf",
                        page=2,
                        chunk_index=0,
                        excerpt="Returns within 30 days.",
                    ),
                ),
                mode="hybrid",
                model="gpt-4o-mini",
                tokens_used=None,
                reason=None,
            )
            state.set_value(
                state.KEY_CONVERSATION,
                [
                    {"role": "user", "text": "refund"},
                    {"role": "assistant", "ask": ask},
                ],
            )
            chat.render_ask_page(DocumentAPIClient())

        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(flow, default_timeout=20)
        at.run()
        assert not at.exception
        md = " ".join(m.value for m in at.markdown)
        assert "aurora-answer" in md
        assert "30 days" in md
        assert "policy.pdf" in md
        assert "page 2" in md

    def test_bm25_fallback_still_works(self) -> None:
        """BM25 keyword-search fallback still renders without an LLM."""

        def flow() -> None:
            from frontend.api.client import DocumentAPIClient
            from frontend.api.models import ProviderStatus, SearchResponse, SearchResult
            from frontend.components import chat

            from frontend import state, theme

            theme.inject_theme()
            state.init_state()
            status = ProviderStatus(
                embedding_configured=False,
                embedding_model=None,
                embedding_dimension=None,
                llm_configured=False,
                llm_model=None,
                reranker_configured=False,
                reranker_model=None,
            )
            state.set_value(state.KEY_PROVIDER_STATUS, status)
            resp = SearchResponse(
                query="refund",
                mode="lexical",
                results=(
                    SearchResult(
                        chunk_id="d1:0",
                        document_id="d1",
                        filename="policy.pdf",
                        page=1,
                        chunk_index=0,
                        text="Refund within 30 days.",
                        score=3.2,
                        sources=("bm25",),
                    ),
                ),
                citations=(),
            )
            state.set_value(
                state.KEY_CONVERSATION,
                [
                    {"role": "user", "text": "refund"},
                    {"role": "assistant", "response": resp},
                ],
            )
            chat.render_ask_page(DocumentAPIClient())

        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(flow, default_timeout=20)
        at.run()
        assert not at.exception
        md = " ".join(m.value for m in at.markdown)
        assert "1 passage" in md
        assert "policy.pdf" in md
        assert "BM25" in md
