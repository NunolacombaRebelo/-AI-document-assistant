# Retrieval Contract — Milestone 2 + Milestone 3 (Advanced RAG Infrastructure)

This contract defines the **data models and interfaces** for document processing, chunking,
indexing, retrieval, and (Milestone 3) grounded answer generation. It is the source of truth that
Backend Agent 2 implements against and Frontend Agent 3 consumes (via the HTTP endpoints in
`api.md`). It is owned by Agent 1 (`docs/contracts/`). Changes go through the contract change
procedure in `ownership.md`.

**Milestone 2 scope:** infrastructure + contracts + deterministic test doubles. **No real model
endpoints or API keys are configured or used.** The system must run in **lexical-only mode** with no
embedding provider present.

**Milestone 3 scope:** remote embedding providers, vector indexing + semantic retrieval, hybrid
search, optional reranking, and grounded answer generation. **No real model endpoints or API keys
are configured in the repository.** The system must still run in **lexical-only mode** with no
provider configured. Concrete providers, vector-store changes, and the RAG pipeline are Agent 2
responsibilities; this contract defines the interfaces they implement against. See ADRs 0009
(ChromaDB dimension strategy), 0010 (provider abstraction), and 0011 (RAG pipeline).

## Guiding invariants

1. **Lexical-only mode is first-class.** A missing embedding provider must NOT prevent document
   upload, chunking, lexical (BM25) indexing, or basic search. `retrieval_mode` defaults to
   `"lexical"`.
2. **No dummy semantic results.** The application must never fabricate vector/semantic search
   results. If vectors are not present, vector/hybrid modes degrade gracefully to lexical (or
   report "no vectors available") rather than returning fake matches.
3. **Embeddings are injected, not generated here.** Milestone 2 stores raw text + metadata and a
   zero-vector placeholder slot. A later milestone supplies real embeddings (through the planned
   `EmbeddingProvider` interface) without rebuilding the application.
4. **Document-level traceability.** Every chunk carries enough metadata to cite its source document
   and page. Citations are derived from chunk metadata, not from model output.
5. **No speculative abstractions.** Only the interfaces named below are defined; implementations are
   Agent 2's. No LangChain dependency is introduced unless its value is demonstrated.

## Configuration (from `core/config.py`)

| Setting | Default | Meaning |
| --- | --- | --- |
| `vector_store_path` | `.data/vector-store` | Persistent dir for embedded ChromaDB (git-ignored, volume-backed in Docker). |
| `chroma_collection` | `documents` | Chroma collection name for chunks. |
| `chroma_distance_fn` | `cosine` | Distance function for vector similarity. |
| `retrieval_mode` | `lexical` | `lexical` \| `vector` \| `hybrid`. |
| `rrf_k` | `60` | Reciprocal Rank Fusion constant (hybrid mode only). |
| `retrieval_top_k` | `10` | Candidates per retriever before fusion/rerank. |
| `rerank_enabled` | `false` | Whether to rerank the fused list (off by default). |
| `chunk_size_tokens` | `400` | Target tokens per chunk (approximate). |
| `chunk_overlap_tokens` | `60` | Overlap between consecutive chunks. |
| `embedding_provider` / `embedding_model` | `openai` / `text-embedding-3-small` | Configured but **not required**; empty key = lexical-only. |
| `embedding_base_url` / `embedding_api_key` | `None` | Optional OpenAI-compatible endpoint/key. Never logged. |

## Data models

### Chunk (the indexed unit)

A chunk is a contiguous passage of a document's extracted text. Agent 2 implements
`services/retrieval/models.py` (or equivalent) exposing at least:

