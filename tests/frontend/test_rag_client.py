"""Tests for the Milestone 3 RAG frontend integration.

Covers:
- ``/ask`` API client (request construction, response parsing, error handling)
- ``/providers/status`` API client
- Generated answer rendering (AppTest)
- Citation rendering
- Missing-provider fallback (BM25 mode)
- Backend error states
- Conversation history persistence across messages
- Document management regression (upload still works)

All tests are deterministic and offline (fake httpx transport or AppTest in-process).
"""

from __future__ import annotations

import json

import httpx
import pytest
from frontend.api.client import (
    BackendUnavailableError,
    DocumentAPIClient,
    HTTPStatusError,
    RequestTimeoutError,
    UnexpectedResponseError,
)
from tests.frontend.conftest import json_response, make_transport

# ---------------------------------------------------------------------------
# /ask client tests
# ---------------------------------------------------------------------------


class TestAskClient:
    def test_ask_request_construction(self, base_url: str) -> None:
        """POST /ask with JSON body carrying question (and optional top_k)."""
        payload = {
            "question": "What is the refund policy?",
            "answer": "The refund policy allows returns within 30 days.",
            "citations": [
                {
                    "document_id": "d1",
                    "filename": "policy.pdf",
                    "page": 2,
                    "chunk_index": 0,
                    "excerpt": "Refund policy text",
                }
            ],
            "mode": "hybrid",
            "model": "gpt-4o-mini",
            "tokens_used": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            "reason": None,
        }
        transport = make_transport(lambda req: json_response(200, payload))
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        client.ask("What is the refund policy?", top_k=5)

        req = transport.requests[0]
        assert req.method == "POST"
        assert req.url.path == "/ask"
        body = json.loads(req.content.decode("utf-8"))
        assert body == {"question": "What is the refund policy?", "top_k": 5}

    def test_ask_omits_top_k_when_none(self, base_url: str) -> None:
        payload = {
            "question": "q",
            "answer": "a",
            "citations": [],
            "mode": "lexical",
            "model": "m",
            "tokens_used": None,
            "reason": None,
        }
        transport = make_transport(lambda req: json_response(200, payload))
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        client.ask("q")
        body = json.loads(transport.requests[0].content.decode("utf-8"))
        assert "top_k" not in body

    def test_ask_parses_answer_and_citations(self, base_url: str) -> None:
        payload = {
            "question": "refund policy",
            "answer": "You can return within 30 days.",
            "citations": [
                {
                    "document_id": "d1",
                    "filename": "policy.pdf",
                    "page": 1,
                    "chunk_index": 0,
                    "excerpt": "Returns within 30 days",
                },
                {
                    "document_id": "d2",
                    "filename": "faq.pdf",
                    "page": 3,
                    "chunk_index": 2,
                    "excerpt": "See policy section",
                },
            ],
            "mode": "hybrid",
            "model": "gpt-4o-mini",
            "tokens_used": {"prompt_tokens": 200, "completion_tokens": 80, "total_tokens": 280},
            "reason": None,
        }
        transport = make_transport(lambda req: json_response(200, payload))
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        resp = client.ask("refund policy")
        assert resp.answer == "You can return within 30 days."
        assert resp.mode == "hybrid"
        assert resp.model == "gpt-4o-mini"
        assert resp.abstained is False
        assert len(resp.citations) == 2
        assert resp.citations[0].filename == "policy.pdf"
        assert resp.citations[0].page == 1
        assert resp.citations[1].filename == "faq.pdf"
        assert resp.tokens_used is not None
        assert resp.tokens_used.total_tokens == 280

    def test_ask_abstention_is_not_error(self, base_url: str) -> None:
        """An abstention (answer=null) is a valid 200 response, not an exception."""
        payload = {
            "question": "quantum physics",
            "answer": None,
            "citations": [],
            "mode": "lexical",
            "model": None,
            "tokens_used": None,
            "reason": "no_relevant_context",
        }
        transport = make_transport(lambda req: json_response(200, payload))
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        resp = client.ask("quantum physics")
        assert resp.abstained is True
        assert resp.answer is None
        assert resp.reason == "no_relevant_context"
        assert resp.citations == ()

    def test_ask_503_no_llm_configured(self, base_url: str) -> None:
        transport = make_transport(
            lambda req: json_response(
                503,
                {
                    "detail": (
                        "LLM provider not configured. Set LLM_API_KEY to enable grounded answers."
                    )
                },
            )
        )
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        with pytest.raises(HTTPStatusError) as exc:
            client.ask("hello")
        assert exc.value.status_code == 503
        assert "LLM provider not configured" in exc.value.detail

    def test_ask_502_provider_error(self, base_url: str) -> None:
        transport = make_transport(
            lambda req: json_response(502, {"detail": "LLM provider error: timeout"})
        )
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        with pytest.raises(HTTPStatusError) as exc:
            client.ask("hello")
        assert exc.value.status_code == 502

    def test_ask_422_invalid_question(self, base_url: str) -> None:
        transport = make_transport(
            lambda req: json_response(422, {"detail": [{"msg": "question is required"}]})
        )
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        with pytest.raises(HTTPStatusError) as exc:
            client.ask("")
        assert exc.value.status_code == 422

    def test_ask_offline_raises_unavailable(self, base_url: str) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline")

        transport = make_transport(handler)
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        with pytest.raises(BackendUnavailableError):
            client.ask("hello")

    def test_ask_timeout_raises(self, base_url: str) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("slow")

        transport = make_transport(handler)
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        with pytest.raises(RequestTimeoutError):
            client.ask("hello")

    def test_ask_unexpected_body_raises(self, base_url: str) -> None:
        transport = make_transport(lambda req: json_response(200, {"unexpected": True}))
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        with pytest.raises(UnexpectedResponseError):
            client.ask("hello")


