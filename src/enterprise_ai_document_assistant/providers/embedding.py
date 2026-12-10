"""OpenAI-compatible embedding provider (Milestone 3).

Implements the :class:`~enterprise_ai_document_assistant.providers.embedding.EmbeddingProvider`
Protocol from ADR 0010 using ``httpx`` (no ``openai`` SDK). It POSTs to ``{base_url}/embeddings``
with the OpenAI-compatible request format and parses the response.

Design requirements honored:
- **No network at construction.** The ``httpx.Client`` is created lazily on the first call (or
  injected for tests). Constructing the provider never touches the network.
- **Batching.** ``embed`` splits the input into batches of ``batch_size`` and issues one request per
  batch, preserving input/output ordering.
- **Validation.** The returned vector count must equal the input count, each vector must have the
  expected dimension (when known), and no element may be NaN or infinite.
- **Retries.** Bounded exponential backoff for 429 and 5xx; no retry for other 4xx (400/401/403
  fail fast). Honours the ``Retry-After`` response header when present. A configurable maximum
  operation budget is shared across batches and retries. HTTP attempt timeouts use the remaining
  budget.
- **Structured errors.** Every failure is raised as an :class:`EmbeddingProviderError` carrying a
  :class:`ProviderErrorCategory` so the API layer can map it to the correct HTTP status code
  without inspecting raw strings.
- **No secrets logged.** The API key is sent only as an ``Authorization: Bearer`` header and is
  never logged; request bodies (document text) are never logged.

The ``httpx.Client`` is injectable (``client`` parameter) so tests can pass a
``httpx.Client(transport=httpx.MockTransport(...))`` for fully offline, deterministic tests.
"""

from __future__ import annotations

import logging
import math
import time
from typing import Any

import httpx

from enterprise_ai_document_assistant.providers.errors import (
    EmbeddingProviderError,
    ProviderErrorCategory,
)

logger = logging.getLogger(__name__)

#: HTTP status codes that are transient and worth retrying (rate limit + server errors).
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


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


