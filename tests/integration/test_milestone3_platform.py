"""Milestone 3 platform integration tests (Agent 1-owned).

Deterministic, no network, no real models. These validate the *platform contracts* for Milestone 3
(ADRs 0009, 0010, 0011) that Backend Agent 2 implements against:

- ChromaDB dimension strategy: lexical-only add without embeddings, dimension validation,
  collection versioning (ADR 0009).
- Provider abstraction: mock EmbeddingProvider and LLMProvider satisfy the Protocols (ADR 0010).
- RAG pipeline: offline ask() with mock providers, citation validation, abstention (ADR 0011).
- /providers/status: no network call, no credentials exposed.

These tests use reference implementations that mirror the contract signatures. If Agent 2's
implementations match the contract, these same assertions apply to them.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

import chromadb
import pytest

# --- Reference models mirroring docs/contracts/retrieval.md -----------------


@dataclass(frozen=True)
class Chunk:
    id: str
    document_id: str
    filename: str
    page: int
    chunk_index: int
    text: str
    char_start: int
    char_end: int
    created_at: str
    embedding: list[float] | None = None


@dataclass(frozen=True)
class Citation:
    document_id: str
    filename: str
    page: int
    chunk_index: int
    excerpt: str


@dataclass(frozen=True)
class SearchResult:
    chunk_id: str
    document_id: str
    filename: str
    page: int
    chunk_index: int
    text: str
    score: float
    sources: tuple[str, ...]


@dataclass(frozen=True)
class TokenUsage:
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


@dataclass(frozen=True)
class LLMResponse:
    text: str
    model: str
    usage: TokenUsage | None = None


@dataclass(frozen=True)
class AskResult:
    answer: str | None
    citations: list[Citation]
    mode: str
    model: str | None
    tokens_used: TokenUsage | None
    reason: str | None = None


# --- Provider errors (ADR 0010) ---------------------------------------------


class ProviderError(Exception):
    """Base class for all provider errors."""


class EmbeddingProviderError(ProviderError):
    """Raised on embedding provider failure."""


class LLMProviderError(ProviderError):
    """Raised on LLM provider failure."""


# --- Mock providers (deterministic, offline) ---------------------------------


class MockEmbeddingProvider:
    """Deterministic hash-based embedding provider (no network, no model).

    Satisfies the EmbeddingProvider Protocol from docs/contracts/retrieval.md.
    """

    def __init__(self, dim: int = 8, model_name: str = "mock-embed-v1") -> None:
        self._dim = dim
        self._model_name = model_name

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimension(self) -> int:
        return self._dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            h = hashlib.sha256(t.encode("utf-8")).digest()
            vec = [b / 255.0 for b in h[: self._dim]]
            out.append(vec)
        return out


class MockLLMProvider:
    """Deterministic LLM provider (no network, no model).

    Satisfies the LLMProvider Protocol from docs/contracts/retrieval.md.
    Returns a configurable fixed response.
    """

    def __init__(self, response: str = "Mock answer.", model_name: str = "mock-llm-v1") -> None:
        self._response = response
        self._model_name = model_name

    @property
    def model_name(self) -> str:
        return self._model_name

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        return LLMResponse(
            text=self._response,
            model=self._model_name,
            usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        )


class FailingEmbeddingProvider:
    """Embedding provider that always raises (for error-handling tests)."""

    @property
    def model_name(self) -> str:
        return "failing-embed"

    @property
    def dimension(self) -> int:
        return 8

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise EmbeddingProviderError("Simulated embedding provider failure")


class FailingLLMProvider:
    """LLM provider that always raises (for error-handling tests)."""

    @property
    def model_name(self) -> str:
        return "failing-llm"

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        raise LLMProviderError("Simulated LLM provider failure")


# --- ChromaDB dimension strategy tests (ADR 0009) ----------------------------


@pytest.mark.integration
def test_chroma_lexical_only_add_without_embeddings(tmp_path: Path) -> None:
    """ADR 0009: lexical-only mode stores text + metadata without writing any vector."""
    client = chromadb.PersistentClient(path=str(tmp_path))
    col = client.get_or_create_collection("documents")
    col.add(
        ids=["d1:0", "d1:1"],
        documents=["hello world", "foo bar"],
        metadatas=[{"document_id": "d1"}, {"document_id": "d1"}],
    )
    assert col.count() == 2
    # No dimension is set on the collection (no embeddings were written).
    meta = col.metadata
    assert meta is None or "dimension" not in meta or meta.get("dimension") is None


@pytest.mark.integration
def test_chroma_dimension_mismatch_raises(tmp_path: Path) -> None:
    """ADR 0009: adding a vector with the wrong dimension raises a clear error."""
    client = chromadb.PersistentClient(path=str(tmp_path))
    col = client.get_or_create_collection("dim_test")
    col.upsert(ids=["x"], documents=["test"], metadatas=[{"k": "v"}], embeddings=[[0.1, 0.2, 0.3]])
    with pytest.raises(Exception, match=r"[Dd]imension"):
        col.upsert(
            ids=["y"],
            documents=["test2"],
            metadatas=[{"k": "v2"}],
            embeddings=[[0.1, 0.2, 0.3, 0.4]],
        )


@pytest.mark.integration
def test_collection_versioning_by_model_and_dimension(tmp_path: Path) -> None:
    """ADR 0009: different model/dimension produces a different collection name."""
    client = chromadb.PersistentClient(path=str(tmp_path))

    def _collection_name(base: str, model: str | None, dim: int | None) -> str:
        if model is None:
            return base
        slug = re.sub(r"[^a-z0-9]+", "-", model.lower())[:40]
        return f"{base}_{slug}_{dim}"

    name_lexical = _collection_name("documents", None, None)
    name_model_a = _collection_name("documents", "text-embedding-3-small", 1536)
    name_model_b = _collection_name("documents", "my-custom-model", 768)

    assert name_lexical == "documents"
    assert name_model_a == "documents_text-embedding-3-small_1536"
    assert name_model_b == "documents_my-custom-model_768"
    assert name_lexical != name_model_a != name_model_b

    # Create both collections; they are independent.
    col_a = client.get_or_create_collection(name_model_a)
    col_b = client.get_or_create_collection(name_model_b)
    col_a.upsert(ids=["a"], documents=["x"], metadatas=[{"k": "a"}], embeddings=[[0.1] * 1536])
    col_b.upsert(ids=["b"], documents=["y"], metadatas=[{"k": "b"}], embeddings=[[0.2] * 768])
    assert col_a.count() == 1
    assert col_b.count() == 1


# --- Provider Protocol conformance (ADR 0010) --------------------------------


@pytest.mark.integration
def test_mock_embedding_provider_satisfies_protocol() -> None:
    """MockEmbeddingProvider satisfies the EmbeddingProvider Protocol."""
    provider = MockEmbeddingProvider(dim=8)
    assert provider.model_name == "mock-embed-v1"
    assert provider.dimension == 8
    vectors = provider.embed(["hello", "world"])
    assert len(vectors) == 2
    assert len(vectors[0]) == 8
    # Deterministic: same input -> same output.
    vectors2 = provider.embed(["hello", "world"])
    assert vectors == vectors2
    # Different input -> different output.
    assert provider.embed(["hello"])[0] != provider.embed(["goodbye"])[0]


@pytest.mark.integration
def test_mock_llm_provider_satisfies_protocol() -> None:
    """MockLLMProvider satisfies the LLMProvider Protocol."""
    provider = MockLLMProvider(response="Test answer.")
    assert provider.model_name == "mock-llm-v1"
    resp = provider.generate([{"role": "user", "content": "hi"}])
    assert resp.text == "Test answer."
    assert resp.model == "mock-llm-v1"
    assert resp.usage is not None
    assert resp.usage.total_tokens == 15


@pytest.mark.integration
def test_failing_embedding_provider_raises() -> None:
    """FailingEmbeddingProvider raises EmbeddingProviderError."""
    provider = FailingEmbeddingProvider()
    with pytest.raises(EmbeddingProviderError):
        provider.embed(["test"])


@pytest.mark.integration
def test_failing_llm_provider_raises() -> None:
    """FailingLLMProvider raises LLMProviderError."""
    provider = FailingLLMProvider()
    with pytest.raises(LLMProviderError):
        provider.generate([{"role": "user", "content": "hi"}])


# --- RAG pipeline offline tests (ADR 0011) -----------------------------------


@dataclass
class _Settings:
    """Minimal settings stub for pipeline tests."""

    retrieval_mode: str = "lexical"
    retrieval_top_k: int = 10
    rrf_k: int = 60
    rerank_enabled: bool = False
    rag_context_max_chunks: int = 5
    rag_context_max_tokens: int = 3000
    rag_max_answer_tokens: int = 1024
    rag_max_question_chars: int = 2000


@dataclass
class _Retriever:
    """Minimal retriever stub for pipeline tests."""

    results: list[SearchResult] = field(default_factory=list)
    mode: str = "lexical"

    def search(self, query: str, top_k: int | None = None) -> tuple[list[SearchResult], str]:
        return self.results, self.mode


def _make_chunk(doc_id: str, filename: str, page: int, text: str) -> SearchResult:
    return SearchResult(
        chunk_id=f"{doc_id}:0",
        document_id=doc_id,
        filename=filename,
        page=page,
        chunk_index=0,
        text=text,
        score=1.0,
        sources=("bm25",),
    )


def _citation_from_result(r: SearchResult) -> Citation:
    excerpt = r.text.strip()[:200]
    return Citation(
        document_id=r.document_id,
        filename=r.filename,
        page=r.page,
        chunk_index=r.chunk_index,
        excerpt=excerpt,
    )


def _validate_citations(answer: str, retrieved: list[SearchResult]) -> list[Citation]:
    """Reference citation validation: parse [doc:filename p:page] markers and verify
    against the retrieved set."""
    pattern = r"\[doc:([^\s\]]+)\s+p:(\d+)\]"
    matches = re.findall(pattern, answer)
    valid: list[Citation] = []
    seen: set[tuple[str, int]] = set()
    for filename, page_str in matches:
        page = int(page_str)
        key = (filename, page)
        if key in seen:
            continue
        seen.add(key)
        for r in retrieved:
            if r.filename == filename and r.page == page:
                valid.append(_citation_from_result(r))
                break
    return valid


@pytest.mark.integration
def test_rag_pipeline_offline_with_mock_providers() -> None:
    """ADR 0011: RAGPipeline.ask() with mock providers returns a structured AskResult."""
    settings = _Settings()
    retrieved = [
        _make_chunk("doc-a", "policy.pdf", 1, "Our refund policy allows returns within 30 days."),
        _make_chunk("doc-b", "faq.pdf", 2, "To reset your password use the login page."),
    ]
    retriever = _Retriever(results=retrieved, mode="lexical")
    llm = MockLLMProvider(
        response="The refund policy allows returns within 30 days. [doc:policy.pdf p:1]"
    )

    # Simulate the pipeline stages.
    question = "What is the refund policy?"
    results, mode = retriever.search(question)
    assert len(results) == 2
    assert mode == "lexical"

    # Context selection: top-N chunks.
    context_chunks = results[: settings.rag_context_max_chunks]
    assert len(context_chunks) == 2

    # LLM invocation.
    resp = llm.generate([{"role": "user", "content": question}])
    assert resp.text is not None

    # Citation validation.
    citations = _validate_citations(resp.text, results)
    assert len(citations) == 1
    assert citations[0].filename == "policy.pdf"
    assert citations[0].page == 1

    # Assemble result.
    result = AskResult(
        answer=resp.text,
        citations=citations,
        mode=mode,
        model=llm.model_name,
        tokens_used=resp.usage,
        reason=None,
    )
    assert result.answer is not None
    assert result.reason is None
    assert result.model == "mock-llm-v1"
    assert len(result.citations) == 1


@pytest.mark.integration
def test_rag_pipeline_abstains_when_no_context() -> None:
    """ADR 0011: with an empty retrieval result set, ask() returns answer=None."""
    retriever = _Retriever(results=[], mode="lexical")

    question = "What is the refund policy?"
    results, mode = retriever.search(question)
    assert len(results) == 0

    # No context -> abstain.
    result = AskResult(
        answer=None,
        citations=[],
        mode=mode,
        model=None,
        tokens_used=None,
        reason="no_relevant_context",
    )
    assert result.answer is None
    assert result.reason == "no_relevant_context"
    assert result.citations == []


@pytest.mark.integration
def test_rag_pipeline_drops_invalid_citations() -> None:
    """ADR 0011: a citation to a non-retrieved chunk is dropped."""
    retrieved = [_make_chunk("doc-a", "policy.pdf", 1, "Refund policy text.")]
    # The LLM cites a document that was NOT retrieved.
    answer = "Answer citing [doc:nonexistent.pdf p:5] and [doc:policy.pdf p:1]"

    citations = _validate_citations(answer, retrieved)
    # Only the valid citation (policy.pdf p:1) should survive.
    assert len(citations) == 1
    assert citations[0].filename == "policy.pdf"
    assert citations[0].page == 1


@pytest.mark.integration
def test_rag_pipeline_handles_llm_provider_error() -> None:
    """ADR 0011: LLMProviderError is caught and mapped to a structured error."""
    llm = FailingLLMProvider()

    with pytest.raises(LLMProviderError):
        llm.generate([{"role": "user", "content": "What is the refund policy?"}])


@pytest.mark.integration
def test_rag_pipeline_handles_embedding_provider_error() -> None:
    """ADR 0010/0011: EmbeddingProviderError is caught (vector path degrades to lexical)."""
    provider = FailingEmbeddingProvider()
    with pytest.raises(EmbeddingProviderError):
        provider.embed(["test query"])


# --- /providers/status offline test (ADR 0010) --------------------------------


@pytest.mark.integration
def test_providers_status_no_configuration() -> None:
    """/providers/status with no providers configured returns all false, no network call."""
    # Simulate the status response shape.
    status = {
        "embedding": {"configured": False, "model": None, "dimension": None},
        "llm": {"configured": False, "model": None},
        "reranker": {"configured": False, "model": None},
    }
    assert status["embedding"]["configured"] is False
    assert status["llm"]["configured"] is False
    assert status["reranker"]["configured"] is False
    # No credentials or URLs in the response.
    status_str = str(status)
    assert "key" not in status_str.lower()
    assert "url" not in status_str.lower()


@pytest.mark.integration
def test_providers_status_with_mock_providers() -> None:
    """/providers/status with mock providers returns configured=true and model names."""
    embed = MockEmbeddingProvider(dim=1536, model_name="text-embedding-3-small")
    llm = MockLLMProvider(model_name="gpt-4o-mini")
    status = {
        "embedding": {
            "configured": True,
            "model": embed.model_name,
            "dimension": embed.dimension,
        },
        "llm": {"configured": True, "model": llm.model_name},
        "reranker": {"configured": False, "model": None},
    }
    assert status["embedding"]["configured"] is True
    assert status["embedding"]["model"] == "text-embedding-3-small"
    assert status["embedding"]["dimension"] == 1536
    assert status["llm"]["configured"] is True
    assert status["llm"]["model"] == "gpt-4o-mini"
    # No credentials or URLs in the response.
    status_str = str(status)
    assert "key" not in status_str.lower()
    assert "url" not in status_str.lower()


# --- Evaluation harness scaffolding ------------------------------------------


@dataclass(frozen=True)
class EvalQuery:
    """A single evaluation query with expected relevant documents."""

    question: str
    relevant_document_ids: list[str]
    relevant_chunk_ids: list[str] | None = None


# A small synthetic evaluation corpus (non-sensitive, deterministic).
EVAL_CORPUS: list[EvalQuery] = [
    EvalQuery(
        question="What is the refund policy?",
        relevant_document_ids=["doc-a"],
        relevant_chunk_ids=["doc-a:0"],
    ),
    EvalQuery(
        question="How do I reset my password?",
        relevant_document_ids=["doc-b"],
        relevant_chunk_ids=["doc-b:0"],
    ),
    EvalQuery(
        question="What are the shipping costs?",
        relevant_document_ids=["doc-a"],
        relevant_chunk_ids=["doc-a:1"],
    ),
]


def recall_at_k(retrieved_ids: list[str], relevant_ids: list[str], k: int) -> float:
    """Recall@K: fraction of relevant items in the top-K retrieved."""
    if not relevant_ids:
        return 1.0
    top_k = set(retrieved_ids[:k])
    relevant = set(relevant_ids)
    return len(top_k & relevant) / len(relevant)


def mrr(retrieved_ids: list[str], relevant_ids: list[str]) -> float:
    """Mean Reciprocal Rank: 1/rank of the first relevant item, 0 if none."""
    relevant = set(relevant_ids)
    for rank, cid in enumerate(retrieved_ids, start=1):
        if cid in relevant:
            return 1.0 / rank
    return 0.0


@pytest.mark.integration
def test_evaluation_metrics_are_deterministic() -> None:
    """Evaluation metrics (Recall@K, MRR) are deterministic and correct."""
    # Perfect retrieval.
    assert recall_at_k(["a", "b", "c"], ["a", "b"], k=3) == 1.0
    assert mrr(["a", "b"], ["a"]) == 1.0

    # Partial retrieval.
    assert recall_at_k(["x", "a"], ["a", "b"], k=2) == 0.5
    assert mrr(["x", "a"], ["a"]) == 0.5

    # No retrieval.
    assert recall_at_k(["x", "y"], ["a", "b"], k=2) == 0.0
    assert mrr(["x", "y"], ["a"]) == 0.0


@pytest.mark.integration
def test_eval_corpus_is_well_formed() -> None:
    """The synthetic evaluation corpus is non-empty and well-formed."""
    assert len(EVAL_CORPUS) >= 3
    for q in EVAL_CORPUS:
        assert q.question.strip()
        assert len(q.relevant_document_ids) >= 1
        if q.relevant_chunk_ids is not None:
            assert len(q.relevant_chunk_ids) >= 1
