# Development Guide

This guide covers Windows, Linux and macOS. React is the primary workspace. The legacy
Streamlit interface uses the same FastAPI backend.

## Prerequisites

- **uv** — install from <https://docs.astral.sh/uv/>. (Python 3.12 is managed by uv; no separate
  Python install is needed.)
- **Git** — for version control.
- **Node.js 24** — for the React workspace.
- **Docker + Docker Compose 2.24.0 or later** — only for the containerized workflow.

## Windows setup (PowerShell)

```powershell
# 1. Get the repository (clone or extract a ZIP) and open it in VS Code.
cd enterprise-ai-document-assistant

# 2. Install locked dependencies into the project virtual environment.
uv sync --locked

# 3. (Optional) Create your local environment file from the template.
Copy-Item .env.example .env
#    Edit .env to change ports or configure model providers.
```

## Linux and macOS setup

```bash
cd enterprise-ai-document-assistant
uv sync --locked
cp .env.example .env   # optional; keyless lexical mode is the default
```

## uv dependency management

- `pyproject.toml` declares runtime and dev dependencies.
- `uv.lock` is the generated, reproducible lockfile — **never hand-edit it**.
- `uv sync --locked` installs exactly the locked versions into `.venv/`.
- If a dependency change is intentional, update the corresponding lockfile with its package
  manager and verify the resulting install and tests.

## Local development (native, no Docker)

Start FastAPI from the repository root. This entry point reads `API_HOST` and `API_PORT`
from the environment or root `.env`. The native default is `127.0.0.1:8000`.

```bash
uv run python -m enterprise_ai_document_assistant.api.main
```

With Node.js 24 available, start React from the frontend directory in another terminal:

```bash
cd aurora-react
npm ci
npm run dev
```

On Windows PowerShell use `npm.cmd ci` and `npm.cmd run dev`. Open
<http://127.0.0.1:5173>. Vite sends `/api/*` to FastAPI on port `8000` and strips the
`/api` prefix. The FastAPI health endpoint is `http://127.0.0.1:8000/health`.

If port 8000 is occupied, set `API_PORT=18000` in the root `.env` and restart FastAPI.
Set `VITE_API_BASE_URL=http://127.0.0.1:18000` in `aurora-react/.env.local` and restart
Vite. If port 5173 is occupied, launch Vite with `npm run dev -- --port 5174` (use
`npm.cmd` on PowerShell). When launching `uvicorn` directly for auto-reload, pass the
same port explicitly:

```bash
uv run uvicorn enterprise_ai_document_assistant.api.main:app --reload --host 127.0.0.1 --port 8000
```

For production React, run `npm run build` and serve `aurora-react/dist/` with SPA history
fallback. Route `/api/*` through a same-origin reverse proxy that strips the `/api` prefix
before forwarding to FastAPI. If you set a different `VITE_API_BASE_URL` at build time,
that URL is public and the API gateway must permit the frontend origin if cross-origin.

To run the legacy Streamlit frontend natively, start FastAPI first. Run from the repository
root with `PYTHONPATH` set. Set `API_BASE_URL` in the Streamlit process if the backend port
differs from 8000.

```bash
PYTHONPATH="$(pwd)" uv run streamlit run frontend/app.py --server.address 127.0.0.1
```

```powershell
$env:PYTHONPATH = (Get-Location).Path
uv run streamlit run frontend/app.py --server.address 127.0.0.1
```

## Model providers

The default configuration supports PDF upload, text extraction, indexing and BM25 passage search
without credentials. Generated answers require an LLM. Vector and hybrid retrieval require
embeddings and an index built with them.

| Capability | Server-side settings | Endpoint contract |
| --- | --- | --- |
| Grounded answers | `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | `POST /chat/completions` relative to the base URL |
| Vector or hybrid retrieval | `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL`, `EMBEDDING_API_KEY`, `RETRIEVAL_MODE` | `POST /embeddings` relative to the base URL |
| Optional reranking | `RERANK_ENABLED`, `RERANKER_BASE_URL`, `RERANKER_MODEL`, `RERANKER_API_KEY` | `POST /rerank` relative to the base URL |

Use each service's compatible base URL, including its API prefix if required, and a model it
supports. The example model names in the template can be replaced. The `openai` provider labels
describe the API protocol. Endpoint and key settings activate the current adapters. The legacy
`OPENAI_API_KEY` works as a fallback for `LLM_API_KEY` when `LLM_BASE_URL` is set. The embedding
adapter requires its own key. Reranking stays disabled until explicitly enabled and configured.

Use `RETRIEVAL_MODE=lexical` for keyless development. Reindex documents after configuring
embeddings, and use a separate vector-store directory or collection when changing to a model
with a different output dimension. A configured provider receives relevant request content.
Use endpoints approved to receive your documents or excerpts. Keep keys in the backend
environment or the ignored root `.env`. Browser-visible `VITE_` settings must contain public
values only.

## Docker workflow

This configuration runs FastAPI and the legacy Streamlit frontend. It requires Docker Compose
2.24.0 or later. Run these commands from the repository root:

```bash
docker compose up --build
```

Both published ports bind to loopback. Streamlit connects to FastAPI through the Compose
network at `http://api:8000`.

