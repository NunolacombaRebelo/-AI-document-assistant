"""Milestone 3 end-to-end offline validation (Agent 1 integration).

Exercises three flows using FastAPI TestClient + deterministic mock providers:
- Flow A: No credentials (lexical-only, BM25 works, /ask returns 503)
- Flow B: Mocked Advanced RAG (real-valued embeddings, semantic + hybrid
  retrieval, /ask with citations)
- Flow C: Failure and recovery (unavailable providers, graceful degradation)

All tests are deterministic and offline. No real model endpoints or API keys.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# ---------------------------------------------------------------------------
# Synthetic PDF generator (minimal valid PDF with extractable text)
# ---------------------------------------------------------------------------


def _make_pdf(pages_text: list[str]) -> bytes:
    """Generate a minimal valid PDF with the given page texts."""
    objects: list[bytes] = []
    page_refs: list[int] = []
    next_num = 3  # 1=Catalog, 2=Pages

    for text in pages_text:
        page_num = next_num
        content_num = next_num + 1
        font_num = next_num + 2
        next_num += 3
        page_refs.append(page_num)

        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET"

        page_obj = (
            f"{page_num} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {content_num} 0 R /Resources << /Font << /F1 {font_num} 0 R "
            f">> >> >>\nendobj\n"
        )
        objects.append(page_obj.encode())
        content_obj = (
            f"{content_num} 0 obj\n<< /Length {len(stream)} >>\nstream\n{stream}"
            f"\nendstream\nendobj\n"
        )
        objects.append(content_obj.encode())
        font_obj = (
            f"{font_num} 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
        )
        objects.append(font_obj.encode())

    kids = " ".join(f"{r} 0 R" for r in page_refs)
    catalog = b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
    pages = f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_refs)} >>\nendobj\n".encode()

    body = catalog + pages + b"".join(objects)
    xref_pos = len(body)
    n = next_num
    xref = f"xref\n0 {n + 1}\n0000000000 65535 f \n"
    for _ in range(1, n + 1):
        xref += "0000000000 00000 n \n"
    trailer = f"trailer\n<< /Size {n + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF"

    return b"%PDF-1.4\n" + body + xref.encode() + trailer.encode()


# ---------------------------------------------------------------------------
# Deterministic mock providers
# ---------------------------------------------------------------------------


class MockEmbeddingProvider:
    """Hash-based deterministic embedding provider (fixed 64-dim)."""

    def __init__(self, model: str = "mock-embed-64", dimension: int = 64):
        self._model = model
        self._dimension = dimension

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def dimension_or_none(self) -> int | None:
        return self._dimension

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vec = []
            for i in range(self._dimension):
                h2 = hashlib.sha256(f"{text}:{i}".encode()).digest()
                # Use first 4 bytes as unsigned int, normalize to [0, 1)
                val = int.from_bytes(h2[:4], "big") / (2**32)
                vec.append(val)
            vectors.append(vec)
        return vectors


class MockLLMProvider:
    """Deterministic LLM that returns a fixed grounded answer with citations."""

    def __init__(self, model: str = "mock-llm-v1"):
        self._model = model
        self.call_count = 0

    @property
    def model_name(self) -> str:
        return self._model

    def generate(self, messages, *, temperature=0.2, max_tokens=None):
        from enterprise_ai_document_assistant.providers.llm import LLMResponse, TokenUsage

        self.call_count += 1
        import re

        # Per ADR 0011, the system prompt contains only static rules (no document
        # markers). Retrieved excerpts with [doc:...] citation markers are supplied
        # as lower-trust content in the user message. Scan all messages so the mock
        # finds the markers wherever the pipeline places them.
        full_text = "\n".join(m["content"] for m in messages if m.get("content"))
        docs = re.findall(r"\[doc:([^\s\]]+)\s+p:(\d+)\]", full_text)
        if docs:
            citations = " ".join(f"[doc:{f} p:{p}]" for f, p in docs[:2])
            answer = f"Based on the documents, the relevant information is as follows. {citations}"
        else:
            answer = "I don't have enough information to answer that"

        return LLMResponse(
            text=answer,
            model=self._model,
            usage=TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
        )


class FailingEmbeddingProvider:
    """Embedding provider that always fails (simulates unavailable service)."""

    @property
    def model_name(self) -> str:
        return "failing-embed"

    @property
    def dimension(self) -> int:
        return 64

    @property
    def dimension_or_none(self) -> int | None:
        return 64

    def embed(self, texts: list[str]) -> list[list[float]]:
        from enterprise_ai_document_assistant.providers.errors import EmbeddingProviderError

        raise EmbeddingProviderError("Embedding service unavailable", status_code=503)


class FailingLLMProvider:
    """LLM provider that always fails (simulates unavailable service)."""

    @property
    def model_name(self) -> str:
        return "failing-llm"

    def generate(self, messages, *, temperature=0.2, max_tokens=None):
        from enterprise_ai_document_assistant.providers.errors import LLMProviderError

        raise LLMProviderError("LLM service unavailable", status_code=503)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def pdf_data() -> bytes:
    return _make_pdf(
        [
            "The refund policy allows returns within 30 days of purchase for a full refund.",
            "Shipping is free for orders over 50 euros. Standard delivery "
            "takes 3 to 5 business days.",
            "Customer support is available Monday through Friday from 9am to 5pm.",
            "To reset your password, go to the login page and click the forgot password link.",
        ]
    )


def _reset_dependencies():
    """Clear all lru_cache'd dependency singletons."""
    from enterprise_ai_document_assistant.api import dependencies

    for fn in (dependencies._providers, dependencies._index_service, dependencies._rag_pipeline):
        if hasattr(fn, "cache_clear"):
            fn.cache_clear()


