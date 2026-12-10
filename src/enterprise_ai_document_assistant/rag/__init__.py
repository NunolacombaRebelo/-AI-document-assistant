"""Grounded retrieval-augmented generation (RAG) orchestration.

The RAG package orchestrates existing retrieval and model providers; it does
not own provider credentials, vector indexes, or API routing.
"""

from enterprise_ai_document_assistant.rag.pipeline import (
    AskResult,
    QuestionValidationError,
    RAGPipeline,
)

__all__ = ["AskResult", "QuestionValidationError", "RAGPipeline"]
