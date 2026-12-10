# Aurora Document AI

Aurora Living Intelligence V3 is the primary workspace for the Aurora AI Platform. AI Chat asks FastAPI for grounded answers, and Documents manages the indexed PDF library.

## Run locally

From this directory with Node.js 24 on your PATH:

```powershell
npm.cmd ci
npm.cmd run dev
```

Start FastAPI from the repository root with `uv run python -m enterprise_ai_document_assistant.api.main`. Open [Aurora on port 5173](http://127.0.0.1:5173). Vite proxies `/api/*` to `http://127.0.0.1:8000` and strips the prefix. For a different backend port, set `VITE_API_BASE_URL` in `aurora-react/.env.local` and restart Vite. On POSIX, use `npm` for the commands in this guide.

For a production build, run `npm.cmd run build`. Serve `dist/` with history fallback for client routes. Route `/api/*` through a same-origin reverse proxy that strips the `/api` prefix, or set `VITE_API_BASE_URL` at build time to a public API gateway that permits the frontend’s origin through CORS. The bundled browser configuration is public. Keep all provider credentials in the backend environment.

## Frontend architecture

- `src/components/layout/` provides the workspace shell, responsive navigation, and conversation tools. Shared shadcn-style components wrap Radix primitives.
- `src/features/chat/` owns the session store, composer, message rendering, Markdown, and structured citations.
- `src/features/documents/` owns the library, upload, indexing, and passage search. TanStack Query caches document data and refreshes status after indexing.
- `src/lib/api.ts` maps the HTTP contract to validated TypeScript responses. The chat timeout is 180 seconds. Document and index requests use a 30-second timeout.
- `src/features/settings/` manages theme and session history. AI Agents is a placeholder.

Aurora calls `POST /ask`, `GET /documents`, `POST /documents`, `POST /documents/{id}/index`, `GET /index/status`, and `POST /search`. Upload accepts PDF files. The library displays extraction status and shows the latest indexing result observed in the current session query cache. FastAPI supplies an aggregate index status.

Chat history and drafts stay in this tab’s memory across route changes. Reloading or closing the tab clears them. Only the theme preference is stored in browser local storage. Each question is sent independently. FastAPI provides complete responses, so chat shows a waiting state until the response arrives. Aurora validates the payload and links unambiguous inline citations to the supplied excerpts. Sources expose document metadata and excerpts. Markdown supports fenced code with language labels and copy controls. Deleting a pending conversation aborts the browser’s wait.

## Checks

```powershell
npm.cmd run lint
npm.cmd run build
npm.cmd run test
```

Vitest and React Testing Library mock every backend request. They exercise chat request lifecycles, composer behavior, navigation, source rendering, provider errors, and document flows without external inference.