# ---------------------------------------------------------------------------
# Flow A: No credentials (lexical-only)
# ---------------------------------------------------------------------------


class TestFlowANoCredentials:
    """BM25 works without credentials; /ask returns 503; no provider calls."""

    def test_full_flow(self, pdf_data: bytes, tmp_path: Path, monkeypatch):
        from enterprise_ai_document_assistant.core.config import get_settings

        _reset_dependencies()
        settings = get_settings()
        monkeypatch.setattr(settings, "documents_dir", str(tmp_path / "documents"))
        monkeypatch.setattr(settings, "vector_store_path", str(tmp_path / "vector-store"))
        monkeypatch.setattr(settings, "embedding_api_key", None)
        monkeypatch.setattr(settings, "llm_api_key", None)
        monkeypatch.setattr(settings, "openai_api_key", None)
        monkeypatch.setattr(settings, "retrieval_mode", "lexical")

        _reset_dependencies()

        from enterprise_ai_document_assistant.api.main import app

        client = TestClient(app)

        # Health
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json() == {"status": "ok"}

        # Upload
        r = client.post("/documents", files={"file": ("test.pdf", pdf_data, "application/pdf")})
        assert r.status_code == 201
        doc = r.json()
        assert doc["status"] == "processed"
        assert doc["page_count"] == 4
        doc_id = doc["id"]

        # Index
        r = client.post(f"/documents/{doc_id}/index")
        assert r.status_code == 200
        idx = r.json()
        assert idx["chunks_indexed"] >= 1
        assert idx["vectors_added"] == 0

        # Index status
        r = client.get("/index/status")
        assert r.status_code == 200
        status = r.json()
        assert status["vectors_present"] is False
        assert status["retrieval_mode"] == "lexical"

        # BM25 search
        r = client.post("/search", json={"query": "refund policy"})
        assert r.status_code == 200
        search = r.json()
        assert search["mode"] == "lexical"
        assert len(search["results"]) >= 1
        top = search["results"][0]
        assert top["sources"] == ["bm25"]
        assert top["page"] == 1

        # Providers status: all unconfigured
        r = client.get("/providers/status")
        assert r.status_code == 200
        ps = r.json()
        assert ps["embedding"]["configured"] is False
        assert ps["llm"]["configured"] is False
        assert ps["reranker"]["configured"] is False

        # /ask: 503 (no LLM)
        r = client.post("/ask", json={"question": "What is the refund policy?"})
        assert r.status_code == 503
        assert "LLM provider not configured" in r.json()["detail"]

        # No-match search
        r = client.post("/search", json={"query": "quantum entanglement"})
        assert r.status_code == 200
        assert r.json()["results"] == []


