"""OpenAI-compatible LLM provider (Milestone 3).

Implements the :class:`~enterprise_ai_document_assistant.providers.llm.LLMProvider` Protocol from
ADR 0010 using ``httpx`` (no ``openai`` SDK). It POSTs to ``{base_url}/chat/completions`` with the
OpenAI chat format and parses the response into an :class:`LLMResponse` (text + model + usage).

Design requirements honored:
- **No network at construction.** The ``httpx.Client`` is created lazily on the first call (or
  injected for tests).
- **System/user separation.** ``messages`` follows the OpenAI chat format; the provider passes them
  through verbatim (the RAG pipeline builds the system + user messages).
- **Generation parameters.** ``temperature`` and ``max_tokens`` are configurable per call.
- **Retries.** Bounded exponential backoff for 429 and 5xx; no retry for other 4xx (400/401/403
  fail fast). Honours the ``Retry-After`` response header when present. A configurable maximum
  total wall-clock duration caps the entire retry loop so a single request can never hang
  indefinitely.
- **Structured errors.** Every failure is raised as an :class:`LLMProviderError` carrying a
  :class:`ProviderErrorCategory` so the API layer can map it to the correct HTTP status code
  without inspecting raw strings.
- **Usage extraction.** Token usage is parsed from the response when the provider supplies it;
  ``usage`` is ``None`` when absent.
- **No secrets logged.** The API key is sent only as an ``Authorization: Bearer`` header and is
  never logged; request bodies (prompts) are never logged.
- **Streaming.** ``stream`` is defined in the interface but raises ``NotImplementedError`` in
  Milestone 3 (ADR 0010: not required).

The ``httpx.Client`` is injectable (``client`` parameter) so tests can pass a
``httpx.Client(transport=httpx.MockTransport(...))`` for fully offline, deterministic tests.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx

from enterprise_ai_document_assistant.providers.errors import (
    LLMProviderError,
    ProviderErrorCategory,
)

logger = logging.getLogger(__name__)

#: HTTP status codes that are transient and worth retrying (rate limit + server errors).
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


@dataclass(frozen=True)
class TokenUsage:
    """Token usage reported by the LLM provider (when available)."""

    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


@dataclass(frozen=True)
class LLMResponse:
    """A completed LLM generation: text, model, and optional token usage."""

    text: str
    model: str
    usage: TokenUsage | None = None


def _classify_http_status(status_code: int) -> ProviderErrorCategory:
    """Map an HTTP status code to a :class:`ProviderErrorCategory`."""
    if status_code == 400:
        return ProviderErrorCategory.INVALID_REQUEST
    if status_code == 401:
        return ProviderErrorCategory.AUTHENTICATION
    if status_code == 403:
        return ProviderErrorCategory.AUTHORIZATION
    if status_code == 429:
        return ProviderErrorCategory.RATE_LIMIT
    if status_code == 504:
        return ProviderErrorCategory.TIMEOUT
    if 500 <= status_code < 600:
        return ProviderErrorCategory.UPSTREAM
    return ProviderErrorCategory.UNEXPECTED


def _parse_retry_after(response: httpx.Response) -> float | None:
    """Extract the ``Retry-After`` header value as seconds, if present and valid."""
    raw = response.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        seconds = float(raw)
        return max(0.0, seconds) if math.isfinite(seconds) else None
    except (ValueError, TypeError):
        return None


class LLMProvider:
    """Protocol-compatible OpenAI-compatible LLM provider.

    Satisfies the ``LLMProvider`` Protocol from ``docs/contracts/retrieval.md``: ``model_name``,
    ``generate``, and ``stream``.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout: float = 30.0,
        max_tokens: int | None = None,
        max_retries: int = 3,
        backoff_base: float = 1.0,
        backoff_max: float = 8.0,
        max_total_seconds: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not base_url:
            raise ValueError("base_url is required for an LLM provider")
        if not api_key:
            raise ValueError("api_key is required for an LLM provider")
        if not model:
            raise ValueError("model is required for an LLM provider")
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")

        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._timeout = timeout
        self._default_max_tokens = max_tokens
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._backoff_max = backoff_max
        self._max_total_seconds = max_total_seconds
        # Injected client (for tests) or None (created lazily on first use — no network at init).
        self._client = client

    # --- Protocol properties ------------------------------------------------

    @property
    def model_name(self) -> str:
        """The model identifier (e.g. ``gpt-4o-mini``)."""
        return self._model

    # --- HTTP client (lazy) -------------------------------------------------

    def _get_client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                base_url=self._base_url,
                timeout=httpx.Timeout(self._timeout),
                headers={"Authorization": f"Bearer {self._api_key}"},
            )
        return self._client

    def close(self) -> None:
        """Close the underlying HTTP client if one was created (idempotent)."""
        if self._client is not None:
            self._client.close()
            self._client = None

    # --- Generation ---------------------------------------------------------

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        """Generate a completion. Returns an :class:`LLMResponse` with text + usage.

        Raises:
            LLMProviderError: on network failure, timeout, rate limit, or 4xx/5xx. The error
                carries a :class:`ProviderErrorCategory` for structured error mapping.
        """
        if not messages:
            raise LLMProviderError(
                "At least one message is required.",
                category=ProviderErrorCategory.INVALID_REQUEST,
            )

        payload: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": temperature,
        }
        effective_max_tokens = max_tokens if max_tokens is not None else self._default_max_tokens
        if effective_max_tokens is not None:
            payload["max_tokens"] = effective_max_tokens

        url = "/chat/completions"
        last_error: Exception | None = None
        last_category = ProviderErrorCategory.UNEXPECTED
        last_status: int | None = None
        last_retry_after: float | None = None
        start = time.monotonic()
        attempt = 0

        while True:
            remaining = self._max_total_seconds - (time.monotonic() - start)
            if remaining <= 0:
                if last_error is not None:
                    break
                raise LLMProviderError(
                    "LLM request budget exhausted.", category=ProviderErrorCategory.TIMEOUT
                )
            attempt += 1
            try:
                response = self._get_client().post(
                    url, json=payload, timeout=min(self._timeout, remaining)
                )
            except httpx.TimeoutException as exc:
                last_error = exc
                last_category = ProviderErrorCategory.TIMEOUT
                last_status = None
                last_retry_after = None
                logger.warning(
                    "LLM request timed out (attempt %d/%d, model=%s): %s",
                    attempt,
                    self._max_retries + 1,
                    self._model,
                    type(exc).__name__,
                )
            except httpx.HTTPError as exc:
                last_error = exc
                last_category = ProviderErrorCategory.CONNECTION
                last_status = None
                last_retry_after = None
                logger.warning(
                    "LLM request connection error (attempt %d/%d, model=%s): %s",
                    attempt,
                    self._max_retries + 1,
                    self._model,
                    type(exc).__name__,
                )
            else:
                if response.status_code in _RETRYABLE_STATUS:
                    last_error = LLMProviderError(
                        f"LLM provider returned HTTP {response.status_code}",
                        status_code=response.status_code,
                        category=_classify_http_status(response.status_code),
                        retry_after=_parse_retry_after(response),
                    )
                    last_category = last_error.category
                    last_status = response.status_code
                    last_retry_after = last_error.retry_after
                    logger.warning(
                        "LLM provider returned HTTP %d (attempt %d/%d, model=%s)",
                        response.status_code,
                        attempt,
                        self._max_retries + 1,
                        self._model,
                    )
                elif response.status_code == 401:
                    raise LLMProviderError(
                        "LLM provider rejected the API key (HTTP 401).",
                        status_code=401,
                        category=ProviderErrorCategory.AUTHENTICATION,
                    )
                elif response.status_code == 403:
                    raise LLMProviderError(
                        "LLM provider forbidden the request (HTTP 403).",
                        status_code=403,
                        category=ProviderErrorCategory.AUTHORIZATION,
                    )
                elif response.status_code >= 400:
                    raise LLMProviderError(
                        f"LLM provider error (HTTP {response.status_code}).",
                        status_code=response.status_code,
                        category=_classify_http_status(response.status_code),
                    )
                else:
                    return self._parse_response(response)

            # Decide whether to retry.
            if attempt > self._max_retries:
                break
            elapsed = time.monotonic() - start
            if elapsed >= self._max_total_seconds:
                logger.warning(
                    "LLM retry budget exhausted (%.1fs >= %.1fs cap) after %d attempt(s).",
                    elapsed,
                    self._max_total_seconds,
                    attempt,
                )
                break

            delay = self._compute_delay(attempt, last_retry_after)
            if elapsed + delay >= self._max_total_seconds:
                logger.warning(
                    "LLM retry would exceed total duration cap (%.1fs + %.1fs > %.1fs); "
                    "stopping after %d attempt(s).",
                    elapsed,
                    delay,
                    self._max_total_seconds,
                    attempt,
                )
                break

            logger.info(
                "Retrying LLM request in %.1fs (attempt %d/%d, category=%s, model=%s)",
                delay,
                attempt + 1,
                self._max_retries + 1,
                last_category.value,
                self._model,
            )
            time.sleep(delay)

        raise LLMProviderError(
            f"LLM provider failed after {attempt} attempt(s): "
            f"{type(last_error).__name__ if last_error else 'unknown error'}",
            status_code=last_status,
            category=last_category,
            retry_after=last_retry_after,
        )

    def stream(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> Iterator[str]:
        """Stream a completion token-by-token.

        Not implemented in Milestone 3 (ADR 0010: the interface is defined but streaming is not
        required). Raises :class:`NotImplementedError`.
        """
        raise NotImplementedError(
            "Streaming is not implemented in Milestone 3; use generate() instead."
        )

    def _compute_delay(self, attempt: int, retry_after: float | None) -> float:
        """Compute the delay before the next retry.

        If the provider supplied a ``Retry-After`` header, use it (capped at ``backoff_max``).
        Otherwise use exponential backoff: ``min(backoff_base * 2^(attempt-1), backoff_max)``.
        """
        if retry_after is not None:
            return min(retry_after, self._backoff_max)
        return min(self._backoff_base * (2 ** (attempt - 1)), self._backoff_max)

    def _parse_response(self, response: httpx.Response) -> LLMResponse:
        """Parse and validate an OpenAI-compatible chat-completions response."""
        try:
            data = response.json()
        except ValueError as exc:
            raise LLMProviderError(
                "LLM provider returned invalid JSON.",
                category=ProviderErrorCategory.MALFORMED_RESPONSE,
            ) from exc

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMProviderError(
                "LLM response missing 'choices'.",
                category=ProviderErrorCategory.MALFORMED_RESPONSE,
            )
        first = choices[0]
        if not isinstance(first, dict):
            raise LLMProviderError(
                "LLM response choice is malformed.",
                category=ProviderErrorCategory.MALFORMED_RESPONSE,
            )
        message = first.get("message")
        if not isinstance(message, dict):
            raise LLMProviderError(
                "LLM response missing 'message'.",
                category=ProviderErrorCategory.MALFORMED_RESPONSE,
            )
        text = message.get("content")
        if not isinstance(text, str):
            raise LLMProviderError(
                "LLM response 'content' is not a string.",
                category=ProviderErrorCategory.MALFORMED_RESPONSE,
            )

        model = data.get("model")
        if not isinstance(model, str) or not model:
            model = self._model

        usage = self._parse_usage(data.get("usage"))
        return LLMResponse(text=text, model=model, usage=usage)

    @staticmethod
    def _parse_usage(usage: Any) -> TokenUsage | None:
        """Parse the optional usage block; return None if absent or malformed."""
        if not isinstance(usage, dict):
            return None
        prompt = usage.get("prompt_tokens")
        completion = usage.get("completion_tokens")
        total = usage.get("total_tokens")
        if not all(isinstance(v, int) for v in (prompt, completion, total)):
            return None
        return TokenUsage(prompt_tokens=prompt, completion_tokens=completion, total_tokens=total)