```python
@dataclass(frozen=True)
class Chunk:
    id: str  # stable unique id: f"{document_id}:{chunk_index}" (UUID-safe, no path chars)
    document_id: str  # references DocumentMetadata.id (Milestone 1)
    filename: str  # original uploaded filename (sanitized), for display/citation
    page: int  # 1-based page number the chunk starts on (structure-aware)
    chunk_index: int  # 0-based position of this chunk within the document
    text: str  # the passage text (non-empty after trimming)
    char_start: int  # offset of the chunk within its page text (chunks never cross page boundaries)
    char_end: int  # exclusive end offset (within the same page text)
    created_at: str  # ISO-8601 UTC timestamp of indexing
    # Optional, populated only when embeddings exist (Milestone 3+):
    embedding: list[float] | None = None
```

Rules:
- `id` is globally unique across the collection and stable across reindexing of the same document
  version (so reindex can upsert rather than duplicate).
- `page` and `char_start`/`char_end` are required for citations and filtering. `char_start`/`char_end`
  are offsets within the chunk's **page** text (chunks are confined to a single page), not the whole
  document.
- Empty/whitespace-only passages are dropped (do not index empty chunks).

### Chunk metadata (stored in Chroma)

Each chunk stored in Chroma carries a **metadata dict** with exactly these keys (string values where
shown; numeric values may be stored as numbers but must round-trip):

| Key | Type | Notes |
| --- | --- | --- |
| `document_id` | string | Links back to the Milestone 1 document. |
| `filename` | string | Original sanitized filename. |
| `page` | int | 1-based page number. |
| `chunk_index` | int | 0-based index within the document. |
| `created_at` | string | ISO-8601 UTC. |

Chroma `id` = `Chunk.id`. Chroma `documents` field = `Chunk.text`. Chroma `embeddings` =
`Chunk.embedding` when a real embedding is present. In lexical-only mode (Milestone 2) the store
holds a **zero placeholder vector** to satisfy Chroma's add-time requirement; it is never used for
ranking and is replaced by a real vector on upsert in Milestone 3 (see the note below and
`docs/backend.md`).

### Search result

```python
@dataclass(frozen=True)
class SearchResult:
    chunk_id: str
    document_id: str
    filename: str
    page: int
    chunk_index: int
    text: str
    score: float  # fused/reranked score (higher = better); see scoring below
    sources: tuple[
        str, ...
    ]  # which retrievers contributed: e.g. ("bm25",), ("vector",), ("bm25","vector")
```

### Citation

A citation is derived from a `SearchResult`'s chunk metadata (never from model output):

```python
@dataclass(frozen=True)
class Citation:
    document_id: str
    filename: str
    page: int
    chunk_index: int
    excerpt: str  # short quote from the chunk (first ~200 chars, trimmed)
```

## Retrieval interfaces

Agent 2 implements these behind `providers/` + `services/retrieval/`. The signatures below are the
contract; internal implementation is free.

### Lexical (BM25)

```python
class BM25Index:
    def build(self, chunks: Sequence[Chunk]) -> None: ...
    def search(self, query: str, top_k: int) -> list[tuple[str, float]]:
        """Return [(chunk_id, bm25_score)] best-first. Deterministic. No network."""
```

- Uses `rank-bm25` (`BM25Okapi`). Tokenization must be simple and deterministic (lowercase,
  whitespace/punctuation split). An empty corpus returns `[]`.
- BM25 scores are non-negative; higher = more relevant.

### Vector similarity

```python
class VectorStore:
    def __init__(
        self,
        path: str,
        collection_name: str,
        distance_fn: str = "cosine",
        embedding_model: str | None = None,
        embedding_dimension: int | None = None,
    ) -> None:
        """Open (or create) the Chroma collection.

        In lexical-only mode (embedding_model=None), the collection stores text + metadata only.
        In vector mode, the collection name is versioned: {collection_name}_{model_slug}_{dimension}.
        See ADR 0009.
        """
        ...

    def add(self, chunks: Sequence[Chunk]) -> None:
        """Upsert chunks into Chroma.

        Chunks with embedding=None are stored WITHOUT a vector (text + metadata only).
        Chunks with a real embedding are upserted with that vector. The embedding dimension is
        validated against the collection's expected dimension before writing.
        """
        ...

    def query(self, embedding: list[float], top_k: int) -> list[tuple[str, float]]:
        """Return [(chunk_id, similarity_score)] best-first using the configured distance fn.

        Raises ValueError if no real vectors are present.
        """
        ...
```

