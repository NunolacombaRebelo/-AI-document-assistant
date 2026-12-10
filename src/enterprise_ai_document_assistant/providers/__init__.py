"""Provider abstractions (Milestone 3).

Owned by Agent 2 (Backend Engineering). Concrete OpenAI-compatible providers for embeddings, LLM
generation, and optional reranking, plus the :class:`ProviderFactory` that resolves them from
settings. The rest of the codebase depends on the Protocols (see
``docs/contracts/retrieval.md`` and ADR 0010), not the concrete classes.
"""

from enterprise_ai_document_assistant.providers.embedding import EmbeddingProvider
from enterprise_ai_document_assistant.providers.errors import (
    EmbeddingProviderError,
    LLMProviderError,
    ProviderError,
    RerankerError,
)
from enterprise_ai_document_assistant.providers.factory import ProviderFactory, Providers
from enterprise_ai_document_assistant.providers.llm import LLMProvider, LLMResponse, TokenUsage
from enterprise_ai_document_assistant.providers.reranker import (
    NoOpReranker,
    OpenAICompatibleReranker,
)

__all__ = [
    "EmbeddingProvider",
    "EmbeddingProviderError",
    "LLMProvider",
    "LLMProviderError",
    "LLMResponse",
    "NoOpReranker",
    "OpenAICompatibleReranker",
    "ProviderError",
    "ProviderFactory",
    "Providers",
    "RerankerError",
    "TokenUsage",
]