class EmbeddingProvider:
    """Protocol-compatible OpenAI-compatible embedding provider.

    Satisfies the ``EmbeddingProvider`` Protocol from ``docs/contracts/retrieval.md``:
    ``model_name``, ``dimension`` (property), and ``embed``.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout: float = 30.0,
        batch_size: int = 64,
        max_retries: int = 3,
        backoff_base: float = 1.0,
        backoff_max: float = 8.0,
        max_total_seconds: float = 60.0,
        dimension: int | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        if not base_url:
            raise ValueError("base_url is required for an embedding provider")
        if not api_key:
            raise ValueError("api_key is required for an embedding provider")
        if not model:
            raise ValueError("model is required for an embedding provider")
        if batch_size < 1:
            raise ValueError("batch_size must be >= 1")
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        if dimension is not None and dimension < 1:
            raise ValueError("dimension must be a positive integer or None")

        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._timeout = timeout
        self._batch_size = batch_size
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._backoff_max = backoff_max
        self._max_total_seconds = max_total_seconds
        # The expected dimension, if known up front. When None, it is learned from the first
        # successful embedding call and cached (ADR 0010: a provider that does not expose its
        # dimension can be probed with a single short string).
        self._dimension: int | None = dimension
        # Injected client (for tests) or None (created lazily on first use — no network at init).
        self._client = client

    # --- Protocol properties ------------------------------------------------

    @property
    def model_name(self) -> str:
        """The model identifier (e.g. ``text-embedding-3-small``)."""
        return self._model

    @property
    def dimension(self) -> int:
        """The output vector dimension.

        Returns the configured dimension if known. If it was not configured, it is learned from the
        first successful embedding call (a single probe) and cached. Raises
        :class:`EmbeddingProviderError` if no embedding has been made yet and the dimension is not
        configured (the caller must not rely on ``dimension`` before the first ``embed`` in that
        case).
        """
        if self._dimension is None:
            raise EmbeddingProviderError(
                "Embedding dimension is unknown; configure embedding_dimension or call embed first",
                category=ProviderErrorCategory.UNEXPECTED,
            )
        return self._dimension

    @property
    def dimension_or_none(self) -> int | None:
        """Return the known dimension, or ``None`` if not yet discovered.

        Safe to call at any time without triggering an embedding request. Use this in
        informational contexts (status endpoints, logging) where an unknown dimension should
        simply be reported as ``None`` rather than raising.
        """
        return self._dimension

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

    # --- Embedding ----------------------------------------------------------

    def embed(self, texts: list[str], *, timeout_budget: float | None = None) -> list[list[float]]:
        """Embed a batch of texts, returning one vector per input text, in order.

        Raises:
            EmbeddingProviderError: on network failure, timeout, rate limit, 4xx/5xx, or a
                malformed/invalid response (wrong count, wrong dimension, NaN/inf values). The
                error carries a :class:`ProviderErrorCategory` for structured error mapping.
        """
        if not texts:
            return []
        budget = self._max_total_seconds
        if timeout_budget is not None:
            budget = min(budget, timeout_budget)
        deadline = time.monotonic() + budget
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start : start + self._batch_size]
            batch_vectors = self._embed_batch(batch, deadline)
            vectors.extend(batch_vectors)
        # Learn the dimension from the first successful call if it was not configured.
        if self._dimension is None and vectors:
            self._dimension = len(vectors[0])
        return vectors

    def _embed_batch(self, texts: list[str], deadline: float) -> list[list[float]]:
        """Embed a single batch (one HTTP request), with bounded retries."""
        url = "/embeddings"
        payload: dict[str, Any] = {"model": self._model, "input": texts}
        last_error: Exception | None = None
        last_category = ProviderErrorCategory.UNEXPECTED
        last_status: int | None = None
        last_retry_after: float | None = None
        attempt = 0

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                if last_error is not None:
                    break
                raise EmbeddingProviderError(
                    "Embedding request budget exhausted.",
                    category=ProviderErrorCategory.TIMEOUT,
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
                    "Embedding request timed out (attempt %d/%d, model=%s): %s",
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
                    "Embedding request connection error (attempt %d/%d, model=%s): %s",
                    attempt,
                    self._max_retries + 1,
                    self._model,
                    type(exc).__name__,
                )
            else:
                if response.status_code in _RETRYABLE_STATUS:
                    last_error = EmbeddingProviderError(
                        f"Embedding provider returned HTTP {response.status_code}",
                        status_code=response.status_code,
                        category=_classify_http_status(response.status_code),
                        retry_after=_parse_retry_after(response),
                    )
                    last_category = last_error.category
                    last_status = response.status_code
                    last_retry_after = last_error.retry_after
                    logger.warning(
                        "Embedding provider returned HTTP %d (attempt %d/%d, model=%s)",
                        response.status_code,
                        attempt,
                        self._max_retries + 1,
                        self._model,
                    )
                elif response.status_code == 401:
                    raise EmbeddingProviderError(
                        "Embedding provider rejected the API key (HTTP 401).",
                        status_code=401,
                        category=ProviderErrorCategory.AUTHENTICATION,
                    )
                elif response.status_code == 403:
                    raise EmbeddingProviderError(
                        "Embedding provider forbidden the request (HTTP 403).",
                        status_code=403,
                        category=ProviderErrorCategory.AUTHORIZATION,
                    )
                elif response.status_code >= 400:
                    raise EmbeddingProviderError(
                        f"Embedding provider error (HTTP {response.status_code}).",
                        status_code=response.status_code,
                        category=_classify_http_status(response.status_code),
                    )
                else:
                    if time.monotonic() >= deadline:
                        raise EmbeddingProviderError(
                            "Embedding request budget exhausted.",
                            category=ProviderErrorCategory.TIMEOUT,
                        )
                    return self._parse_response(response, len(texts))

            # Decide whether to retry.
            if attempt > self._max_retries:
                break
            delay = self._compute_delay(attempt, last_retry_after)
            if time.monotonic() + delay >= deadline:
                logger.warning("Embedding retry budget exhausted after %d attempt(s).", attempt)
                break

            logger.info(
                "Retrying embedding request in %.1fs (attempt %d/%d, category=%s, model=%s)",
                delay,
                attempt + 1,
                self._max_retries + 1,
                last_category.value,
                self._model,
            )
            time.sleep(delay)

        raise EmbeddingProviderError(
            f"Embedding provider failed after {attempt} attempt(s): "
            f"{type(last_error).__name__ if last_error else 'unknown error'}",
            status_code=last_status,
            category=last_category,
            retry_after=last_retry_after,
        )

    def _compute_delay(self, attempt: int, retry_after: float | None) -> float:
        """Compute the delay before the next retry.

        If the provider supplied a ``Retry-After`` header, use it (capped at ``backoff_max``).
        Otherwise use exponential backoff: ``min(backoff_base * 2^(attempt-1), backoff_max)``.
        """
        if retry_after is not None:
            return min(retry_after, self._backoff_max)
        return min(self._backoff_base * (2 ** (attempt - 1)), self._backoff_max)

    def _parse_response(self, response: httpx.Response, expected_count: int) -> list[list[float]]:
        """Parse and validate an OpenAI-compatible embeddings response."""
        try:
            data = response.json()
        except ValueError as exc:
            raise EmbeddingProviderError(
                "Embedding provider returned invalid JSON.",
                category=ProviderErrorCategory.MALFORMED_RESPONSE,
            ) from exc

        items = data.get("data")
        if not isinstance(items, list):
            raise EmbeddingProviderError(
                "Embedding response missing 'data' array.",
                category=ProviderErrorCategory.MALFORMED_RESPONSE,
            )

        # OpenAI returns items with an 'index' field; sort by it to preserve input ordering even if
        # the provider reorders the response.
        indexed: list[tuple[int, list[float]]] = []
        for item in items:
            if not isinstance(item, dict) or "embedding" not in item:
                raise EmbeddingProviderError(
                    "Embedding response item missing 'embedding'.",
                    category=ProviderErrorCategory.MALFORMED_RESPONSE,
                )
            idx = item.get("index")
            if not isinstance(idx, int):
                raise EmbeddingProviderError(
                    "Embedding response item missing integer 'index'.",
                    category=ProviderErrorCategory.MALFORMED_RESPONSE,
                )
            indexed.append((idx, item["embedding"]))

        if len(indexed) != expected_count:
            raise EmbeddingProviderError(
                f"Embedding provider returned {len(indexed)} vector(s) "
                f"for {expected_count} input(s).",
                category=ProviderErrorCategory.MALFORMED_RESPONSE,
            )
        indexed.sort(key=lambda pair: pair[0])
        vectors = [self._validate_vector(vec) for _, vec in indexed]
        return vectors

    def _validate_vector(self, vec: Any) -> list[float]:
        """Validate a single vector: list of finite floats with the expected dimension."""
        if not isinstance(vec, list):
            raise EmbeddingProviderError(
                "Embedding vector is not a list.",
                category=ProviderErrorCategory.MALFORMED_RESPONSE,
            )
        out: list[float] = []
        for value in vec:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise EmbeddingProviderError(
                    "Embedding vector contains a non-numeric value.",
                    category=ProviderErrorCategory.MALFORMED_RESPONSE,
                )
            f = float(value)
            if math.isnan(f) or math.isinf(f):
                raise EmbeddingProviderError(
                    "Embedding vector contains NaN or infinite values.",
                    category=ProviderErrorCategory.MALFORMED_RESPONSE,
                )
            out.append(f)
        if self._dimension is not None and len(out) != self._dimension:
            raise EmbeddingProviderError(
                f"Embedding vector has dimension {len(out)}, expected {self._dimension}.",
                category=ProviderErrorCategory.MALFORMED_RESPONSE,
            )
        return out