# ---------------------------------------------------------------------------
# Flow B: Mocked Advanced RAG
# ---------------------------------------------------------------------------


class TestFlowBMockedRAG:
    """With mock providers: vector + hybrid retrieval, /ask with citations."""

    def test_full_flow(self, pdf_data: bytes, tmp_path: Path, monkeypatch):
        from enterprise_ai_document_assistant.api import dependencies
        from enterprise_ai_document_assistant.core.config import get_settings
        from enterprise_ai_document_assistant.providers.factory import Providers
        from enterprise_ai_document_assistant.providers.reranker import NoOpReranker
        from enterprise_ai_document_assistant.rag.pipeline import RAGPipeline
        from enterprise_ai_document_assistant.services.documents.storage import DocumentStore
        from enterprise_ai_document_assistant.services.retrieval.index import IndexService
        from enterprise_ai_document_assistant.services.retrieval.vector_store import VectorStore

        _reset_dependencies()
        settings = get_settings()
        monkeypatch.setattr(settings, "documents_dir", str(tmp_path / "documents"))
        monkeypatch.setattr(settings, "vector_store_path", str(tmp_path / "vector-store"))
        monkeypatch.setattr(settings, "retrieval_mode", "hybrid")

        mock_embed = MockEmbeddingProvider()
        mock_llm = MockLLMProvider()
        providers = Providers(embedding=mock_embed, llm=mock_llm, reranker=NoOpReranker())

        vs = VectorStore(
            path=settings.vector_store_path,
            collection_name=settings.chroma_collection,
            distance_fn=settings.chroma_distance_fn,
            embedding_model=mock_embed.model_name,
            embedding_dimension=mock_embed.dimension,
        )
        svc = IndexService(
            settings=settings,
            document_store=DocumentStore(settings.documents_dir),
            vector_store=vs,
            embedder=mock_embed,
        )
        pipeline = RAGPipeline(settings=settings, retriever=svc.retriever, llm=mock_llm)

        # Override FastAPI dependencies
        from enterprise_ai_document_assistant.api.main import app

        app.dependency_overrides[dependencies._providers] = lambda: providers
        app.dependency_overrides[dependencies._index_service] = lambda: svc
        app.dependency_overrides[dependencies._rag_pipeline] = lambda: pipeline

        client = TestClient(app)
        try:
            # Upload + index (now with embeddings)
            r = client.post("/documents", files={"file": ("test.pdf", pdf_data, "application/pdf")})
            assert r.status_code == 201
            doc_id = r.json()["id"]

            r = client.post(f"/documents/{doc_id}/index")
            assert r.status_code == 200
            idx = r.json()
            assert idx["chunks_indexed"] >= 1
            assert idx["vectors_added"] >= 1

            # Index status: vectors present, hybrid mode
            r = client.get("/index/status")
            status = r.json()
            assert status["vectors_present"] is True
            assert status["retrieval_mode"] == "hybrid"

            # Providers status: configured
            r = client.get("/providers/status")
            ps = r.json()
            assert ps["embedding"]["configured"] is True
            assert ps["embedding"]["model"] == "mock-embed-64"
            assert ps["embedding"]["dimension"] == 64
            assert ps["llm"]["configured"] is True
            assert ps["llm"]["model"] == "mock-llm-v1"

            # Hybrid search
            r = client.post("/search", json={"query": "refund policy"})
            assert r.status_code == 200
            search = r.json()
            assert search["mode"] == "hybrid"
            assert len(search["results"]) >= 1
            top = search["results"][0]
            assert "bm25" in top["sources"]

            # /ask: grounded answer with citations
            r = client.post("/ask", json={"question": "What is the refund policy?"})
            assert r.status_code == 200
            ask = r.json()
            assert ask["answer"] is not None
            assert ask["model"] == "mock-llm-v1"
            assert ask["mode"] == "hybrid"
            assert len(ask["citations"]) >= 1
            cite = ask["citations"][0]
            assert cite["filename"] == "test.pdf"
            assert cite["page"] >= 1
            assert "excerpt" in cite
            assert ask["tokens_used"] is not None
            assert ask["tokens_used"]["total_tokens"] == 150
            assert ask["reason"] is None

            # LLM was actually called
            assert mock_llm.call_count >= 1
        finally:
            app.dependency_overrides.clear()

    def test_abstention_no_results(self, pdf_data: bytes, tmp_path: Path, monkeypatch):
        """When no documents match, /ask returns answer=null with reason."""
        from enterprise_ai_document_assistant.api import dependencies
        from enterprise_ai_document_assistant.core.config import get_settings
        from enterprise_ai_document_assistant.providers.factory import Providers
        from enterprise_ai_document_assistant.providers.reranker import NoOpReranker
        from enterprise_ai_document_assistant.rag.pipeline import RAGPipeline
        from enterprise_ai_document_assistant.services.documents.storage import DocumentStore
        from enterprise_ai_document_assistant.services.retrieval.index import IndexService
        from enterprise_ai_document_assistant.services.retrieval.vector_store import VectorStore

        _reset_dependencies()
        settings = get_settings()
        monkeypatch.setattr(settings, "documents_dir", str(tmp_path / "documents"))
        monkeypatch.setattr(settings, "vector_store_path", str(tmp_path / "vector-store"))
        monkeypatch.setattr(settings, "retrieval_mode", "lexical")

        mock_llm = MockLLMProvider()
        providers = Providers(embedding=None, llm=mock_llm, reranker=NoOpReranker())

        vs = VectorStore(
            path=settings.vector_store_path,
            collection_name=settings.chroma_collection,
            distance_fn=settings.chroma_distance_fn,
            embedding_model=None,
            embedding_dimension=None,
        )
        svc = IndexService(
            settings=settings,
            document_store=DocumentStore(settings.documents_dir),
            vector_store=vs,
            embedder=None,
        )
        pipeline = RAGPipeline(settings=settings, retriever=svc.retriever, llm=mock_llm)

        from enterprise_ai_document_assistant.api.main import app

        app.dependency_overrides[dependencies._providers] = lambda: providers
        app.dependency_overrides[dependencies._index_service] = lambda: svc
        app.dependency_overrides[dependencies._rag_pipeline] = lambda: pipeline

        client = TestClient(app)
        try:
            # Don't upload any documents - empty index
            r = client.post("/ask", json={"question": "What is the refund policy?"})
            assert r.status_code == 200
            ask = r.json()
            assert ask["answer"] is None
            assert ask["reason"] == "no_relevant_context"
            assert ask["citations"] == []
            # LLM should NOT have been called (early abstention)
            assert mock_llm.call_count == 0
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Flow C: Failure and recovery
# ---------------------------------------------------------------------------


