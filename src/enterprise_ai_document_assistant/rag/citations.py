"""Parse and resolve document citations against evidence shown to the LLM.

Citations attest that a referenced document/page was present in the supplied
context, not that every sentence in the answer is factually supported.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from enterprise_ai_document_assistant.services.retrieval.models import (
    Citation,
    SearchResult,
    citation_from_result,
)

# Filenames may contain spaces and Unicode.
# Keep markers compatible with the existing API contract.
_CITATION_RE = re.compile(r"\[doc:(?P<filename>[^\]\r\n]+?)\s+p:(?P<page>[1-9]\d{0,8})\]")

# Detect malformed citation-looking tokens as well.
_CANDIDATE_RE = re.compile(r"\[doc:[^\]\r\n]{0,512}\]")


def parse_citations(text: str) -> list[tuple[str, int]]:
    """Extract unique (filename, page) markers in their original order."""
    if not isinstance(text, str) or not text:
        return []

    parsed: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()

    for match in _CITATION_RE.finditer(text):
        filename = match.group("filename").strip()

        if not filename:
            continue

        key = (filename, int(match.group("page")))

        if key not in seen:
            parsed.append(key)
            seen.add(key)

    return parsed


def _citation_lookup(
    retrieved: Sequence[SearchResult],
) -> dict[tuple[str, int], SearchResult | None]:
    """Map source markers to evidence.

    Multiple chunks from the same document/page are acceptable.

    Identical filename/page combinations belonging to different document IDs
    are ambiguous and cannot be safely resolved using the legacy marker format.
    """
    lookup: dict[tuple[str, int], SearchResult | None] = {}

    for result in retrieved:
        key = (result.filename, result.page)

        if key not in lookup:
            lookup[key] = result
        else:
            previous = lookup[key]

            if previous is not None and previous.document_id != result.document_id:
                lookup[key] = None

    return lookup


def validate_citations(
    answer: str,
    retrieved: Sequence[SearchResult],
) -> list[Citation]:
    """Validate citation markers against the actual context.

    IMPORTANT:
    The caller must pass the chunks selected for the LLM context,
    not every candidate retrieved from the database.

    Matching a source establishes that it was available as evidence;
    it does not prove that every claim is supported.
    """
    if not retrieved:
        return []

    lookup = _citation_lookup(retrieved)
    citations: list[Citation] = []

    for key in parse_citations(answer):
        match = lookup.get(key)

        if match is not None:
            citations.append(citation_from_result(match))

    return citations


def remove_unvalidated_markers(
    answer: str,
    retrieved: Sequence[SearchResult],
) -> str:
    """Remove unsupported or ambiguous citation markers from an answer.

    This prevents fabricated [doc:...] markers from remaining visible
    even when they were excluded from the structured citations array.
    """
    lookup = _citation_lookup(retrieved)

    def replace(match: re.Match[str]) -> str:
        exact = _CITATION_RE.fullmatch(match.group(0))

        if exact is None:
            return ""

        key = (
            exact.group("filename").strip(),
            int(exact.group("page")),
        )

        if lookup.get(key) is not None:
            return match.group(0)

        return ""

    cleaned = _CANDIDATE_RE.sub(replace, answer)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)

    return cleaned.strip()
