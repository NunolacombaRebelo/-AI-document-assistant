"""Tests for provider reliability: retries, timeouts, error classification, and API mapping.

All tests are offline and deterministic. HTTP interactions are simulated with
``httpx.MockTransport`` so no real network calls are made.
"""

from __future__ import annotations

import time
from typing import Any

import httpx
import pytest

from enterprise_ai_document_assistant.providers.embedding import EmbeddingProvider
from enterprise_ai_document_assistant.providers.errors import (
    EmbeddingProviderError,
    LLMProviderError,
    ProviderErrorCategory,
)
from enterprise_ai_document_assistant.providers.llm import LLMProvider

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _llm_success_response(status_code: int = 200, **extra: Any) -> httpx.Response:
    body = {
        "choices": [{"message": {"content": "Hello world."}}],
        "model": "test-model",
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }
    body.update(extra)
    return httpx.Response(status_code, json=body)


def _embedding_success_response(status_code: int = 200, dim: int = 4) -> httpx.Response:
    body = {
        "data": [
            {"index": 0, "embedding": [0.1, 0.2, 0.3, 0.4][:dim]},
            {"index": 1, "embedding": [0.5, 0.6, 0.7, 0.8][:dim]},
        ]
    }
    return httpx.Response(status_code, json=body)


def _make_llm_provider(
    handler,
    *,
    max_retries: int = 3,
    backoff_base: float = 0.01,
    backoff_max: float = 0.05,
    max_total_seconds: float = 5.0,
    timeout: float = 5.0,
) -> LLMProvider:
    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport, base_url="http://test")
    return LLMProvider(
        base_url="http://test",
        api_key="test-key",
        model="test-model",
        timeout=timeout,
        max_retries=max_retries,
        backoff_base=backoff_base,
        backoff_max=backoff_max,
        max_total_seconds=max_total_seconds,
        client=client,
    )


def _make_embedding_provider(
    handler,
    *,
    max_retries: int = 3,
    backoff_base: float = 0.01,
    backoff_max: float = 0.05,
    max_total_seconds: float = 5.0,
    timeout: float = 5.0,
    dimension: int | None = 4,
) -> EmbeddingProvider:
    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport, base_url="http://test")
    return EmbeddingProvider(
        base_url="http://test",
        api_key="test-key",
        model="test-embed",
        timeout=timeout,
        max_retries=max_retries,
        backoff_base=backoff_base,
        backoff_max=backoff_max,
        max_total_seconds=max_total_seconds,
        dimension=dimension,
        client=client,
    )


# ---------------------------------------------------------------------------
# LLM Provider — success
# ---------------------------------------------------------------------------


