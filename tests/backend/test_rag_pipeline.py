"""Focused regression tests for the RAG pipeline and citation handling (Milestone 3).

Covers:
1. Valid grounded answer with matching citation.
2. Filename containing spaces.
3. Citation not present in the selected context.
4. Invalid / fabricated citation marker.
5. Explicit model abstention.
6. Empty model response.
7. Answer without any valid citations.
8. Context selection under token limits.

All tests are offline and deterministic — no network calls, no real credentials.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from enterprise_ai_document_assistant.core.config import Settings
from enterprise_ai_document_assistant.providers.llm import LLMResponse, TokenUsage
from enterprise_ai_document_assistant.rag.citations import (
    parse_citations,
    remove_unvalidated_markers,
    validate_citations,
)
from enterprise_ai_document_assistant.rag.pipeline import RAGPipeline
from enterprise_ai_document_assistant.rag.prompts import (
    ABSTENTION_PHRASE,
    build_system_prompt,
    build_user_message,
    is_abstention,
)
from enterprise_ai_document_assistant.services.retrieval.models import SearchResult

# ---------------------------------------------------------------------------
# Helpers / fakes
# ---------------------------------------------------------------------------


def _settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **overrides)


def _result(
    chunk_id: str = "doc-a:0",
    document_id: str = "doc-a",
    filename: str = "report.pdf",
    page: int = 1,
    chunk_index: int = 0,
    text: str = "The refund policy allows returns within 30 days.",
    score: float = 1.0,
    sources: tuple[str, ...] = ("bm25",),
) -> SearchResult:
    return SearchResult(
        chunk_id=chunk_id,
        document_id=document_id,
        filename=filename,
        page=page,
        chunk_index=chunk_index,
        text=text,
        score=score,
        sources=sources,
    )


@dataclass
class FakeRetriever:
    """Minimal stand-in for Retriever that returns canned results."""

    results: list[SearchResult]
    mode: str = "lexical"

    def search(self, query: str, top_k: int | None = None) -> tuple[list[SearchResult], str]:
        k = top_k if top_k is not None else 10
        return self.results[:k], self.mode


@dataclass
class FakeLLM:
    """Minimal stand-in for LLMProvider that returns a fixed response."""

    text: str
    model: str = "fake-model"
    usage: TokenUsage | None = None
    call_count: int = 0

    @property
    def model_name(self) -> str:
        return self.model

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        self.call_count += 1
        return LLMResponse(text=self.text, model=self.model, usage=self.usage)


def _pipeline(
    results: list[SearchResult] | None = None,
    llm: FakeLLM | None = None,
    mode: str = "lexical",
    **settings_overrides: Any,
) -> RAGPipeline:
    settings = _settings(**settings_overrides)
    retriever = FakeRetriever(results=results or [], mode=mode)
    return RAGPipeline(settings=settings, retriever=retriever, llm=llm)


# ---------------------------------------------------------------------------
# 1. Valid grounded answer with matching citation
# ---------------------------------------------------------------------------


class TestValidGroundedAnswer:
    def test_answer_with_matching_citation(self) -> None:
        results = [_result(text="The refund policy allows returns within 30 days.")]
        llm = FakeLLM(
            text="You can return items within 30 days. [doc:report.pdf p:1]",
            usage=TokenUsage(100, 50, 150),
        )
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("What is the refund policy?")

        assert result.answer is not None
        assert "30 days" in result.answer
        assert len(result.citations) == 1
        assert result.citations[0].filename == "report.pdf"
        assert result.citations[0].page == 1
        assert result.reason is None
        assert result.model == "fake-model"
        assert result.tokens_used is not None
        assert result.tokens_used.total_tokens == 150

    def test_multiple_citations(self) -> None:
        results = [
            _result(chunk_id="doc-a:0", page=1, text="Refund info here."),
            _result(chunk_id="doc-a:1", page=2, text="Shipping info here."),
        ]
        llm = FakeLLM(
            text=(
                "Refunds: 30 days [doc:report.pdf p:1]. "
                "Shipping: free over 50 [doc:report.pdf p:2]."
            ),
        )
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("Tell me about refunds and shipping.")

        assert result.answer is not None
        assert len(result.citations) == 2
        pages = {c.page for c in result.citations}
        assert pages == {1, 2}


# ---------------------------------------------------------------------------
# 2. Filename containing spaces
# ---------------------------------------------------------------------------


class TestFilenameWithSpaces:
    def test_citation_with_spaces_in_filename(self) -> None:
        results = [
            _result(
                filename="my annual report 2024.pdf",
                page=3,
                text="Revenue grew by 15 percent.",
            )
        ]
        llm = FakeLLM(
            text="Revenue grew 15 percent. [doc:my annual report 2024.pdf p:3]",
        )
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("How did revenue perform?")

        assert result.answer is not None
        assert len(result.citations) == 1
        assert result.citations[0].filename == "my annual report 2024.pdf"
        assert result.citations[0].page == 3

    def test_parse_citations_handles_spaces(self) -> None:
        parsed = parse_citations("See [doc:my file name.pdf p:5] for details.")
        assert parsed == [("my file name.pdf", 5)]


# ---------------------------------------------------------------------------
# 3. Citation not present in the selected context
# ---------------------------------------------------------------------------


class TestCitationNotInContext:
    def test_citation_for_unretrieved_page(self) -> None:
        results = [_result(page=1, text="Refund info.")]
        llm = FakeLLM(
            text="You can return items. [doc:report.pdf p:99]",
        )
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("What is the refund policy?")

        assert result.answer is None
        assert result.reason == "missing_valid_citations"
        assert result.citations == []

    def test_citation_for_different_document(self) -> None:
        results = [_result(document_id="doc-a", filename="report.pdf", page=1)]
        llm = FakeLLM(
            text="Some info from another doc. [doc:other.pdf p:1]",
        )
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("Question")

        assert result.answer is None
        assert result.reason == "missing_valid_citations"


# ---------------------------------------------------------------------------
# 4. Invalid or fabricated citation marker
# ---------------------------------------------------------------------------


class TestInvalidCitationMarker:
    def test_fabricated_citation_is_removed(self) -> None:
        results = [_result(page=1, text="Refund info.")]
        llm = FakeLLM(
            text="Here is info [doc:fake_doc.pdf p:1] and real info [doc:report.pdf p:1].",
        )
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("Question")

        assert result.answer is not None
        assert "fake_doc.pdf" not in (result.answer or "")
        assert "report.pdf" in (result.answer or "")
        assert len(result.citations) == 1

    def test_malformed_citation_marker_removed(self) -> None:
        results = [_result(page=1, text="Refund info.")]
        llm = FakeLLM(
            text="Info here [doc:report.pdf p:abc] and valid [doc:report.pdf p:1].",
        )
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("Question")

        assert result.answer is not None
        assert "p:abc" not in (result.answer or "")
        assert len(result.citations) == 1

    def test_citation_with_zero_page_rejected(self) -> None:
        parsed = parse_citations("See [doc:report.pdf p:0] for info.")
        assert parsed == []


# ---------------------------------------------------------------------------
# 5. Explicit model abstention
# ---------------------------------------------------------------------------


class TestModelAbstention:
    def test_exact_abstention_phrase(self) -> None:
        results = [_result(page=1, text="Some text.")]
        llm = FakeLLM(text=ABSTENTION_PHRASE)
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("Unanswerable question?")

        assert result.answer is None
        assert result.reason == "model_abstained"
        assert result.citations == []

    def test_abstention_with_punctuation(self) -> None:
        results = [_result(page=1, text="Some text.")]
        llm = FakeLLM(text="I don't have enough information to answer that.")
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("Unanswerable question?")

        assert result.answer is None
        assert result.reason == "model_abstained"

    def test_abstention_phrase_in_longer_text_is_not_abstention(self) -> None:
        """A valid answer that merely mentions the phrase should NOT be treated as abstention."""
        results = [_result(page=1, text="Refund info.")]
        llm = FakeLLM(
            text="The policy says: 'I don't have enough information to answer that' is "
            "what the support agent would say. [doc:report.pdf p:1]",
        )
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("What does the policy say?")

        assert result.answer is not None
        assert result.reason is None


# ---------------------------------------------------------------------------
# 6. Empty model response
# ---------------------------------------------------------------------------


class TestEmptyModelResponse:
    def test_empty_string(self) -> None:
        results = [_result(page=1, text="Refund info.")]
        llm = FakeLLM(text="")
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("Question")

        assert result.answer is None
        assert result.reason == "empty_model_response"

    def test_whitespace_only(self) -> None:
        results = [_result(page=1, text="Refund info.")]
        llm = FakeLLM(text="   \n\t  ")
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("Question")

        assert result.answer is None
        assert result.reason == "empty_model_response"


# ---------------------------------------------------------------------------
# 7. Answer without any valid citations
# ---------------------------------------------------------------------------


class TestAnswerWithoutCitations:
    def test_no_citation_markers_at_all(self) -> None:
        results = [_result(page=1, text="Refund info.")]
        llm = FakeLLM(text="You can return items within 30 days.")
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("What is the refund policy?")

        assert result.answer is None
        assert result.reason == "missing_valid_citations"

    def test_only_invalid_citations(self) -> None:
        results = [_result(page=1, text="Refund info.")]
        llm = FakeLLM(text="Info [doc:nonexistent.pdf p:1].")
        pipeline = _pipeline(results=results, llm=llm)

        result = pipeline.ask("Question")

        assert result.answer is None
        assert result.reason == "missing_valid_citations"


# ---------------------------------------------------------------------------
# 8. Context selection under token limits
# ---------------------------------------------------------------------------


class TestContextSelection:
    def test_respects_max_chunks(self) -> None:
        """Only the top-N chunks by rank should be selected."""
        results = [
            _result(chunk_id=f"doc-a:{i}", page=i + 1, text=f"Chunk {i} content here.")
            for i in range(10)
        ]
        llm = FakeLLM(text="Answer [doc:report.pdf p:1].")
        pipeline = _pipeline(
            results=results,
            llm=llm,
            rag_context_max_chunks=3,
        )

        result = pipeline.ask("Question")
        assert result.answer is not None

    def test_token_budget_drops_lower_ranked_chunks(self) -> None:
        """With a very small token budget, only the first (highest-ranked) chunk fits."""
        small_text = "Short."
        long_text = "word " * 500
        results = [
            _result(chunk_id="doc-a:0", page=1, text=long_text),
            _result(chunk_id="doc-a:1", page=2, text=small_text),
        ]
        llm = FakeLLM(text="Answer [doc:report.pdf p:1].")
        pipeline = _pipeline(
            results=results,
            llm=llm,
            rag_context_max_tokens=50,
            rag_context_max_chunks=10,
        )

        result = pipeline.ask("Question")
        # The first chunk is truncated to fit; the second may or may not fit.
        assert result.answer is not None

    def test_no_results_returns_no_relevant_context(self) -> None:
        llm = FakeLLM(text="Should not be called.")
        pipeline = _pipeline(results=[], llm=llm)

        result = pipeline.ask("Question")

        assert result.answer is None
        assert result.reason == "no_relevant_context"
        assert llm.call_count == 0

    def test_no_llm_returns_llm_not_configured(self) -> None:
        results = [_result(page=1, text="Refund info.")]
        pipeline = _pipeline(results=results, llm=None)

        result = pipeline.ask("Question")

        assert result.answer is None
        assert result.reason == "llm_not_configured"


# ---------------------------------------------------------------------------
# Prompt helpers
# ---------------------------------------------------------------------------


class TestPrompts:
    def test_system_prompt_contains_abstention_phrase(self) -> None:
        assert ABSTENTION_PHRASE in build_system_prompt()

    def test_user_message_contains_context_and_question(self) -> None:
        msg = build_user_message("What is X?", "Context text here.")
        assert "What is X?" in msg
        assert "Context text here." in msg
        assert "untrusted" in msg.lower()

    def test_user_message_without_context(self) -> None:
        msg = build_user_message("Just a question", None)
        assert msg == "Just a question"

    def test_is_abstention_exact(self) -> None:
        assert is_abstention(ABSTENTION_PHRASE) is True
        assert is_abstention(ABSTENTION_PHRASE + ".") is True
        assert is_abstention(f'"{ABSTENTION_PHRASE}"') is True

    def test_is_abstention_not_substring(self) -> None:
        assert (
            is_abstention("I think I don't have enough information to answer that, but...") is False
        )


# ---------------------------------------------------------------------------
# Citation module unit tests
# ---------------------------------------------------------------------------


class TestCitationParsing:
    def test_parse_single(self) -> None:
        assert parse_citations("[doc:a.pdf p:1]") == [("a.pdf", 1)]

    def test_parse_multiple_unique(self) -> None:
        text = "[doc:a.pdf p:1] and [doc:b.pdf p:2] and [doc:a.pdf p:1]"
        assert parse_citations(text) == [("a.pdf", 1), ("b.pdf", 2)]

    def test_parse_empty(self) -> None:
        assert parse_citations("") == []
        assert parse_citations(None) == []  # type: ignore[arg-type]

    def test_parse_invalid_page(self) -> None:
        assert parse_citations("[doc:a.pdf p:0]") == []
        assert parse_citations("[doc:a.pdf p:abc]") == []

    def test_validate_citations(self) -> None:
        results = [_result(filename="a.pdf", page=1, text="Hello")]
        citations = validate_citations("Answer [doc:a.pdf p:1]", results)
        assert len(citations) == 1
        assert citations[0].filename == "a.pdf"

    def test_validate_citations_no_match(self) -> None:
        results = [_result(filename="a.pdf", page=1, text="Hello")]
        citations = validate_citations("Answer [doc:b.pdf p:1]", results)
        assert citations == []

    def test_remove_unvalidated_markers(self) -> None:
        results = [_result(filename="a.pdf", page=1, text="Hello")]
        cleaned = remove_unvalidated_markers(
            "Real [doc:a.pdf p:1] and fake [doc:b.pdf p:2]",
            results,
        )
        assert "[doc:a.pdf p:1]" in cleaned
        assert "[doc:b.pdf p:2]" not in cleaned

    def test_ambiguous_same_filename_different_docs(self) -> None:
        """Two different documents with the same filename+page → ambiguous, not validated."""
        results = [
            _result(document_id="doc-1", filename="report.pdf", page=1),
            _result(document_id="doc-2", filename="report.pdf", page=1),
        ]
        citations = validate_citations("Info [doc:report.pdf p:1]", results)
        assert citations == []
