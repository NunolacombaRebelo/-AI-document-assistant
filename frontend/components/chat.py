"""The "Ask" page: a conversational RAG interface over the document index.

Two operating modes, chosen at runtime from ``GET /providers/status``:

- **Grounded answers** (LLM configured): the question goes to ``POST /ask``; the assistant
  message shows the generated answer (readable Markdown) followed by the validated source
  citations. An abstention (``answer`` null) is shown as a clear "not enough information"
  message, never as a fabricated answer.
- **Keyword search** (no LLM configured): the question goes to ``POST /search`` (BM25); the
  assistant message shows the ranked passages, clearly labelled as keyword retrieval, with a
  note that grounded answers require an LLM provider. No fake AI answers are produced.

The conversation history lives in Streamlit session state (``KEY_CONVERSATION``) and survives
reruns and page switches within the session. It is intentionally NOT persisted across sessions.

Owned by Agent 3 (Frontend Engineering).
"""

from __future__ import annotations

import html as _html

import streamlit as st
from frontend.api.client import (
    APIError,
    BackendUnavailableError,
    DocumentAPIClient,
    HTTPStatusError,
    RequestTimeoutError,
    UnexpectedResponseError,
)
from frontend.api.models import AskResponse, ProviderStatus, SearchResponse

from frontend import state, theme

# Suggestion chips shown when the conversation is empty.
EXAMPLE_QUERIES = [
    "What is the refund policy?",
    "How do I reset my password?",
    "What are the support hours?",
]

MODE_LABEL_RAG = "Grounded answers · LLM + retrieval"
MODE_LABEL_BM25 = "BM25 · keyword retrieval"
MODE_NOTE_RAG = "Answers are generated from your indexed documents with source citations."
MODE_NOTE_BM25 = "Grounded answers need an LLM provider; showing keyword matches meanwhile."
MODE_NOTE_OFFLINE = "Backend offline — results unavailable until it is reachable."

# User-facing transport-error messages (shared by the /ask and /search paths).
_BACKEND_OFFLINE_MESSAGE = "Cannot connect to the Aurora backend. Please check the service."
_CLIENT_TIMEOUT_MESSAGE = "The request exceeded the maximum waiting time. Please try again."


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def render_ask_page(client: DocumentAPIClient) -> None:
    """Render the full Ask page: header, readiness indicator, conversation, composer."""
    theme.page_header(
        eyebrow="Ask",
        title="Ask your documents",
        description="Type a question and get an answer grounded in your indexed documents.",
    )

    status = _get_provider_status(client)
    _render_mode_indicator(status)
    _render_conversation()
    _render_composer(client, status)


# ---------------------------------------------------------------------------
# Provider readiness
# ---------------------------------------------------------------------------


def _get_provider_status(client: DocumentAPIClient) -> ProviderStatus | None:
    """Return the cached provider status, fetching it once per session.

    Returns ``None`` when the backend is unreachable or the call fails — the page must stay
    usable (keyword search is attempted per question and its own errors surface in the chat).
    """
    cached = state.get(state.KEY_PROVIDER_STATUS)
    if cached is not None:
        return cached
    try:
        status = client.providers_status()
    except APIError:
        return None
    state.set_value(state.KEY_PROVIDER_STATUS, status)
    return status