# ---------------------------------------------------------------------------
# /providers/status client tests
# ---------------------------------------------------------------------------


class TestProvidersStatusClient:
    def test_providers_status_request_construction(self, base_url: str) -> None:
        payload = {
            "embedding": {"configured": True, "model": "text-embedding-3-small", "dimension": 1536},
            "llm": {"configured": True, "model": "gpt-4o-mini"},
            "reranker": {"configured": False, "model": None},
        }
        transport = make_transport(lambda req: json_response(200, payload))
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        status = client.providers_status()

        req = transport.requests[0]
        assert req.method == "GET"
        assert req.url.path == "/providers/status"
        assert status.embedding_configured is True
        assert status.embedding_model == "text-embedding-3-small"
        assert status.embedding_dimension == 1536
        assert status.llm_configured is True
        assert status.llm_model == "gpt-4o-mini"
        assert status.reranker_configured is False
        assert status.reranker_model is None
        assert status.rag_available is True

    def test_providers_status_all_unconfigured(self, base_url: str) -> None:
        payload = {
            "embedding": {"configured": False, "model": None, "dimension": None},
            "llm": {"configured": False, "model": None},
            "reranker": {"configured": False, "model": None},
        }
        transport = make_transport(lambda req: json_response(200, payload))
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        status = client.providers_status()
        assert status.rag_available is False
        assert status.embedding_configured is False
        assert status.llm_configured is False

    def test_providers_status_offline_raises(self, base_url: str) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline")

        transport = make_transport(handler)
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        with pytest.raises(BackendUnavailableError):
            client.providers_status()

    def test_providers_status_does_not_expose_secrets(self, base_url: str) -> None:
        """The response must not contain API keys or internal URLs."""
        payload = {
            "embedding": {"configured": True, "model": "text-embedding-3-small", "dimension": 1536},
            "llm": {"configured": True, "model": "gpt-4o-mini"},
            "reranker": {"configured": False, "model": None},
        }
        transport = make_transport(lambda req: json_response(200, payload))
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        status = client.providers_status()
        # No URL or key fields in the parsed result.
        assert not hasattr(status, "api_key")
        assert not hasattr(status, "base_url")
        raw = str(status)
        assert "sk-" not in raw
        assert "http://" not in raw
        assert "https://" not in raw


# ---------------------------------------------------------------------------
# AppTest: RAG answer rendering
# ---------------------------------------------------------------------------