- Backed by embedded ChromaDB (persistent, `vector_store_path`). The collection name is derived
  from `(chroma_collection, embedding_model, embedding_dimension)` per ADR 0009.
- Must be safe to call when the collection is empty (returns `[]`).
- **Must not** call any embedding model for *query* vectors; it receives already-computed query
  vectors.
- In lexical-only mode, `add` omits the `embeddings` field entirely (no placeholder vectors).

> **Chroma `add` and embeddings.** ChromaDB's `add`/`upsert` accepts an optional `embeddings` field.
> In **lexical-only mode** (no embedding provider configured), the `VectorStore` calls `add`/
> `upsert` **without** the `embeddings` field — ChromaDB stores the text and metadata only, no
> vector is written, and no embedding model runs. This replaces the Milestone 2 zero-vector
> placeholder (see ADR 0009). In **vector mode** (a real embedding provider is configured), the
> `VectorStore` writes the provider's vectors. The collection name is versioned by embedding model
> and dimension (e.g. `documents_text-embedding-3-small_1536`) so incompatible vectors never mix.
> `vectors_present` is `True` only when the active collection contains at least one real embedding.
> `VectorStore.query` raises if called when no real vectors are present, so the application never
> presents placeholder or missing vectors as semantic results.

### Embedding provider (Milestone 3 interface)

```python
class EmbeddingProvider(Protocol):
    """Maps text to fixed-dimension vectors via a remote API."""

    @property
    def model_name(self) -> str:
        """The model identifier (e.g. 'text-embedding-3-small')."""
        ...

    @property
    def dimension(self) -> int:
        """The output vector dimension (e.g. 1536). Must be known before the first call."""
        ...

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of texts. Returns one vector per input text, in order.

        Raises:
            EmbeddingProviderError: on network failure, timeout, rate limit, or 4xx/5xx.
        """
        ...
```

> **Status:** this interface is **defined** in this contract. In Milestone 2 the `Retriever` takes
> an untyped `embedder: object | None` and runs lexical-only; no concrete provider is wired up. In
> Milestone 3, Agent 2 implements a concrete `OpenAICompatibleEmbeddingProvider` against
> `embedding_base_url` / `embedding_api_key` (using `httpx`, no `openai` SDK). The `dimension`
> property is required so the `VectorStore` can validate before the first write (ADR 0009). Tests
> use a deterministic test double (e.g. hash-based fixed-dimension vectors) — see testing section.
> See ADR 0010 for the full provider abstraction design.

### Hybrid fusion (Reciprocal Rank Fusion)

```python
def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[str]], k: int = 60
) -> list[tuple[str, float]]:
    """Fuse multiple ranked lists of chunk_ids.

    score(c) = sum over each list L containing c of 1 / (k + rank_L(c))   (rank is 1-based).
    Returns [(chunk_id, fused_score)] sorted by fused_score descending, ties broken by chunk_id
    ascending for determinism.
    """
```

- RRF is the standard hybrid combiner. It requires no model and is fully deterministic.
- `k` comes from `rrf_k`. Each retriever contributes one ranked list (truncated to `retrieval_top_k`).

### Optional reranking

```python
def rerank(query: str, results: Sequence[SearchResult]) -> list[SearchResult]:
    """Reorder results for the query. Disabled by default (rerank_enabled=False)."""
```

- When disabled, `rerank` is the identity function. A real reranker is a later-milestone concern;
  it must not require a model in Milestone 2.

### Retrieval service (orchestration)

