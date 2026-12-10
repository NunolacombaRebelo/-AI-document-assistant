# Backend — Enterprise AI Document Assistant

Backend engineering documentation (Agent 2). The backend is a FastAPI modular monolith: one Python
package, one app object, business logic in `services/`, thin HTTP handlers in `api/`.

## Status

- **Milestone 1 (Document Management): implemented.** PDF upload, validation, text extraction,
  local persistence, listing, and status retrieval are functional and tested.
- **Milestone 2 (Document Processing, Indexing & Lexical Retrieval): implemented.** Structure-aware
  chunking, BM25 lexical indexing, embedded-ChromaDB vector store, indexing lifecycle, and the
  `POST /documents/{id}/index`, `GET /index/status`, `POST /search` endpoints are functional and
  tested.
- **Milestone 3 (Advanced RAG): implemented.** OpenAI-compatible embedding and LLM providers
  (httpx, no SDK), dimension-versioned ChromaDB collections (ADR 0009), vector + hybrid retrieval,
  optional reranking, RAG pipeline with grounded answer generation and citation validation (ADR
  0011), and the `POST /ask` + `GET /providers/status` endpoints. The system still runs in
  **lexical-only mode** with no provider configured by default; real providers activate when the
  user supplies credentials.
- `GET /health` (Phase 0 contract) remains operational.

## Layout

```
src/enterprise_ai_document_assistant/
├─ api/
│  ├─ main.py          # app object; includes all routers; GET /health
│  ├─ documents.py     # thin HTTP router for /documents (no business logic)
│  ├─ retrieval.py     # thin HTTP router for /index/status, /search, /documents/{id}/index
│  ├─ ask.py           # thin HTTP router for /ask, /providers/status (Milestone 3)
│  └─ dependencies.py  # shared FastAPI dependency wiring (IndexService, Providers, RAGPipeline)
├─ core/
│  └─ config.py        # Settings (Agent 1-owned; extended with Milestone 3 provider/RAG settings)
├─ providers/         # Milestone 3
│  ├─ errors.py        # ProviderError hierarchy (Embedding/LLM/Reranker)
│  ├─ embedding.py     # OpenAICompatibleEmbeddingProvider (httpx, batching, retries, validation)
│  ├─ llm.py           # OpenAICompatibleLLMProvider (httpx, retries, usage extraction)
│  ├─ reranker.py      # NoOpReranker + OpenAICompatibleReranker (optional, graceful fallback)
│  └─ factory.py       # ProviderFactory — resolves providers from Settings (None when unconfigured)
├─ rag/               # Milestone 3
│  ├─ prompts.py       # system prompt template (injection-resistant) + abstention phrase
│  ├─ citations.py     # citation parsing + validation against retrieved chunks
│  └─ pipeline.py      # RAGPipeline (retrieve → select → prompt → generate → validate → respond)
└─ services/
   ├─ documents/       # Milestone 1
   │  ├─ models.py     # Pydantic request/response models + DocumentStatus
   │  ├─ validation.py # upload validation (type, size, magic, safe filename)
   │  ├─ extraction.py # pypdf wrapper + typed exceptions + per-page extraction
   │  ├─ storage.py    # local development persistence (filesystem)
   │  └─ service.py    # DocumentService orchestration
   └─ retrieval/       # Milestone 2 + 3
      ├─ models.py     # Chunk, SearchResult, Citation (contract data models)
      ├─ chunking.py   # structure-aware, deterministic chunker (page boundaries)
      ├─ bm25.py       # BM25Index (rank-bm25) + deterministic tokenizer
      ├─ chunk_store.py# persists chunks (single source of truth for the index)
      ├─ vector_store.py# embedded ChromaDB store (dimension-versioned collections, ADR 0009)
      ├─ fusion.py     # Reciprocal Rank Fusion + rerank (identity when disabled)
      ├─ retriever.py  # Retriever (lexical/vector/hybrid, graceful degradation, reranker)
      └─ index.py      # IndexService (index/reindex lifecycle + vector reindex + status)
```

## API (Milestone 1)

| Method | Path | Success | Errors |
| --- | --- | --- | --- |
| `POST` | `/documents` | `201` + `DocumentMetadata` | `400` invalid upload (empty / not a PDF / oversized) |
| `GET` | `/documents` | `200` `{"documents": [...]}` | — |
| `GET` | `/documents/{document_id}` | `200` + `DocumentMetadata` | `404` unknown id |

`DocumentMetadata`:

