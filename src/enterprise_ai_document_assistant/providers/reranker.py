"""Optional reranker (Milestone 3).

Implements the :class:`Reranker` Protocol from ADR 0010. Reranking is **optional** and disabled by
default (``rerank_enabled`` is ``False``). When disabled, the :class:`Retriever` uses the identity
function (existing behaviour).

Two implementations are provided:

- :class:`NoOpReranker` — the default. Returns the input unchanged. Used when reranking is disabled
  or when no reranker endpoint is configured. It never fails.
- :class:`OpenAICompatibleReranker` — an optional remote reranker. The contract does **not** define
  a concrete remote reranker API, so this implementation follows a conservative, self-contained
  design: it sends the query + candidate passages to an OpenAI-compatible chat endpoint and asks the
  model to return the candidate indices in relevance order. **Any** failure (network, timeout, 4xx,
  5xx, malformed response) is caught and the input is returned unchanged (graceful fallback, per the
  Protocol contract). It never fabricates relevance scores — it only reorders.

Both satisfy the ``Reranker`` Protocol: ``rerank(query, results) -> list[SearchResult]``.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from enterprise_ai_document_assistant.providers.errors import RerankerError
from enterprise_ai_document_assistant.services.retrieval.models import SearchResult

logger = logging.getLogger(__name__)


class NoOpReranker:
    """Identity reranker: returns the input unchanged. Never fails.

    This is the default when reranking is disabled or no reranker is configured. It satisfies the
    ``Reranker`` Protocol and guarantees a reranker failure can never break search.
    """

    @property
    def model_name(self) -> str | None:
        return None

    def rerank(self, query: str, results: list[SearchResult]) -> list[SearchResult]:
        """Return the input unchanged (identity)."""
        del query  # unused; kept for the Protocol signature
        return list(results)


class OpenAICompatibleReranker:
    """Optional remote reranker via an OpenAI-compatible chat endpoint.

    Sends the query and the candidate passages to the model and asks it to return the candidate
    indices in relevance order. Any failure is caught and the input is returned unchanged (graceful
    fallback). It never fabricates relevance scores — it only reorders the candidates.

    The ``httpx.Client`` is injectable (``client`` parameter) for offline, deterministic tests.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout: float = 15.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not base_url:
            raise ValueError("base_url is required for a reranker")
        if not api_key:
            raise ValueError("api_key is required for a reranker")
        if not model:
            raise ValueError("model is required for a reranker")
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._timeout = timeout
        self._client = client

    @property
    def model_name(self) -> str | None:
        return self._model

    def _get_client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                base_url=self._base_url,
                timeout=httpx.Timeout(self._timeout),
                headers={"Authorization": f"Bearer {self._api_key}"},
            )
        return self._client

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def rerank(self, query: str, results: list[SearchResult]) -> list[SearchResult]:
        """Reorder ``results`` by relevance to ``query``.

        On any failure (network, timeout, 4xx/5xx, malformed response), returns ``results``
        unchanged (graceful fallback). Never raises.
        """
        if len(results) <= 1:
            return list(results)
        try:
            order = self._request_order(query, results)
        except Exception as exc:
            logger.warning("Reranker failed; returning results unchanged: %s", exc)
            return list(results)
        if order is None:
            return list(results)
        reordered: list[SearchResult] = []
        for idx in order:
            if 0 <= idx < len(results) and results[idx] not in reordered:
                reordered.append(results[idx])
        # Append any candidates the model omitted (defensive; preserves completeness).
        for r in results:
            if r not in reordered:
                reordered.append(r)
        return reordered

    def _request_order(self, query: str, results: list[SearchResult]) -> list[int] | None:
        """Ask the model for the candidate indices in relevance order.

        Returns a list of indices (0-based) or ``None`` if the response is unusable.
        """
        numbered = "\n".join(f"[{i}] {r.text[:300]}" for i, r in enumerate(results))
        system = (
            "You are a search reranker. Given a query and a numbered list of candidate passages, "
            "return the indices in order of relevance (most relevant first). Respond with ONLY a "
            "JSON array of integers, e.g. [2, 0, 1]. Do not include any other text."
        )
        user = f"Query: {query}\n\nCandidates:\n{numbered}"
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.0,
        }
        response = self._get_client().post("/chat/completions", json=payload)
        if response.status_code >= 400:
            raise RerankerError(
                f"Reranker provider error (HTTP {response.status_code}).",
                status_code=response.status_code,
            )
        data = response.json()
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            return None
        content = choices[0].get("message", {}).get("content")
        if not isinstance(content, str):
            return None
        return self._parse_order(content, len(results))

    @staticmethod
    def _parse_order(content: str, n: int) -> list[int] | None:
        """Extract a JSON array of indices from the model output; validate against ``n``."""
        match = re.search(r"\[[^\]]*\]", content)
        if not match:
            return None
        try:
            arr = json.loads(match.group(0))
        except (json.JSONDecodeError, ValueError):
            return None
        if not isinstance(arr, list):
            return None
        order: list[int] = []
        for value in arr:
            if isinstance(value, bool) or not isinstance(value, int):
                continue
            if 0 <= value < n and value not in order:
                order.append(value)
        return order or None
