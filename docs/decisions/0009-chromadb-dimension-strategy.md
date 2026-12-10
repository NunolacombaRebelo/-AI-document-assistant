# ADR 0009 — ChromaDB dimension strategy and collection versioning

## Status
Accepted (Milestone 3)

## Context
Milestone 2 stores chunks in an embedded ChromaDB collection using a **zero-vector placeholder**
(`_PLACEHOLDER_DIM = 384`) to satisfy ChromaDB's add-time embedding requirement. This was necessary
because the Milestone 2 implementation did not distinguish between "store text + metadata" and
"store text + metadata + vector."

Two problems arise when real embeddings are introduced:

1. **Dimension mismatch.** ChromaDB collections have a fixed dimension. A collection initialized
   with 384-dim placeholder vectors will reject real embeddings of a different dimension (e.g.
   `text-embedding-3-small` = 1536). Verified: `InvalidArgumentError: Collection expecting
   embedding with dimension of 3, got 4`.
2. **Placeholder vectors are misleading.** Even though `vectors_present` gates queries, the
   collection's dimension is permanently set to the placeholder value, which may not match any real
   model.

**Verified ChromaDB API behaviour (chromadb 1.5.9):**
- `collection.add(ids=..., documents=..., metadatas=...)` **without** an `embeddings` field works
  correctly — no placeholder is required.
- `collection.get(where={...})` (metadata-only query) works on a collection that has no vectors.
- `collection.metadata` is a read-only property returning the collection's metadata dict.
- A collection's dimension is fixed at the time the first real embedding is written; subsequent
  writes with a different dimension raise `InvalidArgumentError`.

## Decision
**Eliminate the zero-vector placeholder entirely.** The `VectorStore` will:

### 1. Lexical-only mode: store text + metadata without embeddings
When no real embedding provider is configured, `VectorStore.add()` calls Chroma's `add`/`upsert`
**without** an `embeddings` field. ChromaDB stores the text and metadata; no vector is written.
The collection remains usable for metadata queries (e.g. `get(where={"document_id": ...})`) and
for future vector upserts. No placeholder dimension is set.

### 2. Vector mode: create the collection with the real model's dimension
When a real embedding provider is configured and the first real embedding is written, the
`VectorStore` ensures the collection's dimension matches the provider's output dimension. If the
collection already exists with a different (or no) dimension, a **new collection** is created with
a versioned name and the old collection is left intact (not deleted).

### 3. Collection identity and versioning
The Chroma collection name is derived from the embedding configuration:

```
{base_collection}_{model_slug}_{dimension}
```

Examples:
- Lexical-only (no provider): `documents` (text + metadata only, no vectors)
- `text-embedding-3-small` (1536-dim): `documents_text-embedding-3-small_1536`
- A custom 768-dim model: `documents_my-model_768`

`model_slug` is a sanitized version of the embedding model identifier (lowercase, non-alphanumeric
replaced with `-`, truncated to 40 chars). The dimension is the integer output dimension reported
by the embedding provider.

This naming scheme guarantees:
- **No silent dimension mismatches** — a different model or dimension always produces a different
  collection name.
- **No mixing of incompatible vectors** — vectors from different models never coexist in the same
  collection.
- **Safe reindexing** — switching models creates a new collection; the old one is preserved for
  rollback or inspection.
- **No destructive migration** — the old collection is never deleted automatically.

### 4. Dimension validation
Before writing any real embedding, the `VectorStore` validates that the embedding's length matches
the collection's expected dimension. A mismatch raises a clear error (not a silent truncation or
padding). The `EmbeddingProvider` interface exposes a `dimension` property so the store can validate
before the first write.

### 5. Reindexing from persisted chunks
The `ChunkStore` (`.data/chunks/*.json`) remains the single source of truth for chunk text and
metadata. When the embedding model changes, the system can re-embed all persisted chunks and write
them to the new collection. The old collection becomes orphaned (still on disk, not referenced by
the application). A future `reindex-all` endpoint (Agent 2) will trigger this.

### 6. `vectors_present` semantics
`vectors_present` is `True` only when the active collection contains at least one real (non-zero,
non-placeholder) embedding. In lexical-only mode (no embeddings written), it is `False`. The
`Retriever` uses this to decide whether vector/hybrid mode is available.

## Consequences
- **Positive:** no dimension mismatch failures; no misleading placeholder vectors; clean model
  switching; no destructive migrations; lexical-only mode is simpler (no artificial vectors).
- **Positive:** the collection name is self-describing (model + dimension), making debugging and
  inspection easier.
- **Negative:** switching embedding models creates a new collection, so disk usage grows until the
  old collection is manually cleaned up. This is acceptable for a local development tool; a future
  cleanup mechanism can be added.
- **Negative:** the `VectorStore` constructor signature changes (it must accept the embedding
  provider's dimension and model slug). This is an Agent 2 implementation detail; the contract in
  `docs/contracts/retrieval.md` is updated to reflect the new interface.
- **Migration from Milestone 2:** existing deployments with a 384-dim placeholder collection will
  need to reindex when a real embedding model is first configured. The old `documents` collection
  (with placeholders) is simply ignored; a new versioned collection is created. The chunk store
  (`.data/chunks/`) is unaffected — it stores text + metadata only, no vectors.

## Implementation notes for Agent 2
- `VectorStore.__init__` should accept `embedding_model: str | None` and `embedding_dimension:
  int | None` (from the configured provider, or `None` in lexical-only mode).
- `VectorStore.add()` should omit the `embeddings` field when no real embeddings are present.
- `VectorStore.add()` should validate embedding dimension before upserting.
- The collection name is computed from `(base_collection, model_slug, dimension)`.
- `vectors_present` should be derived from `collection.count()` and whether the collection was
  created with a real dimension (not from a hardcoded flag).
