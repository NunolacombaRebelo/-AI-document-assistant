"""Provider error model (Milestone 3).

Implements the error hierarchy from ADR 0010. Provider errors carry an optional HTTP
``status_code``, a structured :class:`ProviderErrorCategory`, and a short, safe ``detail`` that
**never** includes the API key or the full request/response body. The RAG pipeline and API layer
catch these and map them to structured responses (not 500 crashes).

The category is the source of truth for classifying a failure (e.g. rate limit vs. timeout vs.
authentication). The API layer uses it to pick the correct HTTP status code and a safe, helpful
message without ever exposing internal URLs, credentials, or request payloads.
"""

from __future__ import annotations

from enum import StrEnum


class ProviderErrorCategory(StrEnum):
    """Structured classification of a provider failure.

    This is the stable, machine-readable category used by the API layer to map a provider failure to
    the correct HTTP status code and a safe user-facing message. It is independent of the concrete
    provider (OpenAI-compatible, Qwen gateway, etc.).
    """

    # --- HTTP status-based -------------------------------------------------
    INVALID_REQUEST = "invalid_request"  # HTTP 400
    AUTHENTICATION = "authentication"  # HTTP 401
    AUTHORIZATION = "authorization"  # HTTP 403
    RATE_LIMIT = "rate_limit"  # HTTP 429
    UPSTREAM = "upstream"  # HTTP 500/502/503/504

    # --- Transport / protocol ---------------------------------------------
    CONNECTION = "connection"  # DNS, connection refused/reset
    TIMEOUT = "timeout"  # read/connect/write timeout
    MALFORMED_RESPONSE = "malformed_response"  # invalid JSON / missing fields
    UNEXPECTED = "unexpected"  # any other unexpected failure

    # --- Configuration -----------------------------------------------------
    NOT_CONFIGURED = "not_configured"  # provider not configured (no key / no base URL)


class ProviderError(Exception):
    """Base class for all provider errors.

    Attributes:
        detail: A short, human-readable, safe message (no secrets, no full bodies).
        status_code: The HTTP status code from the provider, if the failure was an HTTP error.
        category: The structured :class:`ProviderErrorCategory` for this failure.
        retry_after: Optional ``Retry-After`` value (seconds) the provider returned on a rate limit.
    """

    def __init__(
        self,
        detail: str,
        status_code: int | None = None,
        category: ProviderErrorCategory = ProviderErrorCategory.UNEXPECTED,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code
        self.category = category
        self.retry_after = retry_after

    def __str__(self) -> str:  # pragma: no cover - trivial
        if self.status_code is not None:
            return f"{self.detail} (HTTP {self.status_code})"
        return self.detail


class EmbeddingProviderError(ProviderError):
    """Raised on embedding provider failure (network, timeout, rate limit, 4xx/5xx, bad vectors)."""


class LLMProviderError(ProviderError):
    """Raised on LLM provider failure (network, timeout, rate limit, 4xx/5xx)."""


class RerankerError(ProviderError):
    """Raised on reranker provider failure.

    Note: the :class:`~enterprise_ai_document_assistant.providers.reranker.Reranker` contract
    requires that a reranker never lets a failure escape ``rerank`` — it catches
    :class:`RerankerError` internally and returns the input unchanged. This class is still defined
    for the error model and for direct (non-``rerank``) use.
    """
