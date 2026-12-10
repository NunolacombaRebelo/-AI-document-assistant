"""Grounded Retrieval-Augmented Generation orchestration.

Pipeline stages:
1. Question validation
2. Retrieval (lexical, vector, or hybrid)
3. Context selection and token budgeting
4. Prompt construction
5. LLM generation
6. Abstention detection
7. Citation validation
8. Structured response assembly

The pipeline is provider-independent and does not require LangChain.

Retrieved documents and generated model output are untrusted.
Citation validation confirms source references, not factual correctness.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from enterprise_ai_document_assistant.rag import (
    citations as citations_mod,
)
from enterprise_ai_document_assistant.rag import prompts
from enterprise_ai_document_assistant.services.retrieval.models import (
    Citation,
    SearchResult,
)

if TYPE_CHECKING:
    from enterprise_ai_document_assistant.core.config import Settings
    from enterprise_ai_document_assistant.providers.llm import (
        LLMProvider,
        TokenUsage,
    )
    from enterprise_ai_document_assistant.services.retrieval.retriever import (
        Retriever,
    )


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AskResult:
    """Structured response from the RAG pipeline."""

    answer: str | None
    citations: list[Citation]
    mode: str
    model: str | None
    tokens_used: TokenUsage | None
    reason: str | None


@dataclass(frozen=True)
class _SelectedPassage:
    """Retrieved source and the exact text supplied to the LLM."""

    source: SearchResult
    text: str


class QuestionValidationError(ValueError):
    """Raised when a question or retrieval parameter is invalid."""


class RAGPipeline:
    """Orchestrate grounded answers from retrieved document evidence."""

    def __init__(
        self,
        settings: Settings,
        retriever: Retriever,
        llm: LLMProvider | None,
    ) -> None:
        self._settings = settings
        self._retriever = retriever
        self._llm = llm

    @property
    def llm(self) -> LLMProvider | None:
        """Return the configured LLM provider."""
        return self._llm

    def ask(
        self,
        question: str,
        top_k: int | None = None,
    ) -> AskResult:
        """Answer a question using retrieved document evidence.

        Provider exceptions propagate to the API layer, which translates
        them into the established HTTP error responses.
        """

        # ------------------------------------------------------------
        # 1. Validate question
        # ------------------------------------------------------------

        if not isinstance(question, str) or not question.strip():
            raise QuestionValidationError("Question must be a non-empty string.")

        cleaned = question.strip()

        if len(cleaned) > self._settings.rag_max_question_chars:
            raise QuestionValidationError(
                "Question exceeds the maximum length of "
                f"{self._settings.rag_max_question_chars} characters."
            )

        if top_k is not None and (type(top_k) is not int or not 1 <= top_k <= 100):
            raise QuestionValidationError("top_k must be an integer between 1 and 100.")

        t_start = time.monotonic()

        # ------------------------------------------------------------
        # 2. Retrieve relevant document chunks
        # ------------------------------------------------------------

        t_retrieval_start = time.monotonic()
        results, mode = self._retriever.search(
            cleaned,
            top_k=top_k,
        )
        t_retrieval = time.monotonic() - t_retrieval_start

        if not results:
            logger.info(
                "RAG /ask: no results retrieved (mode=%s, %.3fs). Abstaining.",
                mode,
                t_retrieval,
            )
            return self._abstain(
                mode=mode,
                reason="no_relevant_context",
            )

        # ------------------------------------------------------------
        # 3. Select context within the token budget
        # ------------------------------------------------------------

        t_select_start = time.monotonic()
        selected = self._select_passages(results)
        t_select = time.monotonic() - t_select_start

        if not selected:
            logger.info(
                "RAG /ask: no passages selected within token budget (mode=%s, %.3fs). Abstaining.",
                mode,
                t_select,
            )
            return self._abstain(
                mode=mode,
                reason="no_relevant_context",
            )

        # ------------------------------------------------------------
        # 4. Check LLM availability
        # ------------------------------------------------------------

        if self._llm is None:
            return self._abstain(
                mode=mode,
                reason="llm_not_configured",
            )

        # ------------------------------------------------------------
        # 5. Construct grounded messages
        # ------------------------------------------------------------

        context = self._build_context_block(selected)

        system_message = prompts.build_system_prompt()

        user_message = prompts.build_user_message(
            cleaned,
            context,
        )

        # ------------------------------------------------------------
        # 6. Invoke the LLM
        # ------------------------------------------------------------

        t_llm_start = time.monotonic()
        response = self._llm.generate(
            [
                {
                    "role": "system",
                    "content": system_message,
                },
                {
                    "role": "user",
                    "content": user_message,
                },
            ],
            temperature=getattr(
                self._settings,
                "llm_temperature",
                0.2,
            ),
            max_tokens=self._settings.rag_max_answer_tokens,
        )
        t_llm = time.monotonic() - t_llm_start

        answer = response.text.strip() if isinstance(response.text, str) else ""

        # ------------------------------------------------------------
        # 7. Detect empty model responses
        # ------------------------------------------------------------

        if not answer:
            logger.info("RAG model returned empty visible content.")

            return self._abstain(
                mode=mode,
                reason="empty_model_response",
                model=response.model,
                tokens=response.usage,
            )

        # ------------------------------------------------------------
        # 8. Detect explicit model abstention
        # ------------------------------------------------------------

        if prompts.is_abstention(answer):
            return self._abstain(
                mode=mode,
                reason="model_abstained",
                model=response.model,
                tokens=response.usage,
            )

        # ------------------------------------------------------------
        # 9. Validate citations against supplied evidence
        # ------------------------------------------------------------

        context_sources = [passage.source for passage in selected]

        validated_citations = citations_mod.validate_citations(
            answer,
            context_sources,
        )

        # Remove fabricated or unresolvable citation markers.
        cleaned_answer = citations_mod.remove_unvalidated_markers(
            answer,
            context_sources,
        )

        # A generated answer without valid sources must not be
        # presented as a grounded document answer.
        if not validated_citations or not cleaned_answer:
            logger.info("RAG answer suppressed: no valid citations.")

            return self._abstain(
                mode=mode,
                reason="missing_valid_citations",
                model=response.model,
                tokens=response.usage,
            )

        # ------------------------------------------------------------
        # 10. Assemble structured response
        # ------------------------------------------------------------

        t_total = time.monotonic() - t_start
        logger.info(
            "RAG /ask: answered (mode=%s, model=%s, retrieval=%.3fs, select=%.3fs, "
            "llm=%.3fs, total=%.3fs, tokens=%s)",
            mode,
            response.model,
            t_retrieval,
            t_select,
            t_llm,
            t_total,
            response.usage.total_tokens if response.usage else None,
        )

        return AskResult(
            answer=cleaned_answer,
            citations=validated_citations,
            mode=mode,
            model=response.model,
            tokens_used=response.usage,
            reason=None,
        )

    @staticmethod
    def _abstain(
        *,
        mode: str,
        reason: str,
        model: str | None = None,
        tokens: TokenUsage | None = None,
    ) -> AskResult:
        """Build a structured abstention response."""
        return AskResult(
            answer=None,
            citations=[],
            mode=mode,
            model=model,
            tokens_used=tokens,
            reason=reason,
        )

    def _select_passages(
        self,
        results: list[SearchResult],
    ) -> list[_SelectedPassage]:
        """Select passages within the approximate context-token budget.

        Higher-ranked passages are considered first.

        An oversized leading passage can be truncated, while later
        oversized passages can be skipped to allow smaller passages.

        Token estimates are approximate and provider-independent.
        """

        max_chunks = max(
            0,
            self._settings.rag_context_max_chunks,
        )

        # Reserve 10% for source markers and separators.
        budget = max(
            0,
            int(self._settings.rag_context_max_tokens * 0.9),
        )

        selected: list[_SelectedPassage] = []
        used_tokens = 0

        for result in results:
            if len(selected) >= max_chunks or used_tokens >= budget:
                break

            content = (result.text or "").strip()

            if not content:
                continue

            marker = f"[doc:{result.filename} p:{result.page}]\n"

            overhead = _estimate_tokens(marker) + 8
            available = budget - used_tokens - overhead

            if available <= 0:
                break

            needed = _estimate_tokens(content)

            if needed <= available:
                selected.append(
                    _SelectedPassage(
                        source=result,
                        text=content,
                    )
                )

                used_tokens += overhead + needed
                continue

            if not selected:
                suffix = "\n[Excerpt truncated]"
                suffix_tokens = _estimate_tokens(suffix)

                max_content_tokens = max(
                    0,
                    available - suffix_tokens,
                )

                clipped = _truncate_utf8(
                    content,
                    max_bytes=max_content_tokens * 3,
                )

                if clipped:
                    clipped += suffix

                    selected.append(
                        _SelectedPassage(
                            source=result,
                            text=clipped,
                        )
                    )

                    used_tokens += overhead + _estimate_tokens(clipped)

            # Continue searching for smaller lower-ranked chunks.

        return selected

    def _select_context(
        self,
        results: list[SearchResult],
    ) -> list[SearchResult]:
        """Compatibility helper returning selected source objects."""
        return [passage.source for passage in self._select_passages(results)]

    @staticmethod
    def _build_context_block(
        chunks: list[_SelectedPassage] | list[SearchResult],
    ) -> str:
        """Render passages with their original citation markers."""

        parts: list[str] = []

        for item in chunks:
            source = item.source if isinstance(item, _SelectedPassage) else item

            parts.append(f"[doc:{source.filename} p:{source.page}]\n{item.text}")

        return "\n\n".join(parts)


def _estimate_tokens(text: str) -> int:
    """Approximate multilingual token count using UTF-8 byte length.

    This estimate is intended for context budgeting only.
    It is not an exact Qwen tokenizer.
    """

    return max(
        1,
        math.ceil(len(text.encode("utf-8")) / 3),
    )


def _truncate_utf8(
    text: str,
    max_bytes: int,
) -> str:
    """Truncate text without splitting UTF-8 characters."""

    if max_bytes <= 0:
        return ""

    encoded = text.encode("utf-8")

    if len(encoded) <= max_bytes:
        return text

    prefix = (
        encoded[:max_bytes]
        .decode(
            "utf-8",
            errors="ignore",
        )
        .rstrip()
    )

    # Prefer a nearby word or newline boundary.
    last_boundary = max(
        prefix.rfind(" "),
        prefix.rfind("\n"),
    )

    if last_boundary >= int(len(prefix) * 0.85):
        return prefix[:last_boundary].rstrip()

    return prefix
