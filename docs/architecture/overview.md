# Aurora architecture

Aurora is a modular monolith with a primary React workspace and a FastAPI backend. Streamlit
is a legacy compatibility interface that calls the same API. Both clients communicate over HTTP.
The backend owns processing, storage and all provider credentials.

```mermaid
flowchart LR
    React["Aurora React"] -->|HTTP| API["FastAPI"]
    Streamlit["Legacy Streamlit"] -->|HTTP| API
    API --> Ingest["PDF ingestion"]
    API --> Retrieval["Indexing and retrieval"]
    API --> RAG["Grounded answers"]
    Ingest --> Files["PDFs and metadata"]
    Retrieval --> Files
    Retrieval --> Chunks["Local chunk store and BM25"]
    Retrieval --> Chroma["Embedded ChromaDB"]
    Retrieval -->|Optional| Embed["Embedding endpoint"]
    RAG --> Retrieval
    RAG -->|When configured| LLM["Chat completions endpoint"]
```

## Document and answer flow

1. **Upload.** `POST /documents` accepts a multipart PDF. Ingestion validates the upload,
   extracts selectable text with pypdf and records processing metadata. The document list
   and metadata are available through `GET /documents` and `GET /documents/{document_id}`.
2. **Index.** `POST /documents/{document_id}/index` creates text chunks with stable document
   and page metadata. Chunk records are persisted locally. BM25 is rebuilt from the stored
   chunks. With a configured embedding provider, indexing can also store embeddings in ChromaDB.
3. **Retrieve.** `POST /search` returns relevant passages. The default is BM25. Vector mode uses
   embeddings, and hybrid mode combines BM25 and vector ranks using Reciprocal Rank Fusion.
   Retrieval can fall back to lexical search when embeddings are unavailable. An optional
   configured reranker can reorder candidates.
4. **Answer.** `POST /ask` assembles relevant context and calls the configured chat endpoint.
   The backend checks that returned citations refer to the supplied passages and can abstain
   when support is insufficient. Responses include source metadata and excerpts. Without
   an LLM configured, `/ask` returns HTTP `503`. Document operations and search stay available.
5. **Status.** `GET /health` checks liveness. `GET /index/status` summarizes the index.
   `GET /providers/status` reports configuration readiness without probing remote services.

See the [API contract](../contracts/api.md) for request and response shapes and the
[retrieval contract](../contracts/retrieval.md) for retrieval and data interfaces.

## Runtime boundaries

- **React.** The Vite development proxy strips `/api` and forwards to FastAPI. Production React
  expects equivalent routing from the host or a public API base URL. Conversation history and
  drafts live in the current tab. The theme preference is stored in browser local storage.
- **FastAPI.** Native startup uses port `8000` by default. The API reads settings and
  provider keys from its environment or the root `.env`.
- **Persistence.** The defaults are `.data/documents` for uploads and metadata,
  `.data/chunks` for indexed passage records and `.data/vector-store` for ChromaDB.
  Compose mounts the `vector-data` volume at `/app/.data`. Use authorized test inputs and
  keep the runtime data outside source control and build contexts.
- **Providers.** Chat and embeddings use separate compatible HTTP endpoints and model
  identifiers. Reranking is optional. Configured providers can receive input text. Pick
  endpoints authorized for that content. See [model setup](../development.md#model-providers).
- **Legacy Streamlit.** The Python UI in `frontend/` remains available through the
  current Compose setup and the documented native command. React is the primary workspace.

## Planned work

Dify-based agents, streamed answers, durable conversations, conversational memory,
expanded document workflows, advanced citations and knowledge visualization are planned.
The Agents screen is a placeholder. See the [project roadmap](../roadmap.md) and
[Aurora React roadmap](../../aurora-react/docs/frontend-roadmap.md).

Historical design rationale is recorded in the [architecture decision records](../decisions/).