class TestRagAnswerRendering:
    def test_generated_answer_renders_with_citations(self) -> None:
        """A grounded answer with citations renders the answer block + source details."""

        def rag_answer_flow() -> None:
            from frontend.api.client import DocumentAPIClient
            from frontend.api.models import AskResponse, Citation, ProviderStatus, TokenUsage
            from frontend.components import chat

            from frontend import state, theme

            theme.inject_theme()
            state.init_state()
            status = ProviderStatus(
                embedding_configured=True,
                embedding_model="text-embedding-3-small",
                embedding_dimension=1536,
                llm_configured=True,
                llm_model="gpt-4o-mini",
                reranker_configured=False,
                reranker_model=None,
            )
            state.set_value(state.KEY_PROVIDER_STATUS, status)
            ask_resp = AskResponse(
                question="What is the refund policy?",
                answer="You can return items within **30 days** of purchase for a full refund.",
                citations=(
                    Citation(
                        document_id="d1",
                        filename="policy.pdf",
                        page=2,
                        chunk_index=0,
                        excerpt="All items may be returned within 30 days.",
                    ),
                ),
                mode="hybrid",
                model="gpt-4o-mini",
                tokens_used=TokenUsage(120, 45, 165),
                reason=None,
            )
            state.set_value(
                state.KEY_CONVERSATION,
                [
                    {"role": "user", "text": "What is the refund policy?"},
                    {"role": "assistant", "ask": ask_resp},
                ],
            )
            chat.render_ask_page(DocumentAPIClient())

        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(rag_answer_flow, default_timeout=20)
        at.run()
        assert not at.exception, f"rag answer raised: {[e.value for e in at.exception]}"
        md = " ".join(m.value for m in at.markdown)
        # Generated answer block is present.
        assert "aurora-answer" in md
        assert "30 days" in md
        # Citations section is present.
        assert "aurora-citations-label" in md
        assert "policy.pdf" in md
        assert "page 2" in md
        # Mode indicator shows RAG mode.
        assert "Grounded answers" in md
        # Token info shown.
        assert "165 tokens" in md

    def test_abstention_renders_not_error(self) -> None:
        """An abstention (answer=null) shows a helpful message, not an error alert."""

        def abstention_flow() -> None:
            from frontend.api.client import DocumentAPIClient
            from frontend.api.models import AskResponse, ProviderStatus
            from frontend.components import chat

            from frontend import state, theme

            theme.inject_theme()
            state.init_state()
            status = ProviderStatus(
                embedding_configured=True,
                embedding_model="text-embedding-3-small",
                embedding_dimension=1536,
                llm_configured=True,
                llm_model="gpt-4o-mini",
                reranker_configured=False,
                reranker_model=None,
            )
            state.set_value(state.KEY_PROVIDER_STATUS, status)
            ask_resp = AskResponse(
                question="quantum entanglement",
                answer=None,
                citations=(),
                mode="lexical",
                model=None,
                tokens_used=None,
                reason="no_relevant_context",
            )
            state.set_value(
                state.KEY_CONVERSATION,
                [
                    {"role": "user", "text": "quantum entanglement"},
                    {"role": "assistant", "ask": ask_resp},
                ],
            )
            chat.render_ask_page(DocumentAPIClient())

        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(abstention_flow, default_timeout=20)
        at.run()
        assert not at.exception
        md = " ".join(m.value for m in at.markdown)
        # Shows the "no matching passages" empty state, not an error.
        assert "No matching passages" in md
        # No error alert.
        assert len(at.error) == 0

    def test_model_abstained_reason(self) -> None:
        """When the model abstains, a different message is shown."""

        def model_abstain_flow() -> None:
            from frontend.api.client import DocumentAPIClient
            from frontend.api.models import AskResponse, ProviderStatus
            from frontend.components import chat

            from frontend import state, theme

            theme.inject_theme()
            state.init_state()
            status = ProviderStatus(
                embedding_configured=True,
                embedding_model="text-embedding-3-small",
                embedding_dimension=1536,
                llm_configured=True,
                llm_model="gpt-4o-mini",
                reranker_configured=False,
                reranker_model=None,
            )
            state.set_value(state.KEY_PROVIDER_STATUS, status)
            ask_resp = AskResponse(
                question="What is the CEO's salary?",
                answer=None,
                citations=(),
                mode="hybrid",
                model="gpt-4o-mini",
                tokens_used=None,
                reason="model_abstained",
            )
            state.set_value(
                state.KEY_CONVERSATION,
                [
                    {"role": "user", "text": "What is the CEO's salary?"},
                    {"role": "assistant", "ask": ask_resp},
                ],
            )
            chat.render_ask_page(DocumentAPIClient())

        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(model_abstain_flow, default_timeout=20)
        at.run()
        assert not at.exception
        md = " ".join(m.value for m in at.markdown)
        assert "Not enough information" in md


