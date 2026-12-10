"""Shared FastAPI dependency wiring for the backend.

Centralises construction of the :class:`IndexService`, the provider bundle, and the
:class:`RAGPipeline` so that every router (retrieval, ask, …) uses the same singletons.
Tests override these dependencies via ``app.dependency_overrides``.
"""

from __future__ import annotations

from functools import lru_cache

from enterprise_ai_document_assistant.core.config import get_settings
from enterprise_ai_document_assistant.providers.factory import ProviderFactory, Providers
from enterprise_ai_document_assistant.rag.pipeline import RAGPipeline
from enterprise_ai_document_assistant.services.documents.storage import DocumentStore
from enterprise_ai_document_assistant.services.retrieval.index import IndexService
from enterprise_ai_document_assistant.services.retrieval.vector_store import VectorStore


@lru_cache
def _providers() -> Providers:
    """Build the provider bundle once per process (no network at construction time)."""
    return ProviderFactory(get_settings()).create()


@lru_cache
def _index_service() -> IndexService:
    """Build a cached :class:`IndexService` wired with the provider bundle."""
    settings = get_settings()
    document_store = DocumentStore(settings.documents_dir)
    providers = _providers()
    vector_store = VectorStore(
        path=settings.vector_store_path,
        collection_name=settings.chroma_collection,
        distance_fn=settings.chroma_distance_fn,
        embedding_model=providers.embedding.model_name if providers.embedding else None,
        embedding_dimension=providers.embedding.dimension_or_none if providers.embedding else None,
    )
    return IndexService(
        settings=settings,
        document_store=document_store,
        vector_store=vector_store,
        embedder=providers.embedding,
        reranker=providers.reranker if settings.rerank_enabled else None,
    )


@lru_cache
def _rag_pipeline() -> RAGPipeline:
    """Build a cached :class:`RAGPipeline` sharing the same IndexService and providers."""
    settings = get_settings()
    service = _index_service()
    providers = _providers()
    return RAGPipeline(settings=settings, retriever=service.retriever, llm=providers.llm)
