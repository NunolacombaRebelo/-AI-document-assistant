# Aurora React — Frontend Roadmap

This document is the single source of truth for the **19 audit recommendations (R1–R19)** identified in
the Aurora React frontend audit, plus two engineering follow-ups (E1, E2). Every item retains its
original ID and is tracked until it is **implemented**, **explicitly superseded with justification**,
or **rejected by the project owner**.

Source of truth for each item's description, priority, and acceptance criteria: the frontend audit.
Status reflects the actual state of the codebase and is updated only with evidence (tests / build).

> **Phase 1 (this change)** implemented: R2, R3, R5, R9, R14, R17.
> All other items remain tracked. Nothing was silently dropped.

## Status legend
- **Done** — implemented and covered by a passing test/build.
- **Pending** — not started; retained on the roadmap.
- **Blocked** — waiting on a backend/contract change or an explicit owner decision.
- **Partial** — some work exists; the remainder is documented.

---

## Phase 1 — Implemented (evidence: `npm run test` green, 47 tests)

### R2 — Stop Generation — **Done (Phase 1)**
- **Description:** Provide a Stop control while a chat request is pending; use the existing
  AbortController infrastructure. Aborting the browser request does **not** guarantee server-side
  cancellation of inference.
- **Priority:** P1.
- **Status:** Done.
- **Dependencies:** none (frontend-only).
- **Implementation:** `chat-store.ts` adds `abort(id)` (drops ownership immediately so the in-flight
  result is discarded, marks the pending assistant message `stopped`) and the `AssistantMessage`
  `stopped` status; `retry()` now also covers `stopped` messages. `ChatComposer` swaps Send for a
  Stop button while busy; `ChatPage` wires `onStop`; `ChatMessage` renders a "Generation stopped."
  state with a Retry action.
- **Acceptance criteria (met):** Stop replaces Send while generating; clicking Stop aborts the
  browser request; the pending UI clears; a late response does not overwrite state; the original
  question stays visible; a new request can be submitted; retry re-issues; keyboard-accessible.
- **Evidence:** `chat.test.tsx` → "stops a pending request and discards a late response", "can submit
  a new request after stopping and can retry the stopped one".

### R3 — Neutral, high-contrast palette — **Done (Phase 1)**
- **Description:** Replace the warm, editorial palette with a neutral, high-contrast light/dark
  palette and a single restrained Aurora accent.
- **Priority:** P1.
- **Status:** Done.
- **Dependencies:** none.
- **Implementation:** `base.css` rewritten with neutral light (`#ffffff`/`#f6f7f9`/`#16181d`) and
  dark (`#0a0b0d`/`#101114`/`#eceef1`) surfaces, a single indigo accent (`#4f46e5` / dark `#8b85ff`),
  and added semantic status colors (`--danger`/`--positive`/`--warning` + `-soft` variants) and
  `--shadow-lg`. `index.css` `@theme` mapping extended accordingly.
- **Acceptance criteria (met):** light + dark are high-contrast and neutral; one accent; status
  colors available to components; accessible focus indicator (2px accent outline).
- **Evidence:** theme tokens in `base.css`; `workspace.test.tsx` theme test still passes.

### R5 — Modern typography — **Done (Phase 1)**
- **Description:** Drop the serif display font; use a single modern sans stack; refine the type scale
  and hierarchy.
- **Priority:** P1.
- **Status:** Done.
- **Dependencies:** none.
- **Implementation:** removed `--font-display`; `--font-ui` is now an Inter-first sans stack used for
  all UI and headings; welcome/section H1s re-tuned (weight 650, tighter tracking, smaller clamp);
  assistant body 1rem/1.72; code uses `--font-code`.
- **Acceptance criteria (met):** one sans family across the app; consistent scale; no serif headings.
- **Evidence:** `base.css`, `chat.css` (`--font-display` reference removed).

### R9 — Global connectivity indicator — **Done (Phase 1)**
- **Description:** A global backend-offline indicator with recovery, differentiated from provider
  errors. No LLM calls; lightweight status endpoint only; avoid excessive polling.
- **Priority:** P1.
- **Status:** Done.
- **Dependencies:** backend `GET /health` (already in the contract and implemented).
- **Implementation:** `api.ts` adds `api.health()` (8s timeout, `{"status":"ok"}` schema).
  `app/use-backend-status.ts` polls it every 30s (lightweight, aborts on unmount) and exposes
  `checking | online | offline`. `AppShell` renders a thin, non-intrusive warning banner only when
  status is `offline`. Provider errors (429/502/503/504) remain inline chat errors, visually distinct.