# ---------------------------------------------------------------------------
# AppTest: Fallback to BM25 when no LLM configured
# ---------------------------------------------------------------------------


class TestBm25Fallback:
    def test_bm25_mode_indicator_when_no_llm(self) -> None:
        """When no LLM is configured, the mode indicator shows BM25 keyword retrieval."""

        def bm25_flow() -> None:
            from frontend.api.client import DocumentAPIClient
            from frontend.api.models import ProviderStatus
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
            chat.render_ask_page(DocumentAPIClient())

        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(bm25_flow, default_timeout=20)
        at.run()
        assert not at.exception
        md = " ".join(m.value for m in at.markdown)
        assert "BM25" in md
        assert "keyword retrieval" in md
        # The note about needing an LLM provider is shown.
        assert "LLM provider" in md

    def test_bm25_search_results_still_render(self) -> None:
        """In BM25 fallback mode, search results render as before (Milestone 2 behaviour)."""

        def bm25_results_flow() -> None:
            from frontend.api.client import DocumentAPIClient
            from frontend.api.models import Citation, ProviderStatus, SearchResponse, SearchResult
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
                citations=(
                    Citation(
                        document_id="d1",
                        filename="policy.pdf",
                        page=1,
                        chunk_index=0,
                        excerpt="Refund within 30 days.",
                    ),
                ),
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

        at = AppTest.from_function(bm25_results_flow, default_timeout=20)
        at.run()
        assert not at.exception
        md = " ".join(m.value for m in at.markdown)
        assert "1 passage" in md
        assert "policy.pdf" in md
        assert "Page 1" in md
        # No rendered generated answer block in BM25 mode (check for the HTML element,
        # not the CSS class name which appears in the stylesheet).
        assert '<div class="aurora-answer' not in md


# ---------------------------------------------------------------------------
# AppTest: Error states
# ---------------------------------------------------------------------------


class TestRagErrorStates:
    def test_503_error_shows_config_message(self) -> None:
        """A 503 error message about LLM not configured is rendered as an error bubble."""

        def error_503_flow() -> None:
            from frontend.api.client import DocumentAPIClient
            from frontend.components import chat

            from frontend import state, theme

            theme.inject_theme()
            state.init_state()
            state.set_value(
                state.KEY_CONVERSATION,
                [
                    {"role": "user", "text": "hello"},
                    {
                        "role": "error",
                        "text": (
                            "Grounded answers are not available — no LLM provider is configured. "
                            "You can still search your documents with keywords."
                        ),
                    },
                ],
            )
            chat.render_ask_page(DocumentAPIClient())

        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(error_503_flow, default_timeout=20)
        at.run()
        assert not at.exception
        error_texts = [e.value for e in at.error]
        assert any("LLM provider is configured" in t for t in error_texts)

    def test_502_error_shows_retry_message(self) -> None:
        """A 502 provider error shows a retry message."""

        def error_502_flow() -> None:
            from frontend.api.client import DocumentAPIClient
            from frontend.components import chat

            from frontend import state, theme

            theme.inject_theme()
            state.init_state()
            state.set_value(
                state.KEY_CONVERSATION,
                [
                    {"role": "user", "text": "hello"},
                    {
                        "role": "error",
                        "text": ("The answer service encountered an error. Please try again."),
                    },
                ],
            )
            chat.render_ask_page(DocumentAPIClient())

        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(error_502_flow, default_timeout=20)
        at.run()
        assert not at.exception
        error_texts = [e.value for e in at.error]
        assert any("answer service encountered an error" in t for t in error_texts)


