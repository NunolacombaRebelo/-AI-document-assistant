"""Provider factory (Milestone 3).

The :class:`ProviderFactory` reads :class:`Settings` and returns the concrete providers (or
``None`` when a provider is not configured). It is the **only** place that constructs concrete
providers; the rest of the codebase depends on the Protocols, not the concrete classes. This makes
offline testing trivial: tests inject deterministic mock providers directly.

Activation rules (ADR 0010):
- ``embedding`` — ``None`` if ``embedding_api_key`` is empty (lexical-only mode).
- ``llm`` — ``None`` if no LLM key is configured. ``llm_api_key`` is preferred; the legacy
  ``openai_api_key`` is used as a fallback for backward compatibility.
- ``reranker`` — ``None`` if ``rerank_enabled`` is ``False`` or no reranker key is configured.

No network call is made at construction (providers create their HTTP client lazily).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from enterprise_ai_document_assistant.core.config import Settings
from enterprise_ai_document_assistant.providers.embedding import EmbeddingProvider
from enterprise_ai_document_assistant.providers.llm import LLMProvider
from enterprise_ai_document_assistant.providers.reranker import (
    NoOpReranker,
    OpenAICompatibleReranker,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Providers:
    """The set of providers resolved from settings.

    Any field may be ``None`` when the corresponding provider is not configured. ``reranker`` is
    never ``None`` — it is a :class:`NoOpReranker` when reranking is disabled, so callers can always
    call ``rerank`` safely.
    """

    embedding: EmbeddingProvider | None
    llm: LLMProvider | None
    reranker: NoOpReranker | OpenAICompatibleReranker


class ProviderFactory:
    """Builds providers from :class:`Settings` (or accepts explicit overrides for tests)."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def create(self) -> Providers:
        """Resolve the providers from settings. No network call is made."""
        s = self._settings
        embedding = self._build_embedding(s)
        llm = self._build_llm(s)
        reranker = self._build_reranker(s)
        return Providers(embedding=embedding, llm=llm, reranker=reranker)

    @staticmethod
    def _build_embedding(s: Settings) -> EmbeddingProvider | None:
        if not s.embedding_api_key:
            return None
        if not s.embedding_base_url:
            logger.warning(
                "EMBEDDING_API_KEY is set but EMBEDDING_BASE_URL is empty; "
                "embedding provider will not be configured."
            )
            return None
        return EmbeddingProvider(
            base_url=s.embedding_base_url,
            api_key=s.embedding_api_key,
            model=s.embedding_model,
            timeout=s.embedding_timeout,
            batch_size=s.embedding_batch_size,
            max_retries=s.embedding_max_retries,
            backoff_base=s.embedding_retry_backoff_base,
            backoff_max=s.embedding_retry_backoff_max,
            max_total_seconds=s.embedding_retry_max_total_seconds,
            dimension=s.embedding_dimension,
        )

    @staticmethod
    def _build_llm(s: Settings) -> LLMProvider | None:
        # Prefer the dedicated LLM key; fall back to the legacy openai_api_key for compatibility.
        api_key = s.llm_api_key or s.openai_api_key
        if not api_key:
            return None
        if not s.llm_base_url:
            logger.warning(
                "LLM_API_KEY is set but LLM_BASE_URL is empty; LLM provider will not be configured."
            )
            return None
        return LLMProvider(
            base_url=s.llm_base_url,
            api_key=api_key,
            model=s.llm_model,
            timeout=s.llm_timeout,
            max_tokens=s.llm_max_tokens,
            max_retries=s.llm_max_retries,
            backoff_base=s.llm_retry_backoff_base,
            backoff_max=s.llm_retry_backoff_max,
            max_total_seconds=s.llm_retry_max_total_seconds,
        )

    @staticmethod
    def _build_reranker(s: Settings) -> NoOpReranker | OpenAICompatibleReranker:
        if not s.rerank_enabled:
            return NoOpReranker()
        if not s.reranker_api_key or not s.reranker_base_url or not s.reranker_model:
            logger.warning(
                "Reranking is enabled but not fully configured; using the no-op reranker."
            )
            return NoOpReranker()
        return OpenAICompatibleReranker(
            base_url=s.reranker_base_url,
            api_key=s.reranker_api_key,
            model=s.reranker_model,
            timeout=s.reranker_timeout,
        )