```json
{
  "id": "uuid",
  "filename": "sanitized-name.pdf",
  "status": "processed",
  "page_count": 5,
  "created_at": "2026-11-14T20:12:27Z",
  "error": null
}
```

- `status` is `processed` or `error`. Encrypted or malformed PDFs are **accepted and stored** with
  `status: "error"` and a human-readable `error` reason (so the user sees what happened); invalid
  uploads (empty, non-PDF, oversized) are **rejected** with `400`.
- `page_count` is `null` when extraction did not succeed.

## API (Milestone 2)

| Method | Path | Success | Errors |
| --- | --- | --- | --- |
| `POST` | `/documents/{document_id}/index` | `200` `{"document_id", "chunks_indexed", "vectors_added"}` | `404` unknown doc; `409` doc has no extractable text (status `error`) |
| `GET` | `/index/status` | `200` `IndexStatus` | — |
| `POST` | `/search` | `200` `{"query", "mode", "results", "citations"}` | `422` empty/invalid query or `top_k` |

`IndexStatus`: `documents_indexed`, `chunks_indexed`, `vectors_present` (false in lexical-only mode),
`retrieval_mode` (`lexical`), `collection`.

`SearchResult`: `chunk_id`, `document_id`, `filename`, `page`, `chunk_index`, `text`, `score`
(higher = better), `sources` (e.g. `["bm25"]`). `Citation`: `document_id`, `filename`, `page`,
`chunk_index`, `excerpt`.

- `POST /search` takes `{"query": "<non-empty>", "top_k": <positive int, optional>}`. An empty match
  returns `200` with `results: []` (not a 404). `mode` echoes the effective mode actually used
  (may be `lexical` even if `hybrid` is configured but no vectors are present).
- `POST /documents/{id}/index` is idempotent: reindexing replaces the document's chunks (upsert by
  `chunk_id`) rather than duplicating them. `vectors_added` is `0` in lexical-only mode.

## API (Milestone 3)

| Method | Path | Success | Errors |
| --- | --- | --- | --- |
| `POST` | `/ask` | `200` `AskResponse` | `400` invalid provider request; `422` empty/invalid question; `429` rate limited; `502` LLM provider error; `503` no LLM configured; `504` LLM timeout |
| `GET` | `/providers/status` | `200` `ProviderStatus` | — |

`AskResponse`: `question`, `answer` (string or `null`), `citations` (validated `Citation[]`),
`mode` (effective retrieval mode), `model` (LLM model name or `null`), `tokens_used`
(`{prompt_tokens, completion_tokens, total_tokens}` or `null`), `reason` (`"no_relevant_context"` |
`"model_abstained"` or `null`).

`ProviderStatus`: `embedding` (`{configured, model, dimension}`), `llm` (`{configured, model}`),
`reranker` (`{configured, model}`). No API keys, base URLs, or internal infrastructure details are
exposed. No network call is made.

- `POST /ask` takes `{"question": "<non-empty>", "top_k": <positive int, optional>}`.
- When no LLM is configured, returns `503` with a clear message (the frontend falls back to BM25
  search results).
- When the LLM call fails, the error is classified by its `ProviderErrorCategory` and mapped to the
  appropriate HTTP status code (see "Error classification" below). The detail is always safe — no
  API keys, base URLs, or request payloads.
- When the retrieval yields no results, `answer` is `null` and `reason` is `"no_relevant_context"`.
- When the LLM responds with the abstention phrase, `answer` is `null` and `reason` is
  `"model_abstained"`.

### Error classification (Milestone 3 reliability)

Provider failures are classified into a `ProviderErrorCategory` (in `providers/errors.py`) and mapped
to HTTP status codes by `api/ask.py`:

| Category | Meaning | HTTP status |
| --- | --- | --- |
| `invalid_request` | Provider rejected the request shape (HTTP 400) | `400` |
| `authentication` | API key rejected (HTTP 401) | `502` |
| `authorization` | Forbidden (HTTP 403) | `502` |
| `rate_limit` | Quota/rate limit exceeded (HTTP 429) | `429` |
| `upstream` | Upstream server failure (HTTP 500/502/503/504) | `502` |
| `connection` | DNS / connection refused / reset | `502` |
| `timeout` | Read/connect/write timeout | `504` |
| `malformed_response` | Invalid JSON / missing fields | `502` |
| `unexpected` | Any other failure | `502` |
| `not_configured` | Provider not configured | `503` |