- **Acceptance criteria (met):** offline banner appears when unreachable and clears on recovery;
  no live LLM request is made to check availability; polling is bounded (30s).
- **Evidence:** `backend-status.test.tsx` → checking→online, offline→online recovery.

### R14 — Recoverable ErrorBoundary — **Done (Phase 1)**
- **Description:** A recoverable React ErrorBoundary so a render error shows a recoverable screen
  instead of a blank app.
- **Priority:** P2.
- **Status:** Done.
- **Dependencies:** none.
- **Implementation:** `components/shared/ErrorBoundary.tsx` (class component, logs internally, offers
  "Try again" + "Reload app"). `App.tsx` wraps the whole app and each lazy route individually so one
  page's crash does not take down the shell.
- **Acceptance criteria (met):** a throwing child renders the recoverable fallback; children render
  normally when nothing throws.
- **Evidence:** `error-boundary.test.tsx` → fallback + normal-render tests.

### R17 — Complete suggested prompts — **Done (Phase 1)**
- **Description:** The "Find a detail" welcome suggestion was a dangling sentence ending in "about ".
  All suggestions must be complete, self-contained prompts.
- **Priority:** P3.
- **Status:** Done.
- **Dependencies:** none.
- **Implementation:** `ChatWelcome.tsx` prompts all now end as complete questions.
- **Acceptance criteria (met):** every suggestion is a complete question (no trailing space /
  fragment).
- **Evidence:** `chat.test.tsx` → "fills every suggested prompt with a complete, self-contained question".

### Phase 1 — Small interaction polish (no roadmap ID)
- **Description:** Improve copy-button feedback, consistent loading/disabled states, hover/focus, and
  mobile spacing/touch targets.
- **Priority:** P2/P3.
- **Status:** Done.
- **Implementation:** consistent `.spinner` and disabled styling; circular send/stop button with
  larger mobile hit target (2.85rem); stronger hover/focus states (accent border on composer
  focus-within, accent-filled citation chip hover); offline + error-boundary styles added.
- **Acceptance criteria (met):** interaction states are visually consistent; touch targets meet a
  comfortable minimum on mobile.
- **Evidence:** `chat.css`, `shell.css`, `base.css`; existing interaction tests still pass.

---

## Pending — Conversational experience

### R1 — Streaming responses — **Pending**
- **Description:** Stream `/ask` so tokens appear progressively instead of a single long "thinking"
  wait.
- **Priority:** P1.
- **Status:** Pending.
- **Dependencies:** **Backend** must expose a streaming (SSE/chunked) `/ask`.
- **Suggested phase:** Phase 2 (after backend streaming lands).
- **Acceptance criteria:** answer text appears incrementally; abort/timeout model preserved; no
  duplicate/final-state overwrite on stream end.

### R4 — Syntax highlighting — **Pending**
- **Description:** Highlight code blocks (currently a plain `<pre>`).
- **Priority:** P1.
- **Status:** Pending.
- **Dependencies:** a highlighting library (e.g. `shiki` or `react-syntax-highlighter`) — adds a
  dependency (owner approval required).
- **Suggested phase:** Phase 2.
- **Acceptance criteria:** fenced code shows language-appropriate highlighting; copy still works;
  theme-aware in dark mode.

### R6 — Improved interactive citations — **Pending**
- **Description:** Make citation chips larger / hover-reveal the source, reducing number-matching.
- **Priority:** P1.
- **Status:** Pending (chips were enlarged + hover accent in Phase 1, but hover-reveal is not built).
- **Dependencies:** none.
- **Suggested phase:** Phase 2.
- **Acceptance criteria:** hovering a chip previews the matching source; clicking still opens Sources
  and focuses the item.

### R7 — Regenerate successful answers — **Pending**
- **Description:** A "Regenerate" action on a completed assistant message (not just failed ones).
- **Priority:** P2.
- **Status:** Pending.
- **Dependencies:** none (the `retry` path is close; needs a non-failed entrypoint).
- **Suggested phase:** Phase 2.
- **Acceptance criteria:** regenerating a completed answer re-issues the request and replaces the
  message; does not duplicate the user question.

### R8 — Model and token metadata — **Pending**
- **Description:** Show `model` + `tokens_used` (parsed but currently not rendered) as a subtle
  answer footer.
- **Priority:** P2.
- **Status:** Pending.
- **Dependencies:** none.
- **Suggested phase:** Phase 2.
- **Acceptance criteria:** when present, a subtle footer shows model and token usage; absent when null.

### R16 — Character-limit feedback — **Pending**
- **Description:** Show feedback as the question approaches the backend max (`rag_max_question_chars`,
  default 2000).
