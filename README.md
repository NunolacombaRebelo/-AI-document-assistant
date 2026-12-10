# Aurora AI Platform

Aurora is a local workspace for asking questions about PDFs and tracing answers to the passages
that support them. **Aurora Living Intelligence V3** is the primary interface, built in React and
TypeScript. FastAPI handles ingestion, retrieval and answer generation.

## What you can do

- Upload PDFs with selectable text, inspect extraction status and index documents.
- Search passages locally with BM25. Configure an embedding provider to use ChromaDB vector
  retrieval or hybrid retrieval with Reciprocal Rank Fusion.
- Ask grounded questions with a compatible LLM. Read the Markdown response and open citations
  to inspect source filenames, pages and excerpts.
- Manage chats and drafts within the current browser tab. Use the light, dark or system theme.

The API returns complete responses. Each question is independent, and React keeps conversations
and drafts in tab memory. Scanned PDFs without selectable text require OCR before ingestion.

## Architecture

| Layer | Technology |
| --- | --- |
| Primary workspace | React, TypeScript, Vite and Tailwind CSS |
| Backend | Python 3.12 and FastAPI |
| Ingestion and retrieval | pypdf, BM25, embedded ChromaDB and local storage |
| Model providers | Configurable OpenAI-compatible chat and embedding endpoints via HTTP |

React sends requests to FastAPI. The backend extracts and indexes text, retrieves passages and,
when configured, sends selected context to an LLM. The backend validates citations against the
retrieved context. See the [architecture overview](docs/architecture/overview.md) and
[API contract](docs/contracts/api.md).

## Quickstart

Install [uv](https://docs.astral.sh/uv/) and Node.js 24. Run from the repository root:

```bash
uv sync --locked
uv run python -m enterprise_ai_document_assistant.api.main
```

Open another terminal at the repository root:

| Linux / macOS | Windows PowerShell |
| --- | --- |
| `cd aurora-react` | `cd aurora-react` |
| `npm ci` | `npm.cmd ci` |
| `npm run dev` | `npm.cmd run dev` |

Open <http://127.0.0.1:5173>. Upload a synthetic PDF, index it and search for a word in the
document. FastAPI serves its interactive API documentation at <http://127.0.0.1:8000/docs>.

**Streamlit is a legacy compatibility interface.** Compose runs FastAPI and Streamlit on
loopback. Start React separately when using Compose for the backend. See the
[development guide](docs/development.md#docker-workflow) for the Compose setup and port overrides.

## Environment and providers

Copy [`.env.example`](.env.example) to `.env` when you need overrides. Use
`cp .env.example .env` on Linux/macOS or `Copy-Item .env.example .env` in PowerShell.

| Mode | Configuration |
| --- | --- |
| Keyless lexical | Default. Upload, index and search PDFs with BM25. |
| Grounded answers | Set `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY` for a compatible chat endpoint. BM25 can supply the context. |
| Vector or hybrid | Set `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL` and `EMBEDDING_API_KEY`. Reindex documents with embeddings and choose `vector` or `hybrid` in `RETRIEVAL_MODE`. |

For production API routing, separate port overrides and native Streamlit instructions, use the
[development guide](docs/development.md). Provider credentials belong in the backend environment.
`VITE_API_BASE_URL` is browser-visible configuration.

## Testing

From the repository root:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

From `aurora-react/`, run `npm run lint`, `npm run build` and `npm run test`. Use `npm.cmd`
on PowerShell. Tests use synthetic documents and mocked providers.

## Roadmap

Planned work includes streaming, persistent conversations, conversational memory, improved
document intelligence, advanced citations, knowledge visualization and Dify agent integration.
The AI Agents page is currently a placeholder. See the [project roadmap](docs/roadmap.md) and
[Aurora React roadmap](aurora-react/docs/frontend-roadmap.md).

## Security and licensing

The default configuration is for local development. Uploaded PDFs, extracted text and indexes
are held under the local `.data/` directory or the Compose volume. Configured model providers
can receive document text, retrieved excerpts and questions. See the
[security policy](SECURITY.md) for safe data handling and reporting.

Aurora's original project code is provided under the [MIT License](LICENSE).
Third-party components retain their respective licenses.