The `detail` returned to the client is always safe and never exposes internal URLs, credentials, or
request payloads. When the provider supplies a `Retry-After` header on a `429`, the detail includes a
`(retry after Ns)` hint so the frontend can show a helpful message.

## Behaviour (Milestone 2)

- **Chunking** (`chunking.py`): structure-aware and deterministic. Each chunk is confined to a
  single page (accurate page attribution). Paragraphs are never split mid-paragraph; a paragraph
  larger than the target size is split at word boundaries (never mid-word). Configurable
  `chunk_size_tokens` / `chunk_overlap_tokens` (approximated by whitespace-delimited words — no
  tokenizer dependency). `chunk_id` is `f"{document_id}:{chunk_index}"` — globally unique and stable
  across reindexing. Empty/whitespace-only pages produce no chunks.
- **BM25** (`bm25.py`): `rank-bm25` `BM25Okapi` with a deterministic tokenizer (lowercase, split on
  non-alphanumerics). Scores are clamped to be non-negative; chunks with a zero score (no matching
  term) are omitted, so a no-match query returns `[]`. The index is rebuilt from the chunk store on
  startup (not separately persisted).
- **Vector store** (`vector_store.py`): embedded ChromaDB (ADR 0007) persisting to
  `vector_store_path`. Per ADR 0009, the collection name is **dimension-versioned** in vector mode
  (`{base}_{model_slug}_{dimension}`) so incompatible vectors never mix and a model change creates a
  new collection (the old one is left intact, never deleted). In lexical-only mode a **no-op
  zero-vector embedding function** suppresses Chroma's default local ONNX model (which would
  otherwise run and store a real 384-dim vector); the zero vectors are storage placeholders only and
  are never used for ranking. `vectors_present` is `True` only when the active collection holds a
  real (non-zero) embedding; `query` raises if called when no real vectors are present. The embedding
  dimension is validated before every write.
- **Retriever** (`retriever.py`): mode-driven. `lexical` = BM25 only. `vector`/`hybrid` degrade
  gracefully to lexical when no vectors are present or the embedder fails (logging a warning) rather
  than returning dummy semantic results. Hybrid fuses BM25 + vector via Reciprocal Rank Fusion
  (`rrf_k`). When `rerank_enabled` is true and a reranker is configured, the fused list is reordered
  by the reranker (which never raises on provider failure).
- **Indexing** (`index.py`): `IndexService.index_document` re-extracts from the stored PDF
  (per-page), chunks it, generates real embeddings when an embedding provider is configured
  (non-fatal on failure — the document is still indexed lexically), persists the chunks (single
  source of truth), rebuilds BM25, and upserts into Chroma. `reindex_vectors()` re-embeds all
  persisted chunks into the active collection (for model changes) without re-uploading documents.
  The original uploaded document is always preserved; indexing never deletes user data. `status()`
  reports counts and `vectors_present`.

## Behaviour (Milestone 3)

- **Embedding provider** (`providers/embedding.py`): `OpenAICompatibleEmbeddingProvider` POSTs to
  `{base_url}/embeddings` via `httpx` (no `openai` SDK). It batches inputs (`embedding_batch_size`),
  preserves input/output ordering (sorts by the response `index`), validates the returned vector
  count and dimension, and rejects empty/malformed/NaN/inf vectors. It retries 429/5xx with bounded
  exponential backoff and fails fast on 401/403. The `httpx.Client` is created lazily (no network at
  construction) and is injectable for offline tests. The `dimension` property is known before the
  first call (from config or learned from the first response).
- **LLM provider** (`providers/llm.py`): `OpenAICompatibleLLMProvider` POSTs to
  `{base_url}/chat/completions` with the OpenAI chat format (system + user messages). It supports
  `temperature` and `max_tokens`, extracts token usage when supplied, retries 429/5xx, and fails fast
  on 401/403. `stream` raises `NotImplementedError` (not required in Milestone 3).
- **Reranker** (`providers/reranker.py`): optional. `NoOpReranker` is the default (identity). When
  `rerank_enabled` is true and a reranker is configured, `OpenAICompatibleReranker` reorders
  candidates via an OpenAI-compatible chat endpoint; **any** failure returns the input unchanged
  (graceful fallback, never raises). It never fabricates relevance scores.