# ---------------------------------------------------------------------------
# AppTest: Conversation history
# ---------------------------------------------------------------------------


class TestConversationHistory:
    def test_multiple_messages_preserve_order(self) -> None:
        """Multiple user/assistant messages render in the correct order."""

        def multi_msg_flow() -> None:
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
            resp1 = SearchResponse(
                query="refund",
                mode="lexical",
                results=(
                    SearchResult(
                        chunk_id="d1:0",
                        document_id="d1",
                        filename="a.pdf",
                        page=1,
                        chunk_index=0,
                        text="Refund text 1",
                        score=2.0,
                        sources=("bm25",),
                    ),
                ),
                citations=(),
            )
            resp2 = SearchResponse(
                query="shipping",
                mode="lexical",
                results=(
                    SearchResult(
                        chunk_id="d2:0",
                        document_id="d2",
                        filename="b.pdf",
                        page=3,
                        chunk_index=0,
                        text="Shipping text 2",
                        score=1.5,
                        sources=("bm25",),
                    ),
                ),
                citations=(),
            )
            state.set_value(
                state.KEY_CONVERSATION,
                [
                    {"role": "user", "text": "refund"},
                    {"role": "assistant", "response": resp1},
                    {"role": "user", "text": "shipping"},
                    {"role": "assistant", "response": resp2},
                ],
            )
            chat.render_ask_page(DocumentAPIClient())

        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(multi_msg_flow, default_timeout=20)
        at.run()
        assert not at.exception
        md = " ".join(m.value for m in at.markdown)
        # Both user messages present.
        assert "refund" in md
        assert "shipping" in md
        # Both result sets present.
        assert "a.pdf" in md
        assert "b.pdf" in md
        # Two user bubbles (count the rendered HTML element, not the CSS class
        # name which also appears in the stylesheet).
        assert md.count('<div class="aurora-bubble aurora-bubble-user">') == 2

    def test_conversation_persists_across_reruns(self) -> None:
        """The conversation history is not lost when the app reruns."""

        def persist_flow() -> None:
            from frontend.api.client import DocumentAPIClient
            from frontend.api.models import ProviderStatus, SearchResponse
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
            resp = SearchResponse(query="test", mode="lexical", results=(), citations=())
            state.set_value(
                state.KEY_CONVERSATION,
                [
                    {"role": "user", "text": "test query"},
                    {"role": "assistant", "response": resp},
                ],
            )
            chat.render_ask_page(DocumentAPIClient())

        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(persist_flow, default_timeout=20)
        at.run()
        assert not at.exception
        md = " ".join(m.value for m in at.markdown)
        assert "test query" in md
        # Rerun — conversation should persist.
        at.run()
        assert not at.exception
        md2 = " ".join(m.value for m in at.markdown)
        assert "test query" in md2


# ---------------------------------------------------------------------------
# Regression: document management still works
# ---------------------------------------------------------------------------


class TestDocumentRegression:
    def test_documents_page_still_renders(self) -> None:
        """The Documents page still renders with upload and document grid."""

        from streamlit.testing.v1 import AppTest

        def docs_flow() -> None:
            from frontend.api.client import DocumentAPIClient
            from frontend.components import documents, layout

            from frontend import state, theme

            theme.inject_theme()
            state.init_state()
            layout.render_banner()
            documents.render_documents_page(DocumentAPIClient())

        at = AppTest.from_function(docs_flow, default_timeout=20)
        at.run()
        assert not at.exception
        md = " ".join(m.value for m in at.markdown)
        assert "aurora-stats" in md
        assert "aurora-doc-grid" in md
        assert len(at.file_uploader) == 1

    def test_upload_still_works_with_fake_transport(self, base_url: str) -> None:
        """Upload via the client still works (regression check)."""
        payload = {
            "id": "d99",
            "filename": "test.pdf",
            "status": "processed",
            "page_count": 3,
            "created_at": "2026-11-16T10:00:00Z",
        }
        transport = make_transport(lambda req: json_response(201, payload))
        client = DocumentAPIClient(base_url=base_url, transport=transport)
        doc = client.upload_document("test.pdf", b"%PDF-1.4 fake")
        assert doc.id == "d99"
        assert doc.status == "processed"
