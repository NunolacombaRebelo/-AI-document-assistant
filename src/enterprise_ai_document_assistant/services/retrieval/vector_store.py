"""Embedded ChromaDB vector store (Milestone 2 + Milestone 3).

Implements the ``VectorStore`` interface from ``docs/contracts/retrieval.md`` using **embedded
ChromaDB** (ADR 0007). It persists to ``vector_store_path`` (git-ignored, volume-backed in Docker)
and requires no external service.

**Milestone 3 — dimension strategy (ADR 0009).**

- **Vector mode** (``embedding_model`` set): the collection name is **versioned** by the embedding
  model and dimension — ``{base}_{model_slug}_{dimension}`` — so incompatible vectors never mix and
  a model/dimension change creates a new collection (the old one is left intact, never deleted).
  Real vectors are written with an explicit ``embeddings`` field; the embedding dimension is
  validated before every write.
- **``vectors_present``** is ``True`` only when the active collection contains at least one real
  (non-zero) embedding. In lexical-only mode it is ``False``. ``query`` raises if called when no
  real vectors are present, so the application never presents missing vectors as semantic results.

**Chroma implicit-model guard (discrepancy with ADR 0009, documented).** ADR 0009 states that in
lexical-only mode the store should call ``add``/``upsert`` **without** an ``embeddings`` field and
that "no vector is written and no embedding model runs." Verified against ``chromadb 1.5.9``: this
is **not** the case — when ``documents`` is supplied without ``embeddings`` and no custom
``embedding_function`` is set, Chroma runs its **default local ONNX embedding model** and stores a
real 384-dim vector. Since the requirement is to *never* run Chroma's implicit embedding model, this
store supplies a **no-op zero-vector embedding function** in lexical-only mode to suppress the
default model. The zero vectors are storage placeholders only and are **never** used for ranking
(``vectors_present`` stays ``False`` and ``query`` raises). Because the lexical-only collection is
named ``{base}`` (no model slug) and vector mode uses a separate
``{base}_{model}_{dim}`` collection, the placeholder dimension can never conflict with a real
model's collection. See the coordination note in ``docs/handoffs/02-backend.md``.

The store is safe to call when the collection is empty (returns ``[]``).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence

import chromadb
import numpy as np
from chromadb.api.types import EmbeddingFunction

from enterprise_ai_document_assistant.services.retrieval.models import Chunk, chunk_metadata

logger = logging.getLogger(__name__)

#: Sanitize a model identifier into a collection-name slug: lowercase, non-alphanumeric runs
#: replaced with ``-``, leading/trailing ``-`` stripped, truncated to 40 chars.
_SLUG_RE = re.compile(r"[^a-z0-9]+")

#: Dimension of the no-op placeholder vector used only to suppress Chroma's default embedding model
#: in lexical-only mode. It is never used for ranking and lives in a separate (base-named)
#: collection, so it cannot conflict with a real model's dimension-versioned collection.
_NOOP_DIM = 384


def model_slug(model: str) -> str:
    """Return a sanitized, collection-name-safe slug for an embedding model identifier."""
    slug = _SLUG_RE.sub("-", model.lower()).strip("-")
    return slug[:40] or "model"


def collection_name_for(base: str, embedding_model: str | None, dimension: int | None) -> str:
    """Compute the Chroma collection name per ADR 0009.

    - Lexical-only (``embedding_model=None``): the base name (text + metadata only, no real
      vectors).
    - Vector mode: ``{base}_{model_slug}_{dimension}``.
    """
    if embedding_model is None:
        return base
    return f"{base}_{model_slug(embedding_model)}_{dimension}"


class _NoOpEmbeddingFunction(EmbeddingFunction):
    """No-op embedding function that returns a fixed zero vector (no model, no download).

    Used **only** in lexical-only mode to suppress Chroma's default local ONNX embedding model. The
    zero vector is a storage placeholder and is never used for ranking (``vectors_present`` stays
    ``False`` and ``query`` raises). See the module docstring for the discrepancy with ADR 0009.
    """

    def __init__(self, dim: int = _NOOP_DIM) -> None:
        self._dim = dim

    @staticmethod
    def name() -> str:
        """A stable identifier for this embedding function (Chroma calls ``name()``)."""
        return "noop-zero"

    def get_config(self) -> dict:
        """Return a serializable configuration (Chroma requires ``get_config()``)."""
        return {"dim": self._dim}

    @staticmethod
    def build_from_config(config: dict) -> _NoOpEmbeddingFunction:
        """Reconstruct the function from its config (Chroma requires ``build_from_config()``)."""
        return _NoOpEmbeddingFunction(dim=int(config.get("dim", _NOOP_DIM)))

    @staticmethod
    def validate_config(config: dict) -> None:
        """Validate the config (Chroma requires ``validate_config()``)."""
        dim = config.get("dim", _NOOP_DIM)
        if not isinstance(dim, int) or dim < 1:
            raise ValueError("dim must be a positive integer")

    def __call__(self, input):
        return [np.zeros(self._dim, dtype="float32") for _ in input]


class VectorStore:
    """Embedded ChromaDB-backed store for chunk text, metadata, and (Milestone 3) embeddings."""

    def __init__(
        self,
        path: str,
        collection_name: str,
        distance_fn: str = "cosine",
        embedding_model: str | None = None,
        embedding_dimension: int | None = None,
    ) -> None:
        self._path = path
        self._base_collection = collection_name
        self._distance_fn = distance_fn
        self._embedding_model = embedding_model
        self._embedding_dimension = embedding_dimension
        self._collection_name = collection_name_for(
            collection_name, embedding_model, embedding_dimension
        )
        self._client = chromadb.PersistentClient(path=path)
        self._collection = self._open_collection()
        # vectors_present is derived from the collection contents (not a hardcoded flag): True only
        # when the active collection holds at least one real embedding.
        self._vectors_present = self._detect_vectors_present()
        logger.info(
            "Opened Chroma collection '%s' at %s (distance=%s, model=%s, dim=%s)",
            self._collection_name,
            path,
            distance_fn,
            embedding_model,
            embedding_dimension,
        )

    def _open_collection(self):
        """Open (or create) the Chroma collection, handling embedding-function migration.

        In lexical-only mode (no embedding model) we supply a no-op zero-vector embedding function
        to suppress Chroma's default local ONNX model (which would otherwise run and store a real
        384-dim vector). In vector mode we always supply explicit embeddings, so no embedding
        function is needed (and none is passed, so the default model is never invoked).

        If the collection already exists with a *different* persisted embedding function (e.g. the
        Milestone 2 ``zero-placeholder`` collection), Chroma raises a conflict. Per ADR 0009 we
        never delete an existing collection, so in that case we open it without specifying an
        embedding function (using the persisted one) rather than failing.
        """
        embedding_function = _NoOpEmbeddingFunction() if self._embedding_model is None else None
        try:
            return self._client.get_or_create_collection(
                name=self._collection_name,
                metadata={"hnsw:space": self._distance_fn},
                embedding_function=embedding_function,
            )
        except ValueError as exc:
            if "embedding function" in str(exc).lower() and embedding_function is not None:
                logger.warning(
                    "Collection '%s' already has a different embedding function; opening it as-is "
                    "(no migration, no deletion).",
                    self._collection_name,
                )
                return self._client.get_or_create_collection(
                    name=self._collection_name,
                    metadata={"hnsw:space": self._distance_fn},
                )
            raise

    # --- Collection identity ------------------------------------------------

    @property
    def collection_name(self) -> str:
        """The active (possibly versioned) Chroma collection name."""
        return self._collection_name

    @property
    def embedding_model(self) -> str | None:
        return self._embedding_model

    @property
    def embedding_dimension(self) -> int | None:
        return self._embedding_dimension

    def _detect_vectors_present(self) -> bool:
        """Return True if the active collection contains at least one real embedding.

        A collection that was created in lexical-only mode (no embeddings written) has no vectors.
        We probe by fetching one record and checking whether it carries a non-zero embedding.
        """
        if self._collection.count() == 0:
            return False
        try:
            result = self._collection.get(limit=1, include=["embeddings"])
        except Exception:
            return False
        embeddings = result.get("embeddings")
        if embeddings is None or len(embeddings) == 0:
            return False
        vec = embeddings[0]
        if vec is None:
            return False
        try:
            return any(float(x) != 0.0 for x in vec)
        except (TypeError, ValueError):
            return False

    @property
    def vectors_present(self) -> bool:
        """Whether the active collection contains at least one real (non-placeholder) embedding."""
        return self._vectors_present

    # --- Write path ---------------------------------------------------------

    def add(self, chunks: Sequence[Chunk]) -> None:
        """Upsert chunks into Chroma.

        - Chunks with a real ``embedding`` are upserted with that explicit vector (vector mode). The
          embedding dimension is validated against the expected dimension before writing (ADR 0009).
        - Chunks with ``embedding=None`` are stored with text + metadata. In lexical-only mode the
          no-op embedding function writes a zero placeholder (never used for ranking); in vector
          mode this should not occur (the index service attaches embeddings to every chunk).

        Raises:
            ValueError: if a real embedding's dimension does not match the expected dimension.
        """
        if not chunks:
            return
        real = [c for c in chunks if c.embedding is not None]
        lexical = [c for c in chunks if c.embedding is None]

        if lexical and self._embedding_model is not None:
            raise ValueError("Semantic collections require explicit embeddings.")

        if real:
            # Vector mode: validate every real embedding's dimension before writing.
            for c in real:
                self._validate_embedding(c)
            self._collection.upsert(
                ids=[c.id for c in real],
                documents=[c.text for c in real],
                metadatas=[chunk_metadata(c) for c in real],
                embeddings=[c.embedding for c in real],
            )
            self._vectors_present = True
        if lexical:
            # The lexical collection's no-op function suppresses Chroma's default model.
            self._collection.upsert(
                ids=[c.id for c in lexical],
                documents=[c.text for c in lexical],
                metadatas=[chunk_metadata(c) for c in lexical],
            )
        logger.info("Upserted %d chunk(s) into Chroma", len(chunks))

    def replace_document(self, document_id: str, chunks: Sequence[Chunk]) -> None:
        """Replace one document's vector records and remove IDs absent from the new chunk set."""
        previous = self._collection.get(
            where={"document_id": document_id}, include=["documents", "metadatas", "embeddings"]
        )
        previous_ids = set(previous["ids"])
        incoming_ids = {chunk.id for chunk in chunks}
        stale_ids = previous_ids - incoming_ids
        try:
            self.add(chunks)
            if stale_ids:
                self._collection.delete(ids=sorted(stale_ids))
        except Exception:
            # Upsert or deletion may have partially succeeded. Restore the exact active
            # collection, whose vectors may differ from chunks cached under an older model.
            introduced = incoming_ids - previous_ids
            if introduced:
                self._collection.delete(ids=sorted(introduced))
            if previous_ids:
                self._collection.upsert(
                    ids=previous["ids"],
                    documents=previous["documents"],
                    metadatas=previous["metadatas"],
                    embeddings=previous["embeddings"],
                )
            self._vectors_present = self._detect_vectors_present()
            raise
        if stale_ids and not chunks:
            self._vectors_present = self._detect_vectors_present()

    def _validate_embedding(self, chunk: Chunk) -> None:
        """Validate a chunk's real embedding against the expected dimension (ADR 0009)."""
        assert chunk.embedding is not None
        if (
            self._embedding_dimension is not None
            and len(chunk.embedding) != self._embedding_dimension
        ):
            raise ValueError(
                f"Embedding dimension mismatch for chunk '{chunk.id}': got {len(chunk.embedding)}, "
                f"expected {self._embedding_dimension} (model '{self._embedding_model}')."
            )

    # --- Read path ----------------------------------------------------------

    def query(self, embedding: list[float], top_k: int) -> list[tuple[str, float]]:
        """Return ``[(chunk_id, similarity_score)]`` best-first using the configured distance fn.

        Raises :class:`ValueError` if no real vectors are present, so missing vectors are never
        presented as semantic results. Returns ``[]`` for an empty collection.
        """
        if not self._vectors_present:
            raise ValueError(
                "No real vectors are present; vector search is unavailable in lexical-only mode."
            )
        if self._collection.count() == 0 or top_k <= 0:
            return []
        result = self._collection.query(query_embeddings=[embedding], n_results=top_k)
        ids = result["ids"][0] if result["ids"] else []
        distances = result["distances"][0] if result["distances"] else []
        # Convert distance to a similarity score (higher = better). For cosine, distance is in
        # [0, 2]; we return 1 - distance/2 so higher is better (matches the contract).
        scores = [1.0 - float(d) / 2.0 for d in distances]
        return list(zip(ids, scores, strict=True))

    def delete_document(self, document_id: str) -> None:
        """Remove all chunks for a document from the collection."""
        self._collection.delete(where={"document_id": document_id})
        self._vectors_present = self._detect_vectors_present()
        logger.info("Deleted Chroma chunks for document %s", document_id)

    def count(self) -> int:
        """Return the number of chunks in the collection."""
        return self._collection.count()

    def get_chunk(self, chunk_id: str) -> dict | None:
        """Return the stored document/metadata for a chunk id, or ``None``."""
        result = self._collection.get(ids=[chunk_id], include=["documents", "metadatas"])
        if not result["ids"]:
            return None
        return {
            "id": result["ids"][0],
            "document": result["documents"][0] if result["documents"] else None,
            "metadata": result["metadatas"][0] if result["metadatas"] else None,
        }
