# ADR 0010 — Provider abstraction design for embeddings, LLM, and reranking

## Status
Accepted (Milestone 3)

## Context
Milestone 3 introduces remote model integration: embedding generation, LLM-based answer generation,
and optional reranking. The system must:
- Support any OpenAI-compatible inference endpoint (base URL + API key + model name).
- Work in lexical-only mode with **no** provider configured (no API key, no network call).
- Never hardcode company-specific endpoints or model names.
- Never log API keys or full document contents.
- Handle provider failures gracefully (timeouts, rate limits, 4xx/5xx).
- Be testable offline with deterministic mocks.

## Decision
Define three **Protocol** interfaces in `providers/` (Agent 2 implements concrete classes):

### EmbeddingProvider

```python
class EmbeddingProvider(Protocol):
    """Maps text to fixed-dimension vectors via a remote API."""

    @property
    def model_name(self) -> str:
        """The model identifier (e.g. 'text-embedding-3-small')."""
        ...

    @property
    def dimension(self) -> int:
        """The output vector dimension (e.g. 1536). Must be known before the first call."""
        ...

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of texts. Returns one vector per input text, in order.

        Raises:
            EmbeddingProviderError: on network failure, timeout, rate limit, or 4xx/5xx.
        """
        ...
```

- `dimension` is a **property** (not a method) so the `VectorStore` can validate before the first
  write without making a network call. The concrete implementation reads it from the provider's
  model metadata or a configured value.
- `embed` is batch-oriented: the caller groups texts into batches of `embedding_batch_size`
  (config) and calls `embed` per batch.
- The concrete `OpenAICompatibleEmbeddingProvider` uses `httpx` (already a runtime dependency) to
  call `{base_url}/embeddings` with the OpenAI-compatible request format. No `openai` SDK.

### LLMProvider

```python
class LLMProvider(Protocol):
    """Generates text via a remote chat-completion API."""

    @property
    def model_name(self) -> str:
        """The model identifier (e.g. 'gpt-4o-mini')."""
        ...

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        """Generate a completion. Returns an LLMResponse with text + usage.

        Raises:
            LLMProviderError: on network failure, timeout, rate limit, or 4xx/5xx.
        """
        ...

    def stream(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> Iterator[str]:
        """Stream a completion token-by-token. (Future; not required in Milestone 3.)"""
        ...
```

```python
@dataclass(frozen=True)
class LLMResponse:
    text: str
    model: str
    usage: TokenUsage | None  # prompt_tokens, completion_tokens, total_tokens (if available)
```

- `messages` follows the OpenAI chat format: `[{"role": "system", "content": ...}, {"role":
  "user", "content": ...}]`.
- `stream` is defined in the interface but is **not required** for Milestone 3 implementation; the
  concrete class may raise `NotImplementedError` until streaming is added.
- The concrete `OpenAICompatibleLLMProvider` uses `httpx` to call `{base_url}/chat/completions`.

### Reranker (optional)

```python
class Reranker(Protocol):
    """Reorders retrieval results for a query. Optional; disabled by default."""

    def rerank(self, query: str, results: list[SearchResult]) -> list[SearchResult]:
        """Return the results reordered by relevance. Must not raise on provider failure —
        return the input unchanged (graceful fallback)."""
        ...
```

- The reranker is **optional**: `rerank_enabled` defaults to `false`. When disabled, the
  `Retriever` uses the identity function (existing behaviour).
- When enabled and the provider is unreachable, the reranker returns the input unchanged (logs a
  warning) rather than raising. This ensures a reranker failure never breaks search.

### Provider factory and activation

A `ProviderFactory` (Agent 2) reads `Settings` and returns:
- `EmbeddingProvider | None` — `None` if `embedding_api_key` is empty (lexical-only mode).
- `LLMProvider | None` — `None` if `llm_api_key` is empty (no generation).
- `Reranker | None` — `None` if `rerank_enabled` is `false` or no reranker key is configured.

The factory is the **only** place that constructs concrete providers. The rest of the codebase
depends on the Protocols, not the concrete classes. This makes offline testing trivial: tests inject
deterministic mock providers.

### Error model

```python
class ProviderError(Exception):
    """Base class for all provider errors."""


class EmbeddingProviderError(ProviderError): ...


class LLMProviderError(ProviderError): ...


class RerankerError(ProviderError): ...
```

- Provider errors carry a `status_code` (if HTTP) and a short, safe `detail` (never the API key or
  full request body).
- The RAG pipeline catches `ProviderError` and maps it to a structured API error response (not a
  500 crash).

## Consequences
- **Positive:** the application depends on Protocols, not vendor SDKs. Swapping providers is a
  config change, not a code change.
- **Positive:** offline testing is straightforward — inject a mock `EmbeddingProvider` that returns
  hash-based vectors, a mock `LLMProvider` that returns a fixed string.
- **Positive:** no new heavy dependencies. `httpx` (already present) handles all HTTP.
- **Negative:** the OpenAI-compatible request/response format is a convention, not a standard. If
  a provider deviates, the concrete class must adapt. This is acceptable for the "OpenAI-compatible"
  scope.
- **Negative:** `dimension` must be known before the first embedding call. For most OpenAI-compatible
  providers this is documented per model. If a provider does not expose its dimension, the concrete
  implementation can make a single probe call (embed one short string) to determine it, caching the
  result.

## Implementation notes for Agent 2
- Create `providers/embedding.py`, `providers/llm.py`, `providers/reranker.py`,
  `providers/errors.py`, `providers/factory.py`.
- The concrete OpenAI-compatible classes use `httpx.Client` with the configured `base_url`,
  `api_key` (as `Authorization: Bearer` header), `timeout`, and `max_retries`.
- Retry strategy: exponential backoff (base 1s, max 3 retries) for 429 and 5xx; no retry for 4xx
  (except 429).
- The `ProviderFactory` is called once at startup (in the API dependency wiring) and the resulting
  providers are injected into `IndexService` and the RAG pipeline.