class TestFlowCFailureRecovery:
    """Unavailable providers: explicit errors, graceful degradation, data preserved."""

    def test_embedding_failure_degrades_to_lexical(
        self, pdf_data: bytes, tmp_path: Path, monkeypatch
    ):
        """When embedding provider fails during indexing, document is still indexed lexically."""
        from enterprise_ai_document_assistant.api import dependencies
        from enterprise_ai_document_assistant.core.config import get_settings
        from enterprise_ai_document_assistant.providers.factory import Providers
        from enterprise_ai_document_assistant.providers.reranker import NoOpReranker
        from enterprise_ai_document_assistant.rag.pipeline import RAGPipeline
        from enterprise_ai_document_assistant.services.documents.storage import DocumentStore
        from enterprise_ai_document_assistant.services.retrieval.index import IndexService
        from enterprise_ai_document_assistant.services.retrieval.vector_store import VectorStore

        _reset_dependencies()
        settings = get_settings()
        monkeypatch.setattr(settings, "documents_dir", str(tmp_path / "documents"))
        monkeypatch.setattr(settings, "vector_store_path", str(tmp_path / "vector-store"))
        monkeypatch.setattr(settings, "retrieval_mode", "hybrid")

        mock_llm = MockLLMProvider()
        fail_embed = FailingEmbeddingProvider()
        providers = Providers(embedding=fail_embed, llm=mock_llm, reranker=NoOpReranker())

        vs = VectorStore(
            path=settings.vector_store_path,
            collection_name=settings.chroma_collection,
            distance_fn=settings.chroma_distance_fn,
            embedding_model=fail_embed.model_name,
            embedding_dimension=fail_embed.dimension,
        )
        svc = IndexService(
            settings=settings,
            document_store=DocumentStore(settings.documents_dir),
            vector_store=vs,
            embedder=fail_embed,
        )
        pipeline = RAGPipeline(settings=settings, retriever=svc.retriever, llm=mock_llm)

        from enterprise_ai_document_assistant.api.main import app

        app.dependency_overrides[dependencies._providers] = lambda: providers
        app.dependency_overrides[dependencies._index_service] = lambda: svc
        app.dependency_overrides[dependencies._rag_pipeline] = lambda: pipeline

        client = TestClient(app)
        try:
            # Upload
            r = client.post("/documents", files={"file": ("test.pdf", pdf_data, "application/pdf")})
            assert r.status_code == 201
            doc_id = r.json()["id"]

            # Index: embedding fails but document is still indexed lexically
            r = client.post(f"/documents/{doc_id}/index")
            assert r.status_code == 200
            idx = r.json()
            assert idx["chunks_indexed"] >= 1
            assert idx["vectors_added"] == 0

            # Document is still searchable via BM25
            r = client.post("/search", json={"query": "refund"})
            assert r.status_code == 200
            assert len(r.json()["results"]) >= 1
        finally:
            app.dependency_overrides.clear()

    def test_llm_failure_returns_502(self, pdf_data: bytes, tmp_path: Path, monkeypatch):
        """When LLM provider fails during /ask, returns 502 (not 500)."""
        from enterprise_ai_document_assistant.api import dependencies
        from enterprise_ai_document_assistant.core.config import get_settings
        from enterprise_ai_document_assistant.providers.factory import Providers
        from enterprise_ai_document_assistant.providers.reranker import NoOpReranker
        from enterprise_ai_document_assistant.rag.pipeline import RAGPipeline
        from enterprise_ai_document_assistant.services.documents.storage import DocumentStore
        from enterprise_ai_document_assistant.services.retrieval.index import IndexService
        from enterprise_ai_document_assistant.services.retrieval.vector_store import VectorStore

        _reset_dependencies()
        settings = get_settings()
        monkeypatch.setattr(settings, "documents_dir", str(tmp_path / "documents"))
        monkeypatch.setattr(settings, "vector_store_path", str(tmp_path / "vector-store"))
        monkeypatch.setattr(settings, "retrieval_mode", "lexical")

        fail_llm = FailingLLMProvider()
        providers = Providers(embedding=None, llm=fail_llm, reranker=NoOpReranker())

        vs = VectorStore(
            path=settings.vector_store_path,
            collection_name=settings.chroma_collection,
            distance_fn=settings.chroma_distance_fn,
            embedding_model=None,
            embedding_dimension=None,
        )
        svc = IndexService(
            settings=settings,
            document_store=DocumentStore(settings.documents_dir),
            vector_store=vs,
            embedder=None,
        )
        pipeline = RAGPipeline(settings=settings, retriever=svc.retriever, llm=fail_llm)

        from enterprise_ai_document_assistant.api.main import app

        app.dependency_overrides[dependencies._providers] = lambda: providers
        app.dependency_overrides[dependencies._index_service] = lambda: svc
        app.dependency_overrides[dependencies._rag_pipeline] = lambda: pipeline

        client = TestClient(app)
        try:
            # Upload + index so there's context to retrieve
            r = client.post("/documents", files={"file": ("test.pdf", pdf_data, "application/pdf")})
            doc_id = r.json()["id"]
            client.post(f"/documents/{doc_id}/index")

            # /ask: LLM fails -> 502
            r = client.post("/ask", json={"question": "What is the refund policy?"})
            assert r.status_code == 502
            assert "LLM provider error" in r.json()["detail"]
        finally:
            app.dependency_overrides.clear()

    def test_previously_indexed_docs_still_searchable(
        self, pdf_data: bytes, tmp_path: Path, monkeypatch
    ):
        """After provider failure, previously indexed documents remain searchable."""
        from enterprise_ai_document_assistant.api import dependencies
        from enterprise_ai_document_assistant.core.config import get_settings
        from enterprise_ai_document_assistant.providers.factory import Providers
        from enterprise_ai_document_assistant.providers.reranker import NoOpReranker
        from enterprise_ai_document_assistant.rag.pipeline import RAGPipeline
        from enterprise_ai_document_assistant.services.documents.storage import DocumentStore
        from enterprise_ai_document_assistant.services.retrieval.index import IndexService
        from enterprise_ai_document_assistant.services.retrieval.vector_store import VectorStore

        _reset_dependencies()
        settings = get_settings()
        monkeypatch.setattr(settings, "documents_dir", str(tmp_path / "documents"))
        monkeypatch.setattr(settings, "vector_store_path", str(tmp_path / "vector-store"))
        monkeypatch.setattr(settings, "retrieval_mode", "lexical")

        # Phase 1: Index with working providers
        mock_embed = MockEmbeddingProvider()
        mock_llm = MockLLMProvider()
        good_providers = Providers(embedding=mock_embed, llm=mock_llm, reranker=NoOpReranker())

        vs = VectorStore(
            path=settings.vector_store_path,
            collection_name=settings.chroma_collection,
            distance_fn=settings.chroma_distance_fn,
            embedding_model=mock_embed.model_name,
            embedding_dimension=mock_embed.dimension,
        )
        doc_store = DocumentStore(settings.documents_dir)
        svc = IndexService(
            settings=settings,
            document_store=doc_store,
            vector_store=vs,
            embedder=mock_embed,
        )
        pipeline = RAGPipeline(settings=settings, retriever=svc.retriever, llm=mock_llm)

        from enterprise_ai_document_assistant.api.main import app

        app.dependency_overrides[dependencies._providers] = lambda: good_providers
        app.dependency_overrides[dependencies._index_service] = lambda: svc
        app.dependency_overrides[dependencies._rag_pipeline] = lambda: pipeline

        client = TestClient(app)
        try:
            r = client.post("/documents", files={"file": ("test.pdf", pdf_data, "application/pdf")})
            doc_id = r.json()["id"]
            r = client.post(f"/documents/{doc_id}/index")
            assert r.json()["vectors_added"] >= 1

            # Phase 2: Switch to failing providers (simulates service going down)
            fail_embed = FailingEmbeddingProvider()
            fail_llm = FailingLLMProvider()
            bad_providers = Providers(embedding=fail_embed, llm=fail_llm, reranker=NoOpReranker())

            # Rebuild index service with failing providers (same data dirs)
            vs2 = VectorStore(
                path=settings.vector_store_path,
                collection_name=settings.chroma_collection,
                distance_fn=settings.chroma_distance_fn,
                embedding_model=fail_embed.model_name,
                embedding_dimension=fail_embed.dimension,
            )
            svc2 = IndexService(
                settings=settings,
                document_store=DocumentStore(settings.documents_dir),
                vector_store=vs2,
                embedder=fail_embed,
            )
            pipeline2 = RAGPipeline(settings=settings, retriever=svc2.retriever, llm=fail_llm)

            app.dependency_overrides[dependencies._providers] = lambda: bad_providers
            app.dependency_overrides[dependencies._index_service] = lambda: svc2
            app.dependency_overrides[dependencies._rag_pipeline] = lambda: pipeline2

            # BM25 search still works (data was persisted)
            r = client.post("/search", json={"query": "refund"})
            assert r.status_code == 200
            assert len(r.json()["results"]) >= 1

            # /ask returns 502 (LLM unavailable) but doesn't crash
            r = client.post("/ask", json={"question": "refund?"})
            assert r.status_code == 502
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Regression: /providers/status with unknown embedding dimension
# ---------------------------------------------------------------------------


