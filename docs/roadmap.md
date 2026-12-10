# Roadmap

## Current and planned work

Aurora Living Intelligence V3 is available in React. The FastAPI backend supports PDF ingestion,
BM25 retrieval, optional vector and hybrid search, and grounded answers with a configured LLM.
Streamlit remains available as a legacy compatibility interface.

Planned work includes Dify-based agent integration, streamed answers, durable conversations,
conversational memory, improved document intelligence, advanced citations and knowledge
visualization. See the [React roadmap](../aurora-react/docs/frontend-roadmap.md) for UI milestones.

The phases below record the project's development history.

The project is delivered in phases. Each phase builds on the previous one. Phase 0 establishes the
engineering foundation; later phases add functionality.

## Phase 0 — Repository foundation *(complete)*
- Project structure (src layout), dependency management (uv + lockfile).
- Configuration and security (`.env.example`, `.gitignore`, `.dockerignore`, `.editorconfig`).
- Agent instructions (`AGENTS.md`), Kilo rules and skills, integration contracts.
- Docker Compose infrastructure, CI workflow.
- Documentation (architecture, development, decisions, handoffs).
- Minimal startup stubs (backend `/health`, frontend placeholder) for infrastructure validation.

**Exit criteria:** reproducible `uv sync --locked`; lint/format/tests pass; Docker Compose valid;
agents can begin work without restructuring the repository.

## Phase 1 / Milestone 1 — PDF upload and text extraction *(complete)*
- Backend `POST /documents` accepts PDF uploads; validates type/size/magic/filename/path-traversal.
- PDF text extraction + page count via `pypdf`; encrypted/malformed PDFs stored as `error`.
- Local persistence under `.data/documents` (`<id>.pdf` + `<id>.json`, git-ignored).
- `GET /documents` (list) and `GET /documents/{id}` (metadata/status).
- Frontend document-management UI: upload, collection table with status badges, and
  loading/empty/success/error states.
- *(Agent 2: backend; Agent 3: frontend; Agent 1: dependencies, contract, integration.)*

**Exit criteria:** upload/processing/listing/inspection operational end-to-end (native + Docker);
contract matches implementation; automated checks pass; runtime documents stay out of version control.

## Phase 2 / Milestone 2 — Advanced RAG infrastructure *(complete)*

**Platform & contracts (Agent 1, complete):**
- Dependencies: `chromadb` (embedded) + `rank-bm25`; `huggingface-hub<1` constraint to keep Starlette
  TestClient working (no `httpx2`). See ADR 0007.
- `core/config.py`: Chroma + retrieval settings (`vector_store_path`, `chroma_collection`,
  `retrieval_mode`, `rrf_k`, `retrieval_top_k`, `rerank_enabled`, chunk sizing, embedding endpoint/key).
- Contracts: `docs/contracts/retrieval.md` (chunk/metadata/index/BM25/vector/hybrid-RRF/rerank/
  citation/lifecycle) and Milestone 2 endpoints in `docs/contracts/api.md`.
- ADRs 0007 (embedded ChromaDB) and 0008 (hybrid retrieval / RRF / provider abstraction).
- Deterministic integration tests for Chroma init/persistence/collection lifecycle, metadata
  contract, RRF math, BM25 determinism, and the no-provider lexical-only guarantee.
- **No real model endpoints or API keys.** The system runs in lexical-only mode by default.

**Backend implementation (Agent 2, complete):** structure-aware chunking, BM25 index, embedded-Chroma
vector store (zero-vector placeholder; prepared for real embeddings), chunk persistence, hybrid
retriever with graceful degradation, and the `/documents/{id}/index`, `/index/status`, `/search`
endpoints — all functional and tested. Embeddings are interface-only here; a concrete provider is
added in Milestone 3. See `docs/backend.md`.

**Frontend implementation (Agent 3, complete):** index/status panel on the Documents page and a
functional BM25 search workspace on the Ask page, consuming `POST /search`, `POST
/documents/{id}/index`, and `GET /index/status`, rendering ranked results with filename/page/score
and metadata-derived citations. See `docs/frontend.md`.