- Streamlit: <http://127.0.0.1:8501>
- FastAPI: <http://127.0.0.1:8000>, with health at `/health`

`API_PORT` and `FRONTEND_PORT` in the root `.env` or shell change the published host ports.
The internal ports stay at 8000 and 8501. For example, set `API_PORT=18000` and
`FRONTEND_PORT=18501` in the root `.env`, then use the corresponding loopback URLs.
If using React with the Compose backend, start React separately and point its dev proxy to the
published API port. The root `.env` is optional and is passed only to FastAPI. Compose passes
the Streamlit service its backend URL, app environment, log level and optional chat timeout
explicitly.

Use `docker compose config --quiet` to validate the configuration. Stop the services with
`docker compose down`. The named volume `vector-data` at `/app/.data` retains document and
index state across container restarts and `docker compose down`.

## Testing and linting

From the repository root:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

From `aurora-react/`, run `npm ci`, `npm run lint`, `npm run build` and `npm run test`.
Use `npm.cmd` on PowerShell. Tests use synthetic inputs and mocked providers.

To apply formatting (only when you own the files being formatted):

```bash
uv run ruff format .
```

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `uv: command not found` | uv not installed / not on PATH | Install uv and restart the terminal. |
| `Failed to build ... Readme file does not exist` | Building before `README.md` exists | Ensure `README.md` is present (it is tracked). |
| Port already in use | Another process on a default port | Set the port override for the affected service as described above. |
| Frontend can't reach backend | API target points to the wrong host or port | Check `VITE_API_BASE_URL` for React or `API_BASE_URL` for Streamlit. |
| `uv sync --locked` fails on lock mismatch | `pyproject.toml` changed without re-locking | Agent 1 runs `uv lock`; others do not edit deps. |
| `ModuleNotFoundError: No module named 'frontend'` (native) | Repo root not on `PYTHONPATH` when running `streamlit run frontend/app.py` | Set `PYTHONPATH` to the repo root before launching (see "Local development"). |
| `ModuleNotFoundError: No module named 'frontend'` (Docker) | Frontend image missing the launcher / `PYTHONPATH=/app` | Rebuild: `docker compose build frontend`. The image uses `docker/frontend-launch.sh` + `PYTHONPATH=/app`. |
| Starlette TestClient import error mentioning `httpx2` | `chromadb → huggingface-hub 2.x → httpx2` shadowing `httpx` | Resolved by the `[tool.uv] constraint-dependencies = ["huggingface-hub<1"]` in `pyproject.toml`. If it reappears, confirm the constraint is present and re-run `uv lock` + `uv sync --locked`. |
| Search returns lexical matches only | Lexical mode or no indexed embeddings | Configure embeddings, reindex the documents and choose `vector` or `hybrid` when needed. |

## Clean-machine restoration

To restore the project on a fresh machine:

1. Install **uv**, **Git** and **Node.js 24** (and Docker if using containers).
2. Obtain the repository (git clone or ZIP).
3. Run `uv sync --locked` — uv reads `.python-version` (3.12), installs that interpreter if needed,
   and creates `.venv/` with the exact locked dependencies.
4. Optionally copy `.env.example` to `.env` and set port or provider overrides.
5. Start FastAPI and React using the native commands above. Compose can run FastAPI with legacy Streamlit.
6. Run the Python and React checks above.

No global Python packages, no manual venv creation, and no machine-specific paths are required.

## Transfer checklist (moving the repository)

**Files to transfer:** the entire tracked repository (everything `git ls-files` lists), including
`pyproject.toml`, `uv.lock`, `.python-version`, `compose.yaml`, `docker/`, `src/`,
`aurora-react/`, `frontend/`,
`tests/`, `docs/`, `AGENTS.md`, `kilo.jsonc`, `.kilo/`, `.github/`, and the dotfiles
(`.env.example`, `.gitignore`, `.dockerignore`, `.editorconfig`).

**Files to exclude:** `.venv/`, `__pycache__/`, caches, `.env` (real credentials), `.data/`,
`uploads/`, vector-store files, editor/OS artifacts. These are git-ignored and must not be copied.

**Dependencies to reinstall:** run `uv sync --locked` on the destination machine. Do not copy
`.venv/` between machines (it is machine-specific).

**Environment variables to configure:** the application starts in keyless lexical mode. Copy
`.env.example` to `.env` for port overrides or optional [model providers](#model-providers).

**Docker rebuilding:** run `docker compose up --build` on the destination to rebuild images from the
Dockerfiles (do not copy built images or volumes).

**Local storage:** the default directories under `.data/` hold PDFs, document metadata,
extracted passages and ChromaDB state. Preserve authorized runtime data separately when moving a
local installation. Exclude it from public repository snapshots and release archives.