def _render_mode_indicator(status: ProviderStatus | None) -> None:
    """One-line indicator of the retrieval/answer mode actually in effect."""
    if status is None:
        label, note, dot = MODE_LABEL_BM25, MODE_NOTE_OFFLINE, "offline"
    elif status.rag_available:
        label, note, dot = MODE_LABEL_RAG, MODE_NOTE_RAG, "rag"
    else:
        label, note, dot = MODE_LABEL_BM25, MODE_NOTE_BM25, "bm25"
    st.markdown(
        f"""
<div class="aurora-mode aurora-mode-{dot}">
  <span class="aurora-mode-dot"></span>
  <span class="aurora-mode-label">{label}</span>
  <span class="aurora-mode-note">{note}</span>
</div>
""",
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Conversation area
# ---------------------------------------------------------------------------


def _render_conversation() -> None:
    """Render the full message history from session state."""
    messages: list[dict] = state.get(state.KEY_CONVERSATION, [])

    if not messages:
        _render_empty_state()
        return

    for msg in messages:
        _render_message(msg)


def _render_empty_state() -> None:
    """Polished empty state shown before any messages exist."""
    st.markdown(
        """
<div class="aurora-empty aurora-chat-empty">
  <div class="aurora-empty-icon">💬</div>
  <div class="aurora-empty-title">Start a conversation</div>
  <div class="aurora-empty-sub">
    Ask a question about your documents and I'll answer it using the most relevant passages.
  </div>
</div>
""",
        unsafe_allow_html=True,
    )
    _render_suggestions()


def _render_suggestions() -> None:
    """Show example-query chips when the conversation is empty."""
    cols = st.columns(len(EXAMPLE_QUERIES))
    for col, example in zip(cols, EXAMPLE_QUERIES, strict=True):
        with col:
            if st.button(example, key=f"suggest_{example}", use_container_width=True):
                _handle_query(example)


def _render_message(msg: dict) -> None:
    """Render a single message (user, assistant, or error) as a chat bubble."""
    role = msg.get("role", "user")

    if role == "user":
        _render_user_message(msg["text"])
    elif role == "assistant":
        _render_assistant_message(msg)
    elif role == "error":
        _render_error_message(msg["text"])


def _render_user_message(text: str) -> None:
    with st.chat_message("user"):
        html = f'<div class="aurora-bubble aurora-bubble-user">{_html.escape(text)}</div>'
        st.markdown(html, unsafe_allow_html=True)


def _render_assistant_message(msg: dict) -> None:
    with st.chat_message("assistant", avatar="🤖"):
        ask: AskResponse | None = msg.get("ask")
        if ask is not None:
            _render_ask_result(ask)
            return

        response: SearchResponse | None = msg.get("response")
        if response is not None:
            _render_results(response)
            return

        st.markdown(msg.get("text", ""))


def _render_error_message(text: str) -> None:
    with st.chat_message("assistant", avatar="⚠️"):
        st.error(text)


# ---------------------------------------------------------------------------
# Grounded-answer rendering (Milestone 3)
# ---------------------------------------------------------------------------


def _render_ask_result(ask: AskResponse) -> None:
    """Render a ``POST /ask`` result: generated answer, abstention, or no-context message."""
    mode = _html.escape(ask.mode, quote=True)
    model = _html.escape(ask.model, quote=True) if ask.model else None
    meta_bits = [mode]
    if model:
        meta_bits.append(model)
    if ask.tokens_used is not None:
        meta_bits.append(f"{ask.tokens_used.total_tokens} tokens")
    st.markdown(
        f'<div class="aurora-results-header">'
        f'<span class="aurora-results-count">Answer</span>'
        f'<span class="aurora-results-mode">{" · ".join(meta_bits)}</span>'
        f"</div>",
        unsafe_allow_html=True,
    )

    if ask.abstained:
        _render_abstention(ask.reason)
        return

    # Generated answer — rendered as Markdown, clearly separated from the sources below.
    st.markdown(
        f'<div class="aurora-answer">{ask.answer}</div>',
        unsafe_allow_html=True,
    )

    if ask.citations:
        _render_citations(ask.citations)


def _render_abstention(reason: str | None) -> None:
    """Clear, non-error message when the system declined to answer."""
    if reason == "model_abstained":
        title = "Not enough information in your documents"
        sub = (
            "The relevant passages were found, but they don't contain enough to answer "
            "this question reliably. Try rephrasing, or add more documents."
        )
    else:
        title = "No matching passages"
        sub = (
            "Nothing in your indexed documents matched this question. Try different "
            "keywords, or add more documents on the Documents page."
        )
    st.markdown(
        f"""
<div class="aurora-empty aurora-chat-empty">
  <div class="aurora-empty-icon">🔍</div>
  <div class="aurora-empty-title">{title}</div>
  <div class="aurora-empty-sub">{sub}</div>
</div>
""",
        unsafe_allow_html=True,
    )


def _render_citations(citations) -> None:
    """Render validated source citations as expandable, de-duplicated source details."""
    st.markdown(
        '<div class="aurora-citations-label">Sources</div>',
        unsafe_allow_html=True,
    )
    seen: set[tuple[str, int, int]] = set()
    for c in citations:
        key = (c.document_id, c.page, c.chunk_index)
        if key in seen:
            continue
        seen.add(key)
        name = _html.escape(c.filename, quote=True)
        excerpt = _html.escape(c.excerpt, quote=True)
        st.markdown(
            f"""
<details class="aurora-citation">
  <summary>📄 {name} · page {c.page}</summary>
  <div class="aurora-citation-excerpt">{excerpt}</div>
</details>
""",
            unsafe_allow_html=True,
        )


# ---------------------------------------------------------------------------
# Keyword-search rendering (fallback / no-LLM mode)
# ---------------------------------------------------------------------------


def _render_results(response: SearchResponse) -> None:
    """Render retrieved passages inside an assistant chat bubble."""
    count = len(response.results)
    plural = "s" if count != 1 else ""
    mode = _html.escape(response.mode, quote=True)
    query = _html.escape(response.query, quote=True)
    st.markdown(
        f'<div class="aurora-results-header">'
        f'<span class="aurora-results-count">{count} passage{plural} found</span>'
        f'<span class="aurora-results-mode">for "{query}" · {mode}</span>'
        f"</div>",
        unsafe_allow_html=True,
    )

    if not response.results:
        _render_no_results(response.query)
        return

    for i, result in enumerate(response.results, start=1):
        _render_result_card(i, result)


def _render_result_card(rank: int, result) -> None:
    name = _html.escape(result.filename, quote=True)
    text = _html.escape(result.text, quote=True)
    score = f"{result.score:.2f}"
    sources = ", ".join(_html.escape(s, quote=True) for s in result.sources) or "bm25"

    st.markdown(
        f"""
<div class="aurora-result">
  <div class="aurora-result-top">
    <span class="aurora-result-rank">#{rank}</span>
    <div class="aurora-result-source">
      <div class="aurora-result-filename">📄 {name}</div>
      <div class="aurora-result-meta">Page {result.page} · score {score} · {sources}</div>
    </div>
  </div>
  <details class="aurora-result-passage">
    <summary>View passage</summary>
    <div class="aurora-result-text">{text}</div>
  </details>
  <div class="aurora-result-cite">
    <span class="aurora-result-cite-label">Source</span>
    {name} · page {result.page}
  </div>
</div>
""",
        unsafe_allow_html=True,
    )


def _render_no_results(query: str) -> None:
    st.markdown(
        f"""
<div class="aurora-empty aurora-chat-empty">
  <div class="aurora-empty-icon">🔍</div>
  <div class="aurora-empty-title">No matching passages</div>
  <div class="aurora-empty-sub">
    Nothing matched "{_html.escape(query, quote=True)}". Try different keywords,
    or add more documents on the Documents page.
  </div>
</div>
""",
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Composer (bottom-anchored input)
# ---------------------------------------------------------------------------


def _render_composer(client: DocumentAPIClient, status: ProviderStatus | None) -> None:
    """Render the chat input at the bottom of the page.

    The input is disabled while a request is in flight so the user cannot submit a second question
    (and trigger a duplicate ``POST /ask``) until the current one completes.
    """
    in_flight = bool(state.get(state.KEY_ASK_IN_FLIGHT, False))
    placeholder = (
        "Ask a question about your documents…"
        if (status is None or status.rag_available)
        else "Ask a question (keyword search — no LLM configured)…"
    )
    query = st.chat_input(placeholder, key="ask_chat_input", disabled=in_flight)
    if query is not None and not in_flight:
        _handle_query(query, client, status)


# ---------------------------------------------------------------------------
# Query handling
# ---------------------------------------------------------------------------


def _handle_query(
    query: str,
    client: DocumentAPIClient | None = None,
    status: ProviderStatus | None = None,
) -> None:
    """Process a user question and append the outcome to the conversation.

    With an LLM configured the question goes to ``POST /ask``; otherwise it falls back to
    ``POST /search`` (keyword retrieval). If ``client`` or ``status`` are not provided
    (e.g. from suggestion chips before the composer renders), they are resolved here.

    A single submission triggers exactly one request. An in-flight guard (``KEY_ASK_IN_FLIGHT``) is
    set before the HTTP call and cleared in a ``finally`` block, so a Streamlit rerun cannot reissue
    the same request. The user's question is always appended to the conversation first, so it
    remains visible even if the request fails.
    """
    query = (query or "").strip()
    if not query:
        return

    # Guard against duplicate submissions (e.g. a rerun while a request is in flight).
    if state.get(state.KEY_ASK_IN_FLIGHT, False):
        return

    if client is None:
        client = DocumentAPIClient()
    if status is None:
        status = _get_provider_status(client)

    conversation: list[dict] = state.get(state.KEY_CONVERSATION, [])
    conversation.append({"role": "user", "text": query})

    state.set_value(state.KEY_ASK_IN_FLIGHT, True)
    try:
        rag = status is not None and status.rag_available
        if rag:
            _append_ask_outcome(conversation, client, query)
        else:
            _append_search_outcome(conversation, client, query)
    finally:
        # Always clear the in-flight guard so the next question can be submitted.
        state.set_value(state.KEY_ASK_IN_FLIGHT, False)

    state.set_value(state.KEY_CONVERSATION, conversation)
    # Force a rerun so the new messages render.
    st.rerun()


def _append_ask_outcome(conversation: list[dict], client: DocumentAPIClient, query: str) -> None:
    """Call ``POST /ask`` and append the result (or a mapped error) to the conversation.

    Errors are mapped from the typed exceptions and the structured ``status_code`` field (never
    brittle string matching). The user's question is already in the conversation, so it is preserved
    on failure.
    """
    with st.spinner("Generating an answer…"):
        try:
            result = client.ask(query)
        except BackendUnavailableError:
            conversation.append({"role": "error", "text": _BACKEND_OFFLINE_MESSAGE})
        except RequestTimeoutError:
            conversation.append({"role": "error", "text": _CLIENT_TIMEOUT_MESSAGE})
        except HTTPStatusError as exc:
            conversation.append({"role": "error", "text": _map_ask_http_error(exc)})
        except UnexpectedResponseError:
            conversation.append(
                {
                    "role": "error",
                    "text": "The backend returned an unexpected response. Please try again.",
                }
            )
        except APIError:
            conversation.append({"role": "error", "text": "The answer failed. Please try again."})
        else:
            conversation.append({"role": "assistant", "ask": result})


def _append_search_outcome(conversation: list[dict], client: DocumentAPIClient, query: str) -> None:
    """Call ``POST /search`` (keyword fallback) and append the result to the conversation."""
    with st.spinner("Searching your documents…"):
        try:
            response = client.search(query)
        except BackendUnavailableError:
            conversation.append({"role": "error", "text": _BACKEND_OFFLINE_MESSAGE})
        except RequestTimeoutError:
            conversation.append({"role": "error", "text": _CLIENT_TIMEOUT_MESSAGE})
        except HTTPStatusError as exc:
            conversation.append({"role": "error", "text": _map_http_error(exc)})
        except UnexpectedResponseError:
            conversation.append(
                {
                    "role": "error",
                    "text": "The backend returned an unexpected response. Please try again.",
                }
            )
        except APIError:
            conversation.append({"role": "error", "text": "The search failed. Please try again."})
        else:
            conversation.append({"role": "assistant", "response": response})


def _map_ask_http_error(exc: HTTPStatusError) -> str:
    """Map a ``POST /ask`` HTTP error to a concise, accurate, user-facing message.

    Uses the structured ``status_code`` (never brittle string matching). The backend classifies
    provider failures into 429 (rate limit), 504 (provider timeout), 502 (other provider failure),
    and 503 (no LLM configured).
    """
    if exc.status_code == 429:
        return _rate_limit_message(exc.detail)
    if exc.status_code == 504:
        return "The AI model took too long to respond. Please try again."
    if exc.status_code == 502:
        return "The AI service encountered an error while generating the answer."
    if exc.status_code == 503:
        return "The AI model is currently unavailable or not configured."
    if exc.status_code == 422:
        return "That question could not be processed. Please enter a valid question."
    return f"Answer failed ({exc.status_code}). Please try again."


def _rate_limit_message(detail: str) -> str:
    """Build a rate-limit message, appending a safe Retry-After hint when the backend supplied one.

    The backend includes a ``(retry after Ns)`` hint in the ``detail`` string when the provider
    supplied a ``Retry-After`` header. We surface it only when it is a positive number of seconds.
    """
    base = (
        "The AI service is temporarily busy or has reached a usage limit. Please try again shortly."
    )
    seconds = _parse_retry_after(detail)
    if seconds is not None:
        return f"{base} Try again in {seconds} second{'s' if seconds != 1 else ''}."
    return base


def _parse_retry_after(detail: str) -> int | None:
    """Extract a positive integer number of seconds from a ``(retry after Ns)`` hint.

    Returns ``None`` when no valid hint is present, so the caller can fall back to the generic
    message. Never surfaces raw backend details or internal endpoints.
    """
    if not detail:
        return None
    marker = "retry after "
    idx = detail.lower().find(marker)
    if idx == -1:
        return None
    remainder = detail[idx + len(marker) :]
    digits = ""
    for ch in remainder:
        if ch.isdigit():
            digits += ch
        else:
            break
    if not digits:
        return None
    try:
        value = int(digits)
    except ValueError:
        return None
    return value if value > 0 else None


def _map_http_error(exc: HTTPStatusError) -> str:
    if exc.status_code == 422:
        return "That query could not be processed. Please enter a valid search term."
    if exc.status_code in (500, 502, 503):
        return "The search service is temporarily unavailable. Please try again."
    return f"Search failed ({exc.status_code}). Please try again."