```python
class Retriever:
    def __init__(
        self,
        settings,
        bm25: BM25Index,
        vector: VectorStore | None,
        embedder: object | None,  # EmbeddingProvider (planned); untyped in Milestone 2
    ): ...
    def search(self, query: str, top_k: int | None = None) -> list[SearchResult]:
        """Run the configured mode and return fused, optionally-reranked results.

        - lexical: BM25 only.
        - vector:  requires vectors present; if none, degrade to lexical (log a warning).
        - hybrid:  BM25 + vector (if vectors present), fused via RRF. If no vectors, lexical only.
        """
```

- The retriever **must** return results in lexical-only mode with `vector=None` and
  `embedder=None`. This is the no-provider guarantee.

## LLM provider (Milestone 3 interface)

```python
class LLMProvider(Protocol):
    """Generates text via a remote chat-completion API."""

    @property
    def model_name(self) -> str:
        """The model identifier (e.g. 'gpt-4o-mini')."""
        ...

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        """Generate a completion. Returns an LLMResponse with text + usage.

        Raises:
            LLMProviderError: on network failure, timeout, rate limit, or 4xx/5xx.
        """
        ...
```

```python
@dataclass(frozen=True)
class LLMResponse:
    text: str
    model: str
    usage: TokenUsage | None  # prompt_tokens, completion_tokens, total_tokens (if available)


@dataclass(frozen=True)
class TokenUsage:
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
```

> **Status:** defined in this contract. Agent 2 implements a concrete
> `OpenAICompatibleLLMProvider` using `httpx` against `llm_base_url` / `llm_api_key`. The `stream`
> method is defined in the interface but is **not required** for Milestone 3; the concrete class may
> raise `NotImplementedError`. See ADR 0010.

## Reranker (Milestone 3 interface, optional)

```python
class Reranker(Protocol):
    """Reorders retrieval results for a query. Optional; disabled by default."""

    def rerank(self, query: str, results: list[SearchResult]) -> list[SearchResult]:
        """Return the results reordered by relevance. Must not raise on provider failure —
        return the input unchanged (graceful fallback)."""
        ...
```

> **Status:** defined in this contract. Agent 2 implements a concrete reranker (e.g.
> `OpenAICompatibleReranker`) when `rerank_enabled` is `true`. When disabled or unavailable, the
> `Retriever` uses the identity function. See ADR 0010.

## RAG pipeline (Milestone 3 interface)

```python
class RAGPipeline:
    """Orchestrates question → retrieve → select context → generate → validate citations."""

    def __init__(
        self,
        settings: Settings,
        retriever: Retriever,
        llm: LLMProvider | None,
    ) -> None: ...

    def ask(self, question: str, top_k: int | None = None) -> AskResult:
        """Answer a question grounded in retrieved document context.

        Returns an AskResult with:
        - answer: str | None (None if abstained)
        - citations: list[Citation] (validated against retrieved chunks)
        - mode: str (effective retrieval mode)
        - model: str | None (LLM model name)
        - tokens_used: TokenUsage | None
        - reason: str | None (present only when answer is None)
        """
        ...
```

```python
@dataclass(frozen=True)
class AskResult:
    answer: str | None
    citations: list[Citation]
    mode: str
    model: str | None
    tokens_used: TokenUsage | None
    reason: str | None  # "no_relevant_context" | "model_abstained" | None
```

> **Status:** defined in this contract. Agent 2 implements `RAGPipeline` in `rag/pipeline.py`.
> The pipeline stages, trust boundaries, prompt injection resistance, and citation validation are
> specified in ADR 0011. The `/ask` endpoint (Agent 2) calls `RAGPipeline.ask()` and maps
> `AskResult` to the API response in `api.md`.

## Index lifecycle & reindexing

- **Index a document:** after upload + extraction (Milestone 1), chunk the text (structure-aware,
  page boundaries preserved), then `BM25Index.build` (or incremental add) and `VectorStore.add`
  (vectors only if available). Indexing a document is idempotent: reindexing the same document
  version replaces its chunks (upsert by `Chunk.id`) rather than duplicating them.