class TestLLMSuccess:
    def test_successful_response(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return _llm_success_response()

        provider = _make_llm_provider(handler)
        result = provider.generate([{"role": "user", "content": "Hi"}])
        assert result.text == "Hello world."
        assert result.model == "test-model"
        assert result.usage is not None
        assert result.usage.total_tokens == 15

    def test_no_usage_in_response(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            body = {"choices": [{"message": {"content": "Hi"}}], "model": "m"}
            return httpx.Response(200, json=body)

        provider = _make_llm_provider(handler)
        result = provider.generate([{"role": "user", "content": "Hi"}])
        assert result.text == "Hi"
        assert result.usage is None

    def test_empty_messages_raises(self) -> None:
        provider = _make_llm_provider(lambda r: _llm_success_response())
        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate([])
        assert exc_info.value.category == ProviderErrorCategory.INVALID_REQUEST


# ---------------------------------------------------------------------------
# LLM Provider — retry behaviour
# ---------------------------------------------------------------------------


class TestLLMRetry:
    def test_retry_on_503_then_success(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if calls["count"] == 1:
                return httpx.Response(503, json={"error": "unavailable"})
            return _llm_success_response()

        provider = _make_llm_provider(handler, max_retries=3)
        result = provider.generate([{"role": "user", "content": "Hi"}])
        assert result.text == "Hello world."
        assert calls["count"] == 2

    def test_retry_on_429_then_success(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if calls["count"] == 1:
                return httpx.Response(429, json={"error": "rate limited"})
            return _llm_success_response()

        provider = _make_llm_provider(handler, max_retries=3)
        result = provider.generate([{"role": "user", "content": "Hi"}])
        assert result.text == "Hello world."
        assert calls["count"] == 2

    def test_retry_exhaustion_raises(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            return httpx.Response(503, json={"error": "unavailable"})

        provider = _make_llm_provider(handler, max_retries=2)
        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate([{"role": "user", "content": "Hi"}])
        assert calls["count"] == 3  # initial + 2 retries
        assert exc_info.value.category == ProviderErrorCategory.UPSTREAM
        assert exc_info.value.status_code == 503

    def test_no_retry_on_400(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            return httpx.Response(400, json={"error": "bad request"})

        provider = _make_llm_provider(handler, max_retries=3)
        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate([{"role": "user", "content": "Hi"}])
        assert calls["count"] == 1  # no retry
        assert exc_info.value.category == ProviderErrorCategory.INVALID_REQUEST

    def test_no_retry_on_401(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            return httpx.Response(401, json={"error": "unauthorized"})

        provider = _make_llm_provider(handler, max_retries=3)
        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate([{"role": "user", "content": "Hi"}])
        assert calls["count"] == 1
        assert exc_info.value.category == ProviderErrorCategory.AUTHENTICATION

    def test_no_retry_on_403(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            return httpx.Response(403, json={"error": "forbidden"})

        provider = _make_llm_provider(handler, max_retries=3)
        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate([{"role": "user", "content": "Hi"}])
        assert calls["count"] == 1
        assert exc_info.value.category == ProviderErrorCategory.AUTHORIZATION

    def test_retry_after_header_respected(self) -> None:
        """When Retry-After is present, the delay should use it (capped at backoff_max)."""
        calls = {"count": 0}
        sleep_calls: list[float] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if calls["count"] == 1:
                return httpx.Response(
                    429,
                    json={"error": "rate limited"},
                    headers={"Retry-After": "0.02"},
                )
            return _llm_success_response()

        # Patch time.sleep to capture delays without actually sleeping.
        original_sleep = time.sleep

        def fake_sleep(seconds: float) -> None:
            sleep_calls.append(seconds)

        time.sleep = fake_sleep
        try:
            provider = _make_llm_provider(handler, max_retries=3, backoff_max=0.05)
            result = provider.generate([{"role": "user", "content": "Hi"}])
            assert result.text == "Hello world."
            assert calls["count"] == 2
            # The delay should be min(0.02, 0.05) = 0.02
            assert len(sleep_calls) == 1
            assert abs(sleep_calls[0] - 0.02) < 0.001
        finally:
            time.sleep = original_sleep

    def test_retry_after_capped_at_backoff_max(self) -> None:
        """Retry-After larger than backoff_max should be capped."""
        calls = {"count": 0}
        sleep_calls: list[float] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if calls["count"] == 1:
                return httpx.Response(
                    429,
                    json={"error": "rate limited"},
                    headers={"Retry-After": "999"},
                )
            return _llm_success_response()

        original_sleep = time.sleep

        def fake_sleep(seconds: float) -> None:
            sleep_calls.append(seconds)

        time.sleep = fake_sleep
        try:
            provider = _make_llm_provider(handler, max_retries=3, backoff_max=0.05)
            result = provider.generate([{"role": "user", "content": "Hi"}])
            assert result.text == "Hello world."
            # Delay should be capped at backoff_max = 0.05
            assert abs(sleep_calls[0] - 0.05) < 0.001
        finally:
            time.sleep = original_sleep

    def test_total_duration_cap_stops_retries(self) -> None:
        """If the total duration cap is exceeded, stop retrying early."""
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            return httpx.Response(503, json={"error": "unavailable"})

        # Set max_total_seconds very low so the cap is hit after the first attempt.
        provider = _make_llm_provider(
            handler,
            max_retries=10,
            backoff_base=0.01,
            max_total_seconds=0.001,  # 1ms — will be exceeded immediately
        )
        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate([{"role": "user", "content": "Hi"}])
        # Should have stopped well before 10 retries due to the duration cap.
        assert calls["count"] < 11
        assert exc_info.value.category == ProviderErrorCategory.UPSTREAM


# ---------------------------------------------------------------------------
# LLM Provider — timeout
# ---------------------------------------------------------------------------


class TestLLMTimeout:
    def test_timeout_raises_with_category(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectTimeout("timed out")

        provider = _make_llm_provider(handler, max_retries=0)
        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate([{"role": "user", "content": "Hi"}])
        assert exc_info.value.category == ProviderErrorCategory.TIMEOUT

    def test_timeout_retries_then_exhausts(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            raise httpx.ReadTimeout("timed out")

        provider = _make_llm_provider(handler, max_retries=2)
        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate([{"role": "user", "content": "Hi"}])
        assert calls["count"] == 3
        assert exc_info.value.category == ProviderErrorCategory.TIMEOUT


# ---------------------------------------------------------------------------
# LLM Provider — connection errors
# ---------------------------------------------------------------------------


class TestLLMConnection:
    def test_connection_error_raises(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused")

        provider = _make_llm_provider(handler, max_retries=0)
        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate([{"role": "user", "content": "Hi"}])
        assert exc_info.value.category == ProviderErrorCategory.CONNECTION


# ---------------------------------------------------------------------------
# LLM Provider — malformed responses
# ---------------------------------------------------------------------------


class TestLLMMalformed:
    def test_invalid_json(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="not json")

        provider = _make_llm_provider(handler)
        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate([{"role": "user", "content": "Hi"}])
        assert exc_info.value.category == ProviderErrorCategory.MALFORMED_RESPONSE

    def test_missing_choices(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"model": "m"})

        provider = _make_llm_provider(handler)
        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate([{"role": "user", "content": "Hi"}])
        assert exc_info.value.category == ProviderErrorCategory.MALFORMED_RESPONSE

    def test_non_string_content(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": 12345}}], "model": "m"},
            )

        provider = _make_llm_provider(handler)
        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate([{"role": "user", "content": "Hi"}])
        assert exc_info.value.category == ProviderErrorCategory.MALFORMED_RESPONSE


# ---------------------------------------------------------------------------
# Embedding Provider — success
# ---------------------------------------------------------------------------


class TestEmbeddingSuccess:
    def test_successful_response(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return _embedding_success_response()

        provider = _make_embedding_provider(handler)
        vectors = provider.embed(["text1", "text2"])
        assert len(vectors) == 2
        assert len(vectors[0]) == 4
        assert vectors[0] == [0.1, 0.2, 0.3, 0.4]
        assert vectors[1] == [0.5, 0.6, 0.7, 0.8]

    def test_empty_input(self) -> None:
        provider = _make_embedding_provider(lambda r: _embedding_success_response())
        assert provider.embed([]) == []


# ---------------------------------------------------------------------------
# Embedding Provider — retry behaviour
# ---------------------------------------------------------------------------


def test_embedding_budget_applies_across_batches_and_caps_each_attempt(monkeypatch) -> None:
    clock = [0.0]
    deadlines = []
    monkeypatch.setattr(
        "enterprise_ai_document_assistant.providers.embedding.time",
        type("Clock", (), {"monotonic": staticmethod(lambda: clock[0])}),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        deadlines.append(request.extensions["timeout"]["connect"])
        clock[0] += 12
        return _embedding_success_response()

    provider = _make_embedding_provider(handler, timeout=30, max_total_seconds=60)
    provider._batch_size = 2
    with pytest.raises(EmbeddingProviderError) as exc:
        provider.embed(["a", "b", "c", "d"], timeout_budget=20)
    assert exc.value.category == ProviderErrorCategory.TIMEOUT
    assert deadlines == [20, 8]


class TestEmbeddingRetry:
    def test_retry_on_503_then_success(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if calls["count"] == 1:
                return httpx.Response(503, json={"error": "unavailable"})
            return _embedding_success_response()

        provider = _make_embedding_provider(handler, max_retries=3)
        vectors = provider.embed(["text1", "text2"])
        assert len(vectors) == 2
        assert calls["count"] == 2

    def test_retry_exhaustion_raises(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            return httpx.Response(503, json={"error": "unavailable"})

        provider = _make_embedding_provider(handler, max_retries=2)
        with pytest.raises(EmbeddingProviderError) as exc_info:
            provider.embed(["text1"])
        assert calls["count"] == 3
        assert exc_info.value.category == ProviderErrorCategory.UPSTREAM

    def test_no_retry_on_401(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            return httpx.Response(401, json={"error": "unauthorized"})

        provider = _make_embedding_provider(handler, max_retries=3)
        with pytest.raises(EmbeddingProviderError) as exc_info:
            provider.embed(["text1"])
        assert calls["count"] == 1
        assert exc_info.value.category == ProviderErrorCategory.AUTHENTICATION

    def test_retry_after_header_respected(self) -> None:
        calls = {"count": 0}
        sleep_calls: list[float] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if calls["count"] == 1:
                return httpx.Response(
                    429,
                    json={"error": "rate limited"},
                    headers={"Retry-After": "0.02"},
                )
            return _embedding_success_response()

        original_sleep = time.sleep

        def fake_sleep(seconds: float) -> None:
            sleep_calls.append(seconds)

        time.sleep = fake_sleep
        try:
            provider = _make_embedding_provider(handler, max_retries=3, backoff_max=0.05)
            vectors = provider.embed(["text1", "text2"])
            assert len(vectors) == 2
            assert abs(sleep_calls[0] - 0.02) < 0.001
        finally:
            time.sleep = original_sleep


# ---------------------------------------------------------------------------
# Embedding Provider — timeout
# ---------------------------------------------------------------------------


class TestEmbeddingTimeout:
    def test_timeout_raises_with_category(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectTimeout("timed out")

        provider = _make_embedding_provider(handler, max_retries=0)
        with pytest.raises(EmbeddingProviderError) as exc_info:
            provider.embed(["text1"])
        assert exc_info.value.category == ProviderErrorCategory.TIMEOUT


# ---------------------------------------------------------------------------
# Embedding Provider — malformed responses
# ---------------------------------------------------------------------------


class TestEmbeddingMalformed:
    def test_invalid_json(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="not json")

        provider = _make_embedding_provider(handler)
        with pytest.raises(EmbeddingProviderError) as exc_info:
            provider.embed(["text1"])
        assert exc_info.value.category == ProviderErrorCategory.MALFORMED_RESPONSE

    def test_wrong_vector_count(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            # Return only 1 vector for 2 inputs.
            return httpx.Response(
                200,
                json={"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3, 0.4]}]},
            )

        provider = _make_embedding_provider(handler)
        with pytest.raises(EmbeddingProviderError) as exc_info:
            provider.embed(["text1", "text2"])
        assert exc_info.value.category == ProviderErrorCategory.MALFORMED_RESPONSE

    def test_nan_in_vector(self) -> None:
        # httpx.Response(json=...) cannot serialize NaN, so use raw text.
        body = (
            '{"data": ['
            '{"index": 0, "embedding": [0.1, NaN, 0.3, 0.4]},'
            '{"index": 1, "embedding": [0.5, 0.6, 0.7, 0.8]}'
            "]}"
        )

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=body, headers={"Content-Type": "application/json"})

        provider = _make_embedding_provider(handler)
        with pytest.raises(EmbeddingProviderError) as exc_info:
            provider.embed(["text1", "text2"])
        assert exc_info.value.category == ProviderErrorCategory.MALFORMED_RESPONSE


# ---------------------------------------------------------------------------
# API error mapping
# ---------------------------------------------------------------------------


class TestAPIErrorMapping:
    """Test that _map_provider_error_status and _safe_provider_error_detail work correctly."""

    def test_rate_limit_maps_to_429(self) -> None:
        from enterprise_ai_document_assistant.api.ask import _map_provider_error_status

        exc = LLMProviderError(
            "rate limited",
            status_code=429,
            category=ProviderErrorCategory.RATE_LIMIT,
            retry_after=30.0,
        )
        assert _map_provider_error_status(exc) == 429

    def test_timeout_maps_to_504(self) -> None:
        from enterprise_ai_document_assistant.api.ask import _map_provider_error_status

        exc = LLMProviderError(
            "timed out",
            category=ProviderErrorCategory.TIMEOUT,
        )
        assert _map_provider_error_status(exc) == 504

    def test_auth_maps_to_502(self) -> None:
        from enterprise_ai_document_assistant.api.ask import _map_provider_error_status

        exc = LLMProviderError(
            "bad key",
            status_code=401,
            category=ProviderErrorCategory.AUTHENTICATION,
        )
        assert _map_provider_error_status(exc) == 502

    def test_upstream_maps_to_502(self) -> None:
        from enterprise_ai_document_assistant.api.ask import _map_provider_error_status

        exc = LLMProviderError(
            "server error",
            status_code=503,
            category=ProviderErrorCategory.UPSTREAM,
        )
        assert _map_provider_error_status(exc) == 502

    def test_invalid_request_maps_to_400(self) -> None:
        from enterprise_ai_document_assistant.api.ask import _map_provider_error_status

        exc = LLMProviderError(
            "bad request",
            status_code=400,
            category=ProviderErrorCategory.INVALID_REQUEST,
        )
        assert _map_provider_error_status(exc) == 400

    def test_safe_detail_includes_retry_after(self) -> None:
        from enterprise_ai_document_assistant.api.ask import _safe_provider_error_detail

        exc = LLMProviderError(
            "rate limited",
            status_code=429,
            category=ProviderErrorCategory.RATE_LIMIT,
            retry_after=30.0,
        )
        detail = _safe_provider_error_detail(exc)
        assert "rate limited" in detail
        assert "retry after 30s" in detail

    def test_safe_detail_no_secrets(self) -> None:
        from enterprise_ai_document_assistant.api.ask import _safe_provider_error_detail

        exc = LLMProviderError(
            "LLM provider error (HTTP 503).",
            status_code=503,
            category=ProviderErrorCategory.UPSTREAM,
        )
        detail = _safe_provider_error_detail(exc)
        assert "sk-secret" not in detail
        assert "http://" not in detail
        assert "Bearer" not in detail

    def test_safe_detail_no_retry_after(self) -> None:
        from enterprise_ai_document_assistant.api.ask import _safe_provider_error_detail

        exc = LLMProviderError(
            "server error",
            status_code=503,
            category=ProviderErrorCategory.UPSTREAM,
        )
        detail = _safe_provider_error_detail(exc)
        assert "retry after" not in detail


# ---------------------------------------------------------------------------
# API endpoint integration — error mapping through FastAPI
# ---------------------------------------------------------------------------


class TestAskEndpointErrorMapping:
    """Integration tests: verify /ask returns correct HTTP status codes for provider errors."""

    def _make_app_with_failing_llm(self, handler, tmp_path):
        from fastapi.testclient import TestClient

        from enterprise_ai_document_assistant.api import dependencies
        from enterprise_ai_document_assistant.api.main import app
        from enterprise_ai_document_assistant.core.config import Settings
        from enterprise_ai_document_assistant.providers.factory import Providers
        from enterprise_ai_document_assistant.providers.reranker import NoOpReranker
        from enterprise_ai_document_assistant.rag.pipeline import RAGPipeline
        from enterprise_ai_document_assistant.services.documents.service import DocumentService
        from enterprise_ai_document_assistant.services.documents.storage import DocumentStore
        from enterprise_ai_document_assistant.services.retrieval.index import IndexService
        from enterprise_ai_document_assistant.services.retrieval.vector_store import VectorStore

        from .pdf_factory import make_pdf_bytes

        settings = Settings(_env_file=None)
        settings.documents_dir = str(tmp_path / "documents")
        settings.vector_store_path = str(tmp_path / "vectors")

        transport = httpx.MockTransport(handler)
        client = httpx.Client(transport=transport, base_url="http://test")
        llm = LLMProvider(
            base_url="http://test",
            api_key="test-key",
            model="test-model",
            timeout=5.0,
            max_retries=0,
            client=client,
        )

        providers = Providers(embedding=None, llm=llm, reranker=NoOpReranker())
        doc_store = DocumentStore(settings.documents_dir)
        vs = VectorStore(
            path=settings.vector_store_path,
            collection_name="documents",
            distance_fn="cosine",
            embedding_model=None,
            embedding_dimension=None,
        )
        svc = IndexService(
            settings=settings,
            document_store=doc_store,
            vector_store=vs,
            embedder=None,
        )
        for index in range(3):
            svc.index_document(
                DocumentService(settings, store=doc_store)
                .upload(f"fictional-{index}.pdf", make_pdf_bytes(index + 1))
                .id
            )
        pipeline = RAGPipeline(settings=settings, retriever=svc.retriever, llm=llm)

        app.dependency_overrides[dependencies._providers] = lambda: providers
        app.dependency_overrides[dependencies._index_service] = lambda: svc
        app.dependency_overrides[dependencies._rag_pipeline] = lambda: pipeline

        return TestClient(app)

    @pytest.mark.parametrize(
        ("upstream_status", "expected_status", "code"),
        [
            (401, 502, "llm_authentication"),
            (403, 502, "llm_authorization"),
            (429, 429, "llm_rate_limit"),
            (504, 504, "llm_timeout"),
        ],
    )
    def test_provider_errors_include_safe_category(
        self, upstream_status: int, expected_status: int, code: str, tmp_path
    ) -> None:
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(
                upstream_status,
                json={"error": "private upstream details"},
                headers={"Retry-After": "30"},
            )

        tc = self._make_app_with_failing_llm(handler, tmp_path)
        try:
            response = tc.post("/ask", json={"question": "What is on page 3?"})
            assert response.status_code == expected_status
            assert response.headers["X-Aurora-Error-Code"] == code
            assert "private upstream details" not in response.text
            assert len(calls) == 1
            if expected_status == 429:
                assert response.headers["Retry-After"] == "30"
        finally:
            tc.app.dependency_overrides.clear()