**Exit criteria:** lexical-only search works end-to-end (native + Docker) with no credentials;
contract matches implementation; automated checks pass; no vector data committed. All exit criteria
met.

## Phase 3 / Milestone 3 — Advanced RAG architecture & model integration *(complete)*

**Platform & contracts (Agent 1, complete):**
- ADR 0009: ChromaDB dimension strategy — eliminate zero-vector placeholders; dimension-versioned
  collections; lexical-only mode stores text + metadata without vectors.
- ADR 0010: Provider abstraction — `EmbeddingProvider`, `LLMProvider`, `Reranker` Protocols;
  `ProviderFactory`; error model; offline testability.
- ADR 0011: RAG pipeline — query validation → retrieval → context selection → prompt construction →
  LLM invocation → citation validation → response assembly; abstention; prompt injection resistance.
- Contracts: `docs/contracts/retrieval.md` extended with provider interfaces, RAG pipeline contract,
  and Milestone 3 testing requirements. `docs/contracts/api.md` extended with `POST /ask` and
  `GET /providers/status`.
- Configuration: `core/config.py` extended with LLM, embedding, reranker, and RAG pipeline settings
  (all optional; no API key required to start). `.env.example` updated with safe placeholders.
- Integration test scaffolding: deterministic mock provider tests, RAG pipeline offline tests,
  evaluation harness with a synthetic Q&A dataset.
- **No real model endpoints or API keys.** The system runs in lexical-only mode by default.

**Backend implementation (Agent 2, complete):**
- Concrete `OpenAICompatibleEmbeddingProvider` and `OpenAICompatibleLLMProvider` (using `httpx`,
  no `openai` SDK).
- `VectorStore` dimension handling: dimension-versioned collections (ADR 0009). Lexical-only mode
  uses a zero-vector `_NoOpEmbeddingFunction` to suppress Chroma's implicit ONNX model — a
  documented deviation from ADR 0009's "no vectors at all" ideal.
- `ProviderFactory` and provider wiring in the API dependency layer.
- `RAGPipeline` in `rag/` (pipeline, prompts, citations).
- `POST /ask` and `GET /providers/status` endpoints.
- Backend tests for providers, RAG pipeline, and new endpoints (offline, deterministic mocks).

**Frontend implementation (Agent 3, complete):**
- Ask page upgrade: display generated answers alongside retrieved passages; citation interface;
  provider status indicators; `503`/`502` error handling.
- Frontend tests for the new Ask page states.

**Integration & validation (Agent 1, complete):**
- E2E integration tests (`tests/integration/test_milestone3_e2e.py`): offline Flow A (no credentials:
  BM25 works, `/ask` 503, no provider calls), Flow B (mocked RAG: real-valued embeddings, hybrid
  retrieval, `/ask` with citations, abstention), Flow C (failure/recovery: embedding failure
  degrades to lexical, LLM failure returns 502, previously indexed docs still searchable).
- Docker end-to-end validation: build, start, health, `/providers/status`, BM25 search, offline
  `/ask` 503, persistence across container recreation.
- Security review: no secrets in tracked files, no machine-specific paths, `.env` git-ignored,
  provider errors do not leak credentials.

**Exit criteria:** grounded answers work end-to-end (native + Docker) with a configured provider;
lexical-only mode still works with no credentials; contract matches implementation; automated checks
pass; no vector data or credentials committed; offline tests pass without any network access.
All exit criteria met.

## Phase 4 / Milestone 4 — Citations and frontend improvements
- Source citations attached to generated answers (derived from chunk metadata, validated
  post-hoc).
- Polished professional UI/UX.
- *(Agent 2: citations; Agent 3: UI.)*

## Phase 5 — Evaluation, testing, security hardening, portfolio release
- Evaluation harness for answer quality (retrieval recall@k, MRR; generation faithfulness,
  citation accuracy, abstention behaviour).
- Comprehensive test coverage across backend and frontend.
- Security hardening (input validation, rate limiting, secret handling review).
- Portfolio release packaging and final documentation.
- *(All agents; Agent 1 leads integration and final validation.)*