- **Remove a document:** deleting a document (Milestone 1 storage) removes its chunks from both the
  BM25 corpus and the Chroma collection.
- **Rebuild:** a full rebuild re-chunks all documents and rebuilds both indexes. Supported for
  recovery; not required to run on every start.
- **Persistence:** Chroma persists to `vector_store_path` (volume-backed in Docker). The BM25 index
  is rebuilt from stored chunks on startup (it is not separately persisted) — this keeps a single
  source of truth (the chunks) and avoids two divergent stores.
- **Status:** the index exposes counts (documents indexed, chunks indexed, vectors present) for the
  `GET /index/status` endpoint.

## Citation & filtering guarantees

- Every `SearchResult` resolves to exactly one source document + page via its chunk metadata.
- Filtering by `document_id`, `filename`, or `page` is supported via Chroma metadata where useful,
  and always possible post-hoc from `SearchResult` fields.
- Citations are computed from chunk metadata only; the system never invents a source.

## Testing requirements (deterministic, no network/models)

### Milestone 2 (existing)

- **ChromaDB initialization & persistence:** create a client against a temp dir, create/get the
  collection, persist, reopen, and confirm data survives (no external service).
- **Collection lifecycle:** create, upsert, delete-by-document, count.
- **Metadata contract validation:** a stored chunk's metadata dict contains exactly the documented
  keys with correct types; round-trips through Chroma.
- **BM25 determinism:** same corpus + query → same ranked ids/scores; empty corpus → `[]`.
- **RRF math:** known small example produces the expected fused scores (assert exact values).
- **No-provider operation:** `Retriever(vector=None, embedder=None)` in `lexical` mode returns
  correct BM25 results; `hybrid` mode with no vectors degrades to lexical (no crash, no dummy
  results).
- **Deterministic embedding double:** a fixed hash-based embedder yields stable vectors so vector
  path tests are reproducible without a model.

### Milestone 3 (new)

- **ChromaDB lexical-only add (no embeddings):** `VectorStore.add` in lexical-only mode (no
  `embedding_model`) stores text + metadata without writing any vector. Verify `collection.count()`
  reflects the stored chunks and that no dimension is set on the collection.
- **ChromaDB dimension validation:** adding a vector with the wrong dimension to a dimensioned
  collection raises a clear error (not a silent truncation).
- **Collection versioning:** creating a `VectorStore` with a different `embedding_model` or
  `embedding_dimension` produces a different collection name. The old collection is not modified.
- **Mock embedding provider:** a deterministic `MockEmbeddingProvider` (hash-based, fixed
  dimension) satisfies the `EmbeddingProvider` Protocol. Tests inject it into `Retriever` and
  `RAGPipeline` without any network call.
- **Mock LLM provider:** a deterministic `MockLLMProvider` returns a fixed string (or a
  configurable response) and satisfies the `LLMProvider` Protocol. Tests inject it into
  `RAGPipeline` without any network call.
- **RAG pipeline (offline):** with mock providers, `RAGPipeline.ask()` returns a structured
  `AskResult` with a non-null answer, validated citations, and the correct mode. With no LLM
  provider, `ask()` returns a clear error (not a crash).
- **Citation validation:** a mock LLM response containing a citation to a non-retrieved chunk has
  that citation dropped from the result. A citation to a retrieved chunk is preserved.
- **Abstention:** with an empty retrieval result set, `ask()` returns `answer=None` and
  `reason="no_relevant_context"`.
- **Provider error handling:** a mock provider that raises `EmbeddingProviderError` /
  `LLMProviderError` is caught by the pipeline and mapped to a structured error (not a 500 crash).
- **`/providers/status` (offline):** with no providers configured, the endpoint returns
  `{"embedding": {"configured": false}, "llm": {"configured": false}, "reranker":
  {"configured": false}}`. With mock providers, it returns `configured: true` and the model name.
  It must **not** make any network call.