class UnknownDimEmbeddingProvider:
    """Embedding provider whose dimension is not yet known (simulates pre-first-embed state)."""

    def __init__(self, model: str = "mock-embed-unknown-dim"):
        self._model = model
        self._dimension: int | None = None

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def dimension(self) -> int:
        from enterprise_ai_document_assistant.providers.errors import EmbeddingProviderError

        if self._dimension is None:
            raise EmbeddingProviderError(
                "Embedding dimension is unknown; configure embedding_dimension or call embed first."
            )
        return self._dimension

    @property
    def dimension_or_none(self) -> int | None:
        return self._dimension

    def embed(self, texts: list[str]) -> list[list[float]]:
        dim = 128
        self._dimension = dim
        return [[0.1] * dim for _ in texts]


class TestProvidersStatusUnknownDimension:
    """Regression: GET /providers/status must not 500 when embedding dimension is unknown."""

    def test_status_with_unknown_dimension_returns_null(self, tmp_path: Path, monkeypatch) -> None:
        """Configured embedding with unknown dimension → dimension: null, no exception."""
        from enterprise_ai_document_assistant.api import dependencies
        from enterprise_ai_document_assistant.api.main import app
        from enterprise_ai_document_assistant.core.config import get_settings
        from enterprise_ai_document_assistant.providers.factory import Providers
        from enterprise_ai_document_assistant.providers.reranker import NoOpReranker
        from enterprise_ai_document_assistant.rag.pipeline import RAGPipeline
        from enterprise_ai_document_assistant.services.documents.storage import DocumentStore
        from enterprise_ai_document_assistant.services.retrieval.index import IndexService
        from enterprise_ai_document_assistant.services.retrieval.vector_store import VectorStore

        _reset_dependencies()
        settings = get_settings()
        monkeypatch.setattr(settings, "documents_dir", str(tmp_path / "documents"))
        monkeypatch.setattr(settings, "vector_store_path", str(tmp_path / "vector-store"))

        unknown_dim_embed = UnknownDimEmbeddingProvider()
        mock_llm = MockLLMProvider()
        providers = Providers(embedding=unknown_dim_embed, llm=mock_llm, reranker=NoOpReranker())

        vs = VectorStore(
            path=settings.vector_store_path,
            collection_name=settings.chroma_collection,
            distance_fn=settings.chroma_distance_fn,
            embedding_model=unknown_dim_embed.model_name,
            embedding_dimension=unknown_dim_embed.dimension_or_none,
        )
        svc = IndexService(
            settings=settings,
            document_store=DocumentStore(settings.documents_dir),
            vector_store=vs,
            embedder=unknown_dim_embed,
        )
        pipeline = RAGPipeline(settings=settings, retriever=svc.retriever, llm=mock_llm)

        app.dependency_overrides[dependencies._providers] = lambda: providers
        app.dependency_overrides[dependencies._index_service] = lambda: svc
        app.dependency_overrides[dependencies._rag_pipeline] = lambda: pipeline

        client = TestClient(app)
        try:
            r = client.get("/providers/status")
            assert r.status_code == 200, f"Expected 200, got {r.status_code}: {r.text}"
            body = r.json()
            assert body["embedding"]["configured"] is True
            assert body["embedding"]["model"] == "mock-embed-unknown-dim"
            assert body["embedding"]["dimension"] is None
            assert body["llm"]["configured"] is True
            assert body["llm"]["model"] == "mock-llm-v1"
        finally:
            app.dependency_overrides.clear()

    def test_status_with_known_dimension_returns_value(self, tmp_path: Path, monkeypatch) -> None:
        """Configured embedding with known dimension → dimension: 128."""
        from enterprise_ai_document_assistant.api import dependencies
        from enterprise_ai_document_assistant.api.main import app
        from enterprise_ai_document_assistant.core.config import get_settings
        from enterprise_ai_document_assistant.providers.factory import Providers
        from enterprise_ai_document_assistant.providers.reranker import NoOpReranker
        from enterprise_ai_document_assistant.rag.pipeline import RAGPipeline
        from enterprise_ai_document_assistant.services.documents.storage import DocumentStore
        from enterprise_ai_document_assistant.services.retrieval.index import IndexService
        from enterprise_ai_document_assistant.services.retrieval.vector_store import VectorStore

        _reset_dependencies()
        settings = get_settings()
        monkeypatch.setattr(settings, "documents_dir", str(tmp_path / "documents"))
        monkeypatch.setattr(settings, "vector_store_path", str(tmp_path / "vector-store"))

        known_dim_embed = MockEmbeddingProvider(model="mock-embed-128", dimension=128)
        mock_llm = MockLLMProvider()
        providers = Providers(embedding=known_dim_embed, llm=mock_llm, reranker=NoOpReranker())

        vs = VectorStore(
            path=settings.vector_store_path,
            collection_name=settings.chroma_collection,
            distance_fn=settings.chroma_distance_fn,
            embedding_model=known_dim_embed.model_name,
            embedding_dimension=known_dim_embed.dimension,
        )
        svc = IndexService(
            settings=settings,
            document_store=DocumentStore(settings.documents_dir),
            vector_store=vs,
            embedder=known_dim_embed,
        )
        pipeline = RAGPipeline(settings=settings, retriever=svc.retriever, llm=mock_llm)

        app.dependency_overrides[dependencies._providers] = lambda: providers
        app.dependency_overrides[dependencies._index_service] = lambda: svc
        app.dependency_overrides[dependencies._rag_pipeline] = lambda: pipeline

        client = TestClient(app)
        try:
            r = client.get("/providers/status")
            assert r.status_code == 200
            body = r.json()
            assert body["embedding"]["configured"] is True
            assert body["embedding"]["dimension"] == 128
        finally:
            app.dependency_overrides.clear()

    def test_status_with_no_embedding_provider(self, tmp_path: Path, monkeypatch) -> None:
        """No embedding provider configured → configured: false, dimension: null."""
        from enterprise_ai_document_assistant.api import dependencies
        from enterprise_ai_document_assistant.api.main import app
        from enterprise_ai_document_assistant.core.config import get_settings
        from enterprise_ai_document_assistant.providers.factory import Providers
        from enterprise_ai_document_assistant.providers.reranker import NoOpReranker
        from enterprise_ai_document_assistant.rag.pipeline import RAGPipeline
        from enterprise_ai_document_assistant.services.documents.storage import DocumentStore
        from enterprise_ai_document_assistant.services.retrieval.index import IndexService
        from enterprise_ai_document_assistant.services.retrieval.vector_store import VectorStore

        _reset_dependencies()
        settings = get_settings()
        monkeypatch.setattr(settings, "documents_dir", str(tmp_path / "documents"))
        monkeypatch.setattr(settings, "vector_store_path", str(tmp_path / "vector-store"))

        mock_llm = MockLLMProvider()
        providers = Providers(embedding=None, llm=mock_llm, reranker=NoOpReranker())

        vs = VectorStore(
            path=settings.vector_store_path,
            collection_name=settings.chroma_collection,
            distance_fn=settings.chroma_distance_fn,
            embedding_model=None,
            embedding_dimension=None,
        )
        svc = IndexService(
            settings=settings,
            document_store=DocumentStore(settings.documents_dir),
            vector_store=vs,
            embedder=None,
        )
        pipeline = RAGPipeline(settings=settings, retriever=svc.retriever, llm=mock_llm)

        app.dependency_overrides[dependencies._providers] = lambda: providers
        app.dependency_overrides[dependencies._index_service] = lambda: svc
        app.dependency_overrides[dependencies._rag_pipeline] = lambda: pipeline

        client = TestClient(app)
        try:
            r = client.get("/providers/status")
            assert r.status_code == 200
            body = r.json()
            assert body["embedding"]["configured"] is False
            assert body["embedding"]["model"] is None
            assert body["embedding"]["dimension"] is None
        finally:
            app.dependency_overrides.clear()
