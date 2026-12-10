"""Indexing lifecycle and status (Milestone 2 + Milestone 3).

Orchestrates the document indexing lifecycle: chunking, persistence of chunks (the single source of
truth), rebuilding the BM25 index, and upserting into Chroma. The existing document storage
(Milestone 1) is the authoritative source for uploaded PDFs and metadata; the retrieval index is a
derived representation.

Indexing is **idempotent**: reindexing the same document replaces its chunks (upsert by
``Chunk.id``) rather than duplicating them. The original uploaded document is always preserved;
indexing never deletes user data.

**Milestone 3:** when an embedding provider is configured, indexing also generates real embeddings
for the chunks and writes them to the (dimension-versioned) Chroma collection. When no provider is
configured, indexing is lexical-only (text + metadata, no vectors) and works entirely offline.
``reindex_vectors()`` re-embeds all persisted chunks into the active collection (for model changes),
without re-uploading documents.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace
from threading import Lock

from enterprise_ai_document_assistant.core.config import Settings
from enterprise_ai_document_assistant.providers.embedding import EmbeddingProvider
from enterprise_ai_document_assistant.providers.errors import EmbeddingProviderError
from enterprise_ai_document_assistant.services.documents.extraction import extract_pdf_pages
from enterprise_ai_document_assistant.services.documents.models import DocumentStatus
from enterprise_ai_document_assistant.services.documents.storage import DocumentStore
from enterprise_ai_document_assistant.services.retrieval.bm25 import BM25Index
from enterprise_ai_document_assistant.services.retrieval.chunk_store import ChunkStore
from enterprise_ai_document_assistant.services.retrieval.chunking import (
    ChunkingConfig,
    chunk_pages,
)
from enterprise_ai_document_assistant.services.retrieval.models import Chunk
from enterprise_ai_document_assistant.services.retrieval.retriever import Retriever
from enterprise_ai_document_assistant.services.retrieval.vector_store import VectorStore

logger = logging.getLogger(__name__)

# Leave room for extraction, storage and transport within the interactive client timeout.
_INDEX_EMBEDDING_BUDGET_SECONDS = 20.0


class DocumentNotIndexableError(Exception):
    """Raised when a document has no extractable text to index (e.g. status ``error``)."""


class IndexInProgressError(Exception):
    """The same document already has an active indexing request."""


class IndexWriteError(Exception):
    """The new index could not be committed."""


@dataclass(frozen=True)
class IndexResult:
    """Outcome of indexing one document."""

    document_id: str
    chunks_indexed: int
    vectors_added: int
    embedding_failed: bool = False


@dataclass(frozen=True)
class IndexStatus:
    """Snapshot of the index state for ``GET /index/status``."""

    documents_indexed: int
    chunks_indexed: int
    vectors_present: bool
    retrieval_mode: str
    collection: str


class IndexService:
    """High-level indexing and retrieval operations."""

    def __init__(
        self,
        settings: Settings,
        document_store: DocumentStore,
        chunk_store: ChunkStore | None = None,
        vector_store: VectorStore | None = None,
        bm25: BM25Index | None = None,
        embedder: EmbeddingProvider | None = None,
        reranker: object | None = None,
    ) -> None:
        self._settings = settings
        self._document_store = document_store
        # Chunk store lives alongside documents under .data (git-ignored); the single source of
        # truth for the retrieval index.
        self._chunk_store = chunk_store or ChunkStore(_chunks_dir(settings))
        self._vector_store = vector_store
        self._bm25 = bm25 or BM25Index()
        self._embedder = embedder
        self._reranker = reranker
        self._write_lock = Lock()
        self._in_progress: set[str] = set()
        self._retriever = Retriever(
            settings,
            self._bm25,
            vector=self._vector_store,
            embedder=embedder,
            reranker=reranker,
        )
        # Rebuild the BM25 index from persisted chunks so it survives restarts.
        self._rebuild_bm25()

    @property
    def bm25(self) -> BM25Index:
        return self._bm25

    @property
    def store(self) -> DocumentStore:
        """The authoritative document store (Milestone 1) that holds uploaded PDFs/metadata."""
        return self._document_store

    @property
    def vector_store(self) -> VectorStore | None:
        return self._vector_store

    @property
    def retriever(self) -> Retriever:
        return self._retriever

    def _rebuild_bm25(self) -> None:
        self._bm25.build(self._chunk_store.all_chunks())

    def index_document(self, document_id: str) -> IndexResult:
        """Index (or reindex) one document. Idempotent.

        Raises :class:`DocumentNotIndexableError` if the document's status is ``error`` (no
        extractable text). Re-extracts from the stored PDF, chunks it, persists the chunks, rebuilds
        the BM25 index, and upserts into Chroma (vectors only if available).
        """
        with self._write_lock:
            if document_id in self._in_progress:
                raise IndexInProgressError
            self._in_progress.add(document_id)
        started = time.monotonic()
        try:
            return self._index_document(document_id)
        finally:
            with self._write_lock:
                self._in_progress.remove(document_id)
            logger.info("Index request finished in %.3fs", time.monotonic() - started)

    def _index_document(self, document_id: str) -> IndexResult:
        metadata = self._document_store.get(document_id)
        if metadata.status is not DocumentStatus.PROCESSED:
            raise DocumentNotIndexableError(
                f"Document '{document_id}' has no extractable text to index (status: "
                f"{metadata.status.value})."
            )

        pdf_path = self._document_store.root / f"{document_id}.pdf"
        data = pdf_path.read_bytes()
        pages = extract_pdf_pages(data)

        config = ChunkingConfig(
            target_size_tokens=self._settings.chunk_size_tokens,
            overlap_tokens=self._settings.chunk_overlap_tokens,
        )
        # created_at is stable per document so reindexing produces stable chunk metadata.
        created_at = metadata.created_at.isoformat()
        chunks = chunk_pages(
            pages,
            document_id=document_id,
            filename=metadata.filename,
            created_at=created_at,
            config=config,
        )

        # Generate real embeddings for the chunks when an embedding provider is configured.
        # Provider failures do not corrupt the existing index: the chunks are still persisted and
        # BM25-indexed (lexical), and the document remains searchable.
        embedding_failed = False
        if self._embedder is not None and chunks:
            try:
                texts = [chunk.text for chunk in chunks]
                if isinstance(self._embedder, EmbeddingProvider):
                    vectors = self._embedder.embed(
                        texts, timeout_budget=_INDEX_EMBEDDING_BUDGET_SECONDS
                    )
                else:
                    vectors = self._embedder.embed(texts)
                chunks = _replace_embeddings(chunks, vectors)
            except (EmbeddingProviderError, ValueError) as exc:
                embedding_failed = True
                category = (
                    exc.category.value
                    if isinstance(exc, EmbeddingProviderError)
                    else "invalid_vectors"
                )
                logger.warning("Document embedding failed (%s); using lexical indexing", category)

        with self._write_lock:
            previous = self._chunk_store.get_document(document_id)
            preserve_previous = (
                embedding_failed
                and any(chunk.embedding is not None for chunk in previous)
                and chunks == [replace(chunk, embedding=None) for chunk in previous]
            )
            if not preserve_previous:
                self._commit_document(document_id, chunks, previous)
        vectors_added = sum(
            1 for chunk in chunks if self._vector_store is not None and chunk.embedding is not None
        )

        logger.info(
            "Indexed document %s: %d chunk(s), %d vector(s) added",
            document_id,
            len(chunks),
            vectors_added,
        )
        return IndexResult(
            document_id=document_id,
            chunks_indexed=len(chunks),
            vectors_added=vectors_added,
            embedding_failed=embedding_failed,
        )

    def _commit_document(
        self, document_id: str, chunks: list[Chunk], previous: list[Chunk]
    ) -> None:
        try:
            self._chunk_store.save_document(document_id, chunks)
        except OSError as exc:
            logger.error("Chunk persistence failed (%s)", type(exc).__name__)
            raise IndexWriteError from exc

        try:
            if self._vector_store is not None:
                vector_chunks = chunks
                if self._vector_store.embedding_model is not None:
                    vector_chunks = [chunk for chunk in chunks if chunk.embedding is not None]
                self._vector_store.replace_document(document_id, vector_chunks)
        except Exception as exc:
            logger.error("Chroma write failed (%s)", type(exc).__name__)
            try:
                self._chunk_store.save_document(document_id, previous)
            except OSError as rollback_error:
                logger.error("Chunk rollback failed (%s)", type(rollback_error).__name__)
            raise IndexWriteError from exc
        self._rebuild_bm25()

    def reindex_vectors(self) -> int:
        """Re-embed all persisted chunks into the active vector collection.

        Used when the embedding model changes (ADR 0009): the chunk store is the single source of
        truth, so vectors are regenerated from the persisted chunk text and written to the
        (dimension-versioned) collection. Does not re-upload documents. Returns the number of
        vectors written.

        Raises:
            ValueError: if no embedding provider is configured.
        """
        if self._embedder is None:
            raise ValueError("No embedding provider configured; cannot reindex vectors.")
        if self._vector_store is None:
            raise ValueError("No vector store configured; cannot reindex vectors.")
        all_chunks = self._chunk_store.all_chunks()
        if not all_chunks:
            return 0
        vectors = self._embedder.embed([c.text for c in all_chunks])
        embedded = _replace_embeddings(all_chunks, vectors)
        self._vector_store.add(embedded)
        logger.info("Reindexed vectors for %d chunk(s)", len(embedded))
        return len(embedded)

    def remove_document(self, document_id: str) -> None:
        """Remove a document's chunks from the index (and Chroma). Does not delete the PDF."""
        self._chunk_store.delete_document(document_id)
        if self._vector_store is not None:
            self._vector_store.delete_document(document_id)
        self._rebuild_bm25()
        logger.info("Removed document %s from the index", document_id)

    def status(self) -> IndexStatus:
        """Return the current index status snapshot."""
        with self._write_lock:
            documents = self._chunk_store.all_documents()
            vectors_present = bool(self._vector_store and self._vector_store.vectors_present)
        return IndexStatus(
            documents_indexed=len(documents),
            chunks_indexed=sum(map(len, documents.values())),
            vectors_present=vectors_present,
            retrieval_mode=self._settings.retrieval_mode,
            collection=self._settings.chroma_collection,
        )

    def search(self, query: str, top_k: int | None = None) -> tuple[list, str]:
        """Run a search in the configured mode. Returns ``(results, effective_mode)``."""
        return self._retriever.search(query, top_k=top_k)


def _chunks_dir(settings: Settings) -> str:
    """Derive the chunk store directory from the configured documents directory.

    Chunks are stored alongside documents under ``.data`` (git-ignored) so all runtime data is
    isolated together.
    """
    from pathlib import Path

    base = Path(settings.documents_dir).parent
    return str(base / "chunks")


def _replace_embeddings(chunks: list[Chunk], vectors: list[list[float]]) -> list[Chunk]:
    return [replace(chunk, embedding=vector) for chunk, vector in zip(chunks, vectors, strict=True)]