- **Priority:** P3.
- **Status:** Pending.
- **Dependencies:** none.
- **Suggested phase:** Phase 3.
- **Acceptance criteria:** a counter warns near the limit; over-limit input is prevented with a clear
  message.

### R18 — Optional retrieval controls — **Pending**
- **Description:** Optional `top_k` / "detail level" control (the client already accepts `top_k`).
- **Priority:** P3.
- **Status:** Pending.
- **Dependencies:** none.
- **Suggested phase:** Phase 3.
- **Acceptance criteria:** an advanced control sends `top_k`; default (backend value) when unset.

---

## Pending — Documents

### R10 — Clear indexing status and workflow — **Pending**
- **Description:** Per-document "Indexed / Not indexed / Error" badge and clearer post-upload
  guidance (a document isn't searchable until indexed).
- **Priority:** P2.
- **Status:** Pending.
- **Dependencies:** partially backend (a reliable per-document indexed state would help; auto-index is
  optional).
- **Suggested phase:** Phase 3.
- **Acceptance criteria:** each document shows its index state; post-upload guidance tells the user to
  index; error state is distinct.

### R11 — Document deletion — **Blocked (backend dependency)**
- **Description:** Delete a document from the library.
- **Priority:** P2.
- **Status:** Blocked — the API contract has no `DELETE /documents/{id}`.
- **Dependencies:** **Backend** must add `DELETE /documents/{id}` (and contract update via Agent 1).
- **Suggested phase:** Phase 3 (after the endpoint exists).
- **Acceptance criteria:** delete with confirmation removes the row; the index count refreshes.

---

## Pending — Platform UX

### R12 — Keyboard shortcuts / command palette — **Pending**
- **Description:** A global shortcut (e.g. Cmd/Ctrl+K) for New Chat, later a command palette.
- **Priority:** P2.
- **Status:** Pending.
- **Dependencies:** none.
- **Suggested phase:** Phase 3.
- **Acceptance criteria:** shortcut focuses/creates a new chat; a palette scaffold opens over any page.

### R13 — Extended design tokens and shadcn primitives — **Partial**
- **Description:** Centralize tokens (done for color/radius/shadow/semantic status) and add missing
  shadcn primitives (input, textarea, badge, tooltip, skeleton, dropdown-menu, select, separator).
- **Priority:** P2.
- **Status:** **Partial** — core token scale (colors, radii `--radius-*`, shadows, semantic status)
  is centralized in `base.css` + `index.css`. The missing shadcn primitives are not yet added.
- **Dependencies:** none.
- **Suggested phase:** Phase 3/4 (incremental adoption as features need them).
- **Acceptance criteria:** tokens drive components; new primitives exist and are reused; no wholesale
  CSS rewrite.

### R15 — Bundle optimization — **Pending**
- **Description:** Reduce the main chunk (currently >500 kB) and report a size budget.
- **Priority:** P3.
- **Status:** Pending.
- **Dependencies:** none (could revisit `motion`, used only for the welcome animation).
- **Suggested phase:** Phase 4.
- **Acceptance criteria:** a size budget / analyzer runs in CI; main chunk below the chosen limit.

### R19 — Virtualization if scale justifies it — **Pending**
- **Description:** Virtualize long message/document lists only if scale justifies it.
- **Priority:** P3.
- **Status:** Pending.
- **Dependencies:** none.
- **Suggested phase:** Phase 4 (only if conversations/tables grow large enough to warrant it).
- **Acceptance criteria:** long lists stay smooth without regressions; not added speculatively.

---

## Engineering follow-ups (retained, not standalone audit IDs)

### E1 — Stale-search cancellation — **Pending**
- **Description:** `DocumentSearch` uses a fire-and-forget mutation; a slow search cannot be
  cancelled. Wire an `AbortController`/`signal` so a superseded search is cancelled.
- **Priority:** P2.
- **Status:** Pending.
- **Dependencies:** none.
- **Suggested phase:** Phase 3.
- **Acceptance criteria:** a new search supersedes/cancels the previous in-flight request.

### E2 — Chat-state rendering efficiency — **Pending**
- **Description:** `use-chat.ts` returns a fresh `{ store, ...state }` object each render, so every
  consumer re-renders on any chat change. Consider a selector-based hook / stable references.
- **Priority:** P2.
- **Status:** Pending.
- **Dependencies:** none.
- **Suggested phase:** Phase 4.
- **Acceptance criteria:** unrelated chat changes do not force re-renders in consumers that do not
  depend on them.

---

## Explicitly not done in Phase 1 (intentionally)
- **Streaming (R1)** and **document deletion (R11)** — backend-dependent; out of Phase 1 scope.
- **No new state-management library** was introduced.
- **API contract unchanged.**
- **No backend (Python) files were modified.**
- The legacy Streamlit frontend, Docker, and database files were not touched.

## Recommended Phase 2 scope
1. **R4 syntax highlighting** (after dependency approval) — highest visible polish.
2. **R7 regenerate** + **R8 model/tokens footer** — small, high-value chat improvements.
3. **R6 interactive citations** — hover-reveal sources.
4. **R1 streaming** — as soon as the backend exposes a streaming `/ask`.


## Living Intelligence

**Phase A and B** explore an original visual identity in the development-only `/design-lab` route.
The exploration uses an indigo and slate surface palette, layered ambient lighting, a cool light
theme, and a custom SVG Aurora Orb. The Orb uses a shaded globe, clipped filaments and tilted
orbital tracks. Lighting and motion react to idle, focused, processing, completed, error and
stopped states. The control panel previews every state, and the composer runs a local simulated
turn with Stop and Retry. Its theme is independent of application settings. The production app
continues to use the existing design while the prototype is reviewed.

Motion tokens use 160 ms for interactions, 240 ms for standard transitions and 420 ms for larger
entrances. The preview uses the existing Motion dependency for entrances and lightweight CSS
transforms and opacity for the Orb. Continuous motion pauses for reduced-motion preferences and
hidden tabs. Mobile uses fewer animated SVG layers.

**Approval checkpoint.** If approved, Phase C adapts the visual identity to live chat, navigation
and the composer using the existing request state. Phase D applies the visual language to Documents
and indexes from actual API results. Phase E covers accessibility, package size, motion consistency
and regression testing.

Further work remains on the roadmap:

- Streaming (R1), syntax highlighting (R4), interactive citation previews and source navigation
  (R6), and regeneration (R7) retain their existing acceptance criteria.
- Conversation persistence needs a retention and storage policy. Conversational memory needs a
  backend contract for carrying context across turns.
- Document deletion (R11) needs a backend endpoint and index cleanup. AI Agents needs real
  execution, progress and error states before it can move beyond the placeholder.
- Interactive knowledge visualizations need stable document, page and chunk identifiers, real
  retrieval relationships and accessible alternatives to a visual graph. Agent workflow diagrams
  need actual execution events. Evaluate each visualization against a concrete information need.
- Later motion work can explore citation disclosure, source transitions and verified indexing
  feedback. Keep reduced motion, keyboard focus and the production bundle budget measurable.

### V2 - Aurora ribbons and responsive lighting

The second iteration gives the Orb an asymmetric silhouette formed by overlapping SVG ribbons
and filament lines. A local atmospheric layer follows the six preview states. Playback speed
eases on the same animation timeline, processing accelerates the flow, completion adds a brief
highlight, and stopping brings the ribbons to rest. Reduced motion keeps the artwork static.
Hidden tabs pause the loops, and mobile omits the optional moving sheen.

The lab also explores a smaller headline, a layered composer with a stable Send and Stop control,
a matching activity glyph, tactile prompt cards, and a sliding theme indicator. These are
prototype treatments for review at `/design-lab`. The existing approval checkpoint and all
roadmap items above still apply.

### Phase C1 - Production chat integration

The approved V2 ribbon, motion preferences, and composer sizing are shared by AI Chat and
Design Lab. Chat derives Orb feedback from composer focus and the active reply in its existing
request lifecycle, including retries of earlier messages. The empty chat uses the full artwork.
Active conversations use a compact state indicator and an animated mark while a reply is pending.
Chat and its shell use the V2 light and dark surfaces. The lab keeps its separate preview controls.

Pearlescent Intelligence refines the light theme across the chat shell and Design Lab. The
welcome scene uses localized violet-blue reflections on a silver-neutral foundation. The
active conversation uses an opaque reading surface, and the welcome composer uses restrained
desktop blur with an opaque fallback. Dark Mode retains the approved V2 material and motion.

Phase D remains pending. Design document status and indexing feedback from real API results,
including lexical fallback, persistence errors, and requests already in progress. Preserve the
existing R1-R19 recommendations and engineering follow-ups.

### Living Intelligence V3 - frontend visual system

Chat pairs an editorial question with a contoured ribbon illustration. Both themes use shared navigation, an opaque reading surface and elevated input controls. Documents, appearance settings and the planned Agents page share this system. Phase D Document Intelligence, streaming, durable conversations, advanced citations, agent execution and knowledge visualizations remain future milestones.

