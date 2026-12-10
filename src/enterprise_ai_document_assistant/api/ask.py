"""RAG endpoints (Milestone 3).

Thin HTTP layer for grounded question answering and provider status.

Endpoints (see ``docs/contracts/api.md`` Milestone 3 section):
- ``POST /ask`` — grounded question answering.
- ``GET /providers/status`` — provider readiness (no network call, no secrets).
"""

from __future__ import annotations

import logging
import math

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from enterprise_ai_document_assistant.api.dependencies import _providers, _rag_pipeline
from enterprise_ai_document_assistant.providers.errors import (
    LLMProviderError,
    ProviderErrorCategory,
)
from enterprise_ai_document_assistant.rag.pipeline import (
    AskResult,
    QuestionValidationError,
    RAGPipeline,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ask"])


# --- Request / response models -----------------------------------------------


class AskRequest(BaseModel):
    """Request body for ``POST /ask``."""

    question: str = Field(min_length=1, description="The question to answer.")
    top_k: int | None = Field(default=None, ge=1, description="Max retrieved passages.")


class AskResponse(BaseModel):
    """Structured response for ``POST /ask``."""

    question: str
    answer: str | None
    citations: list[dict]
    mode: str
    model: str | None
    tokens_used: dict | None
    reason: str | None = None


class ProviderStatusResponse(BaseModel):
    """Response for ``GET /providers/status``. No secrets, no URLs."""

    embedding: dict
    llm: dict
    reranker: dict


# --- Endpoints ----------------------------------------------------------------


@router.post("/ask", response_model=AskResponse, summary="Grounded question answering")
def ask(
    body: AskRequest,
    pipeline: RAGPipeline = Depends(_rag_pipeline),  # noqa: B008
) -> AskResponse:
    """Answer a question grounded in the indexed documents.

    - ``422`` for an empty/invalid question (FastAPI validation).
    - ``503`` when no LLM provider is configured.
    - ``502`` when the LLM provider call fails.
    - ``200`` with a structured :class:`AskResponse` on success or abstention.
    """
    # Check LLM availability before doing any work.
    if pipeline.llm is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="LLM provider not configured. Set LLM_API_KEY to enable grounded answers.",
        )

    try:
        result = pipeline.ask(body.question, top_k=body.top_k)
    except QuestionValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except LLMProviderError as exc:
        logger.warning(
            "LLM request failed (category=%s, upstream_status=%s)",
            exc.category.value,
            exc.status_code,
        )
        raise HTTPException(
            status_code=_map_provider_error_status(exc),
            detail=_safe_provider_error_detail(exc),
            headers=_provider_error_headers(exc),
        ) from exc

    return _to_ask_response(body.question, result)


@router.get(
    "/providers/status", response_model=ProviderStatusResponse, summary="Provider readiness"
)
def providers_status(
    providers=Depends(_providers),  # noqa: B008
) -> ProviderStatusResponse:
    """Report which providers are configured. No network call, no secrets."""
    return ProviderStatusResponse(
        embedding={
            "configured": providers.embedding is not None,
            "model": providers.embedding.model_name if providers.embedding else None,
            "dimension": providers.embedding.dimension_or_none if providers.embedding else None,
        },
        llm={
            "configured": providers.llm is not None,
            "model": providers.llm.model_name if providers.llm else None,
        },
        reranker={
            "configured": providers.reranker.model_name is not None,
            "model": providers.reranker.model_name,
        },
    )


# --- Helpers ------------------------------------------------------------------


def _to_ask_response(question: str, result: AskResult) -> AskResponse:
    """Map an :class:`AskResult` to the API response model."""
    citations = [
        {
            "document_id": c.document_id,
            "filename": c.filename,
            "page": c.page,
            "chunk_index": c.chunk_index,
            "excerpt": c.excerpt,
        }
        for c in result.citations
    ]
    tokens = None
    if result.tokens_used is not None:
        tokens = {
            "prompt_tokens": result.tokens_used.prompt_tokens,
            "completion_tokens": result.tokens_used.completion_tokens,
            "total_tokens": result.tokens_used.total_tokens,
        }
    return AskResponse(
        question=question,
        answer=result.answer,
        citations=citations,
        mode=result.mode,
        model=result.model,
        tokens_used=tokens,
        reason=result.reason,
    )


def _map_provider_error_status(exc: LLMProviderError) -> int:
    """Map a provider error category to the appropriate HTTP status code.

    - RATE_LIMIT → 429 (the client can retry later)
    - TIMEOUT → 504 (upstream timed out)
    - AUTHENTICATION / AUTHORIZATION → 502 (misconfiguration, not a client error)
    - INVALID_REQUEST → 400 (the provider rejected the request shape)
    - UPSTREAM / CONNECTION / MALFORMED_RESPONSE / UNEXPECTED → 502
    """
    mapping = {
        ProviderErrorCategory.RATE_LIMIT: status.HTTP_429_TOO_MANY_REQUESTS,
        ProviderErrorCategory.TIMEOUT: status.HTTP_504_GATEWAY_TIMEOUT,
        ProviderErrorCategory.AUTHENTICATION: status.HTTP_502_BAD_GATEWAY,
        ProviderErrorCategory.AUTHORIZATION: status.HTTP_502_BAD_GATEWAY,
        ProviderErrorCategory.INVALID_REQUEST: status.HTTP_400_BAD_REQUEST,
        ProviderErrorCategory.UPSTREAM: status.HTTP_502_BAD_GATEWAY,
        ProviderErrorCategory.CONNECTION: status.HTTP_502_BAD_GATEWAY,
        ProviderErrorCategory.MALFORMED_RESPONSE: status.HTTP_502_BAD_GATEWAY,
        ProviderErrorCategory.UNEXPECTED: status.HTTP_502_BAD_GATEWAY,
        ProviderErrorCategory.NOT_CONFIGURED: status.HTTP_503_SERVICE_UNAVAILABLE,
    }
    return mapping.get(exc.category, status.HTTP_502_BAD_GATEWAY)


def _provider_error_headers(exc: LLMProviderError) -> dict[str, str]:
    headers = {"X-Aurora-Error-Code": f"llm_{exc.category.value}"}
    if exc.category == ProviderErrorCategory.RATE_LIMIT and exc.retry_after is not None:
        headers["Retry-After"] = str(math.ceil(exc.retry_after))
    return headers


def _safe_provider_error_detail(exc: LLMProviderError) -> str:
    """Build a safe, user-facing error detail from a provider error.

    Never includes API keys, base URLs, or request payloads. Includes the ``Retry-After``
    hint when the provider supplied one (useful for the frontend to show "try again in Xs").
    """
    base = {
        ProviderErrorCategory.AUTHENTICATION: "The AI provider rejected its credentials.",
        ProviderErrorCategory.AUTHORIZATION: "The AI provider denied access to the model.",
    }.get(exc.category, exc.detail)
    if exc.retry_after is not None:
        base += f" (retry after {exc.retry_after:.0f}s)"
    return f"LLM provider error: {base}"