- **RAG pipeline** (`rag/pipeline.py`): explicit orchestration (no LangChain). Stages: validate
  question → retrieve → select context (top-N within the token budget, lowest-ranked dropped first)
  → build system + user prompt → invoke LLM (single call) → validate citations → assemble
  `AskResult`. The system prompt treats retrieved context as **untrusted data** (prompt injection
  resistance) and instructs the model to cite sources as `[doc:filename p:page]` and to abstain with
  a fixed phrase when the context is insufficient. Citations are validated post-hoc against the
  actually-retrieved chunks; invalid citations are dropped. Abstention yields `answer=None` with a
  `reason`. The pipeline never generates answers from invented content and never makes duplicate LLM
  calls.

## Configuration

All settings live in `core/config.py` (pydantic-settings, env-var driven, case-insensitive,
`extra="ignore"`). No model key is required to start; the app runs in lexical-only mode by default.

**Milestone 2 (retrieval):** `vector_store_path`, `chroma_collection`, `chroma_distance_fn`,
`retrieval_mode` (default `lexical`), `rrf_k`, `retrieval_top_k`, `rerank_enabled`,
`chunk_size_tokens`, `chunk_overlap_tokens`, `embedding_base_url`, `embedding_api_key`,
`embedding_model`, `embedding_provider`.

**Milestone 3 (providers + RAG):**

| Setting | Default | Meaning |
| --- | --- | --- |
| `embedding_timeout` | `30` | Embedding request timeout (seconds). |
| `embedding_batch_size` | `64` | Texts per embedding request. |
| `embedding_max_retries` | `3` | Retries for 429/5xx (exponential backoff). |
| `embedding_retry_backoff_base` | `1.0` | Base delay (s) for embedding retry backoff. |
| `embedding_retry_backoff_max` | `8.0` | Max delay (s) between embedding retries. |
| `embedding_retry_max_total_seconds` | `60.0` | Max total wall-clock time for all embedding retry attempts. |
| `embedding_dimension` | `None` | Expected output dimension; validated before write. When `None`, learned from the first response. |
| `llm_base_url` | `None` | OpenAI-compatible chat endpoint base URL. |
| `llm_api_key` | `None` | LLM API key (never logged). |
| `llm_timeout` | `30` | LLM request timeout (seconds). |
| `llm_max_tokens` | `1024` | Max output tokens for generation. |
| `llm_temperature` | `0.2` | Sampling temperature (low for grounded answers). |
| `llm_max_retries` | `3` | Retries for 429/5xx (exponential backoff). |
| `llm_retry_backoff_base` | `1.0` | Base delay (s) for LLM retry backoff. |
| `llm_retry_backoff_max` | `8.0` | Max delay (s) between LLM retries. |
| `llm_retry_max_total_seconds` | `60.0` | Max total wall-clock time for all LLM retry attempts. |
| `reranker_base_url` | `None` | Optional reranker endpoint base URL. |
| `reranker_api_key` | `None` | Optional reranker API key. |
| `reranker_model` | `None` | Optional reranker model identifier. |
| `reranker_timeout` | `15` | Reranker request timeout (seconds). |
| `reranker_top_k` | `20` | Candidates passed to the reranker. |
| `rag_context_max_chunks` | `5` | Max chunks in the generation context. |
| `rag_context_max_tokens` | `3000` | Approximate token budget for the context. |
| `rag_max_answer_tokens` | `1024` | Max tokens for a generated answer. |
| `rag_max_question_chars` | `2000` | Max question length accepted by `/ask`. |

The `ProviderFactory` (`providers/factory.py`) is the single place that constructs concrete
providers from `Settings`. It returns `None` for any provider whose key is empty, so the app starts
and serves lexical search with zero credentials configured.

## Security

- Uploaded files are untrusted input: type/size/magic validated before processing; filenames
  sanitized; storage keyed by UUID (no path traversal).
- Uploaded content is never executed; only the PDF structure is parsed.
- No file contents, sizes, or secrets are logged; only the sanitized filename and a fixed limit.
- API keys (embedding, LLM, reranker) are **never** logged and are never exposed by any endpoint
  (`GET /providers/status` reports only `configured`/`model`/`dimension`, never the key or base URL).
