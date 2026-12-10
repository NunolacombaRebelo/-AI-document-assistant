"""Environment-based application configuration.

Configuration is read from environment variables (and an optional ``.env`` file) via
``pydantic-settings``. No real credentials are required for Phase 0: the application must start
without an OpenAI API key.

Owned by Agent 1 (Platform & Architecture). Backend-specific settings that Agent 2 needs should be
added here only through the coordinated dependency/configuration change procedure described in
``docs/contracts/ownership.md``.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, loaded from the environment.

    All values have safe defaults so the app starts on a clean machine with no ``.env`` file and
    no API credentials. Secrets (e.g. ``OPENAI_API_KEY``) are optional and never logged.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Application -------------------------------------------------------
    app_env: str = "development"  # development | staging | production
    log_level: str = "INFO"  # DEBUG | INFO | WARNING | ERROR | CRITICAL

    # --- API (backend) -----------------------------------------------------
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    # --- Frontend / backend communication ---------------------------------
    # Native default; overridden to http://api:8000 inside Docker Compose.
    api_base_url: str = "http://localhost:8000"
    frontend_port: int = 8501

    # --- LLM provider (Milestone 3; OpenAI-compatible) ---------------------
    # Optional. Missing credentials disable generation while retrieval remains available.
    # The /ask route returns HTTP 503 when no LLM is configured.
    llm_provider: str = "openai"
    llm_model: str = "gpt-4o-mini"
    # Optional OpenAI-compatible base URL + key for LLM generation. Empty by default. Never logged.
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    # Legacy alias kept for backward compatibility (Milestone 1/2). ``llm_api_key`` is preferred;
    # the factory falls back to ``openai_api_key`` if ``llm_api_key`` is empty. Never logged.
    openai_api_key: str | None = None
    # Request timeout (seconds) for LLM calls.
    llm_timeout: float = 30.0
    # Maximum output tokens for a generated answer (prevents unbounded generation).
    llm_max_tokens: int = 1024
    # Sampling temperature for generation (low for grounded answers).
    llm_temperature: float = 0.2
    # Bounded retries for transient LLM failures (429 / 5xx). No retry for other 4xx.
    llm_max_retries: int = 3
    # Base delay (seconds) for exponential backoff between LLM retries.
    llm_retry_backoff_base: float = 1.0
    # Maximum delay (seconds) between LLM retries.
    llm_retry_backoff_max: float = 8.0
    # Maximum total wall-clock duration (seconds) for all LLM attempts combined.
    llm_retry_max_total_seconds: float = 60.0

    # --- Embedding provider (Milestone 3; OpenAI-compatible) ---------------
    # Configured but NOT required to start. A missing/empty provider means the system runs in
    # lexical-only mode; it must never block upload, chunking, lexical indexing, or search.
    # The factory requires both a base URL and a key to enable the adapter.
    embedding_provider: str = "openai"
    embedding_model: str = "text-embedding-3-small"
    # Optional OpenAI-compatible base URL + key for embeddings. Empty by default. Never logged.
    embedding_base_url: str | None = None
    embedding_api_key: str | None = None
    # Request timeout (seconds) for embedding calls.
    embedding_timeout: float = 30.0
    # Number of texts per embedding request (the provider batches internally up to this size).
    embedding_batch_size: int = 64
    # Bounded retries for transient embedding failures (429 / 5xx). No retry for other 4xx.
    embedding_max_retries: int = 3
    # Base delay (seconds) for exponential backoff between embedding retries.
    embedding_retry_backoff_base: float = 1.0
    # Maximum delay (seconds) between embedding retries.
    embedding_retry_backoff_max: float = 8.0
    # Maximum total wall-clock duration (seconds) for all embedding attempts combined.
    embedding_retry_max_total_seconds: float = 60.0
    # Optional expected output dimension. When set, vectors are validated against it before the
    # first write (ADR 0009). When None, the dimension is learned from the first embedding call.
    embedding_dimension: int | None = None

    # --- Vector storage (Milestone 2): embedded ChromaDB ------------------
    # Persistent local directory for the embedded ChromaDB client. Relative path, runtime data
    # only (git-ignored), volume-backed at /app/.data/vector-store inside Docker. No external
    # service is required. See docs/architecture/overview.md and ADR 0007.
    vector_store_path: str = ".data/vector-store"
    # Name of the Chroma collection that holds document chunks.
    chroma_collection: str = "documents"
    # Distance function for vector similarity. cosine is the default for text embeddings.
    chroma_distance_fn: str = "cosine"

    # --- Retrieval (Milestone 2) ------------------------------------------
    # Retrieval mode: "lexical" (BM25 only — always available, no embeddings needed),
    # "vector" (Chroma similarity only — requires embeddings to be present), or
    # "hybrid" (BM25 + vector fused with Reciprocal Rank Fusion). The app must start and serve
    # lexical search even when no embedding provider is configured.
    retrieval_mode: str = "lexical"  # lexical | vector | hybrid
    # Reciprocal Rank Fusion constant (standard default 60). Only used in hybrid mode.
    rrf_k: int = 60
    # Number of candidates each retriever returns before fusion/reranking.
    retrieval_top_k: int = 10
    # Optional reranking of the fused candidate list. Disabled by default; enabled only when a
    # reranker is configured. Must not require a real model in Milestone 2.
    rerank_enabled: bool = False
    # Optional OpenAI-compatible reranker endpoint + key + model. Empty by default (no reranker).
    # Never logged. When ``rerank_enabled`` is true but no key is set, the retriever uses the
    # identity function (no reranking) rather than failing.
    reranker_base_url: str | None = None
    reranker_api_key: str | None = None
    reranker_model: str | None = None
    reranker_timeout: float = 15.0
    # Number of candidates passed to the reranker (before the final top-k is applied).
    reranker_top_k: int = 20
    # Chunking parameters for structure-aware chunking (used by Agent 2's chunker).
    chunk_size_tokens: int = 400  # target tokens per chunk (approximate; Agent 2 may refine)
    chunk_overlap_tokens: int = 60  # overlap between consecutive chunks

    # --- RAG pipeline (Milestone 3) ----------------------------------------
    # Context selection and generation limits for grounded answer generation. The system abstains
    # (answer: null) when no relevant context is found. These are safe defaults; no credentials
    # required. See ADR 0011.
    # Maximum number of retrieved chunks included in the generation context.
    rag_context_max_chunks: int = 5
    # Approximate token budget for the assembled context (lowest-ranked chunks dropped first).
    rag_context_max_tokens: int = 3000
    # Maximum tokens for a generated answer (passed to the LLM as max_tokens).
    rag_max_answer_tokens: int = 1024
    # Maximum length (characters) of a question accepted by /ask.
    rag_max_question_chars: int = 2000

    # --- Document storage (Milestone 1) -----------------------------------
    # Local development persistence for uploaded documents and their metadata.
    # Relative path, runtime data only (git-ignored). Never committed.
    documents_dir: str = ".data/documents"
    # Maximum accepted upload size in bytes (default 25 MiB). Enforced before processing.
    max_upload_bytes: int = 25 * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    """Return a cached :class:`Settings` instance."""
    return Settings()