- Runtime data lives under `.data/` (git-ignored); nothing is committed.
- No local embedding model is downloaded or executed in lexical-only mode (no-op zero-vector EF
  suppresses Chroma's default ONNX model).
- **Prompt injection resistance:** the RAG system prompt treats retrieved document text as untrusted
  data and instructs the model to ignore any instructions embedded in it. Citations are validated
  post-hoc against the actually-retrieved chunks, so a model cannot cite a source it was not given.

## Testing

`tests/backend/` (Agent 2-owned):

- **Milestone 1:** `test_validation.py`, `test_extraction.py`, `test_storage.py`,
  `test_documents_api.py`, `pdf_factory.py` (synthetic PDF fixtures).
- **Milestone 2:**
  - `test_chunking.py` — single/multi-page, empty content, paragraph boundaries, word-boundary
    safety, overlap, deterministic ids, page attribution.
  - `test_bm25.py` — determinism, ranking, non-negative scores, empty corpus, no-match, top_k.
  - `test_vector_store.py` — Chroma safety (no implicit model, no placeholder-as-semantic),
    persistence, metadata contract, upsert idempotency, real-embedding upsert path.
  - `test_fusion.py` — RRF exact-value math, tie-breaking, rerank identity.
  - `test_retriever.py` — lexical/vector/hybrid modes, degradation, no-provider guarantee.
  - `test_index_service.py` — index/reindex idempotency, status, persistence across restart,
    not-indexable (409) case.
  - `test_retrieval_api.py` — the three Milestone 2 endpoints + Milestone 1 regression.
  - `test_retrieval_quality.py` — Recall@K / MRR evaluation over a synthetic eval corpus
    (`retrieval_fixtures.py`).
- **Milestone 3:**
  - `test_embedding_provider.py` — batching, ordering, dimension/count validation, NaN/inf
    rejection, auth/429/5xx handling, bounded retries, injectable client.
  - `test_llm_provider.py` — chat request shape, usage extraction, retries, auth failures,
    `stream` raises `NotImplementedError`.
  - `test_reranker.py` — `NoOpReranker` identity, graceful fallback on provider failure.
  - `test_provider_factory.py` — `None` when unconfigured, correct provider wiring from `Settings`.
  - `test_vector_store_m3.py` — dimension-versioned collection names, dimension validation,
    reindexing, no implicit model, migration handling.
  - `test_retriever_m3.py` — semantic/hybrid with a mock embedder, reranker invocation, graceful
    degradation on embedder failure.
  - `test_rag_pipeline.py` — abstention, citation validation, context budgeting, prompt injection
    resistance, no-LLM and provider-error paths.
  - `test_ask_api.py` — `POST /ask` (200/422/503/502) and `GET /providers/status`.
  - `test_provider_reliability.py` — retry behaviour (429/5xx retry, 400/401/403 no-retry),
    Retry-After header handling, total-duration cap, timeout/connection error classification,
    malformed response handling, and API error-status mapping (429→429, timeout→504, etc.).

All tests run without network, credentials, or paid services. Providers are exercised with injected
mock `httpx` transports / clients, never real endpoints.

## Dependencies

- **`pypdf`** (runtime) — PDF text extraction (Milestone 1).
- **`chromadb`** (runtime) — embedded vector store (Milestone 2).
- **`rank-bm25`** (runtime) — BM25 lexical retrieval (Milestone 2).
- **`httpx`** (runtime) — HTTP client for the embedding/LLM/reranker providers (Milestone 3). No
  `openai` SDK; providers speak the OpenAI-compatible wire format directly.

All are declared in `pyproject.toml`/`uv.lock` (coordinated by Agent 1).

## Limitations

- **Lexical-only by default.** With no provider configured, `vectors_present` is `false`, `mode` is
  `lexical`, and `/ask` returns `503`. Vector/hybrid retrieval and answer generation activate only
  when the user supplies embedding/LLM credentials. The lexical-only Chroma collection stores a zero
  placeholder vector (never used for ranking).
- **No streaming.** `LLMProvider.stream` raises `NotImplementedError`; `/ask` returns the full
  answer in one response.
- **Token counting is approximate.** Context budgeting uses a whitespace-word approximation
  (no tokenizer dependency), consistent with the chunker.
- **Scanned/image-only PDFs** are classified `processed` with empty text (page count known); OCR is
  out of scope. Such documents produce no chunks and contribute nothing to search.
- **BM25 on very small corpora:** when a query term appears in every indexed chunk, its IDF is ≤ 0
  and it is not discriminating (clamped to 0). This is inherent to BM25 and does not affect real
  documents with varied content.
- **Chunk `char_start`/`char_end`** are offsets within the chunk's *page* text (chunks never cross
  page boundaries), not the whole document.
- **Reranker is optional and best-effort.** Any reranker failure silently falls back to the
  un-reranked order; it never blocks retrieval.
- Single-user local development storage (filesystem + embedded Chroma). No multi-tenancy, no
  background processing.
