"""
Q&A Service — Semantic RAG and Grounded Codebase Question Answering.
Coordinates semantic retrieval, prompt synthesis, LLM grounding, citation formatting,
and Q&A session persistence.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional, Tuple
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.repositories.qa_repo import QARepository
from app.db.repositories.repository_repo import RepositoryRepository
from app.models.orm.citation import Citation
from app.models.orm.qa_session import QASession
from app.services.llm_client import LLMClient, LLMResponse
from app.services.retrieval_service import RetrievedChunk, retrieval_service

logger = logging.getLogger(__name__)

INSUFFICIENT_EVIDENCE_MESSAGE = (
    "Insufficient evidence in the indexed codebase to answer this question. "
    "No matching functions, classes, or documentation were found for your query. "
    "Please verify the repository has been indexed or refine your question with specific function names or keywords."
)


def format_citation_string(chunk: RetrievedChunk) -> str:
    """Formats citation string matching PRD specification: payment.py  calculate_total()  Lines 10-25."""
    fn_display = f"{chunk.function_name}()" if not chunk.class_name else f"{chunk.class_name}.{chunk.function_name}()"
    return f"{chunk.file_path}  {fn_display}  Lines {chunk.line_start}-{chunk.line_end}"


def build_grounded_rag_prompts(
    question: str,
    repo_name: str,
    chunks: List[RetrievedChunk],
) -> Tuple[str, str]:
    """
    Constructs strict RAG system prompt and context-injected user prompt.
    Enforces hallucination guardrails and evidence-only answers.
    """
    system_prompt = (
        "You are an expert technical API and codebase documentation assistant. "
        "Your task is to answer user questions about the codebase strictly and exclusively "
        "using the retrieved code chunks, AST facts, and documentation provided below.\n\n"
        "STRICT GROUNDING RULES:\n"
        "1. Answer ONLY using the retrieved evidence. Do NOT assume, extrapolate, or invent parameters, functions, files, or behaviors.\n"
        "2. Never claim a function, class, file, or parameter exists unless it is present in the evidence.\n"
        "3. If the retrieved evidence does not contain enough information to answer the question, explicitly state: "
        f"'{INSUFFICIENT_EVIDENCE_MESSAGE}'\n"
        "4. Distinguish direct source code evidence from interpretation.\n"
        "5. For every factual claim, cite the relevant file and function.\n"
        "6. Do not mention other repositories."
    )

    context_blocks = []
    for idx, c in enumerate(chunks, 1):
        fn_title = f"{c.class_name}.{c.function_name}" if c.class_name else c.function_name
        block = (
            f"--- [Evidence #{idx}] ---\n"
            f"Function: {fn_title}\n"
            f"Location: {c.file_path} (Lines {c.line_start} to {c.line_end})\n"
            f"Return Type: {c.return_type}\n"
            f"Content:\n{c.document_text}\n"
        )
        context_blocks.append(block)

    joined_context = "\n\n".join(context_blocks)
    user_prompt = (
        f"Repository: {repo_name}\n\n"
        f"Retrieved Codebase Evidence:\n{joined_context}\n\n"
        f"User Question: {question}\n\n"
        "Please provide a clear, accurate, evidence-grounded answer based strictly on the retrieved source facts above."
    )
    return system_prompt, user_prompt


class QAService:
    """
    Core RAG question answering service.
    Orchestrates vector retrieval, LLM grounded answer generation, and database session tracking.
    """

    def __init__(
        self,
        retriever=None,
        llm_client: Optional[LLMClient] = None,
    ):
        self.retriever = retriever or retrieval_service
        self.llm_client = llm_client

    def _get_llm_client(self) -> LLMClient:
        if self.llm_client is None:
            self.llm_client = LLMClient()
        return self.llm_client

    async def answer_question(
        self,
        repository_id: str,
        question: str,
        db: AsyncSession,
        user_id: Optional[str] = None,
        top_k: int = 5,
        file_filter: Optional[str] = None,
        function_filter: Optional[str] = None,
    ) -> Tuple[QASession, List[Citation]]:
        """
        Complete semantic RAG workflow:
        1. Semantic vector retrieval filtered by repository ID.
        2. Evaluate evidence sufficiency.
        3. Synthesize grounded answer via LLM (or deterministic AST synthesis fallback).
        4. Persist QASession and Citation records in database.
        5. Return persisted session and citation list.
        """
        start_time = time.perf_counter()
        qa_repo = QARepository(db)
        repo_repo = RepositoryRepository(db)

        # 1. Verify repository exists
        repo = await repo_repo.get_by_id(str(repository_id))
        repo_name = repo.name if repo else "codebase"

        # 2. Semantic retrieval from ChromaDB
        rag_start = time.perf_counter()
        chunks = await self.retriever.retrieve(
            repository_id=str(repository_id),
            query=question,
            top_k=top_k,
            file_filter=file_filter,
            function_filter=function_filter,
        )
        try:
            from app.core.observability import metrics_tracker
            metrics_tracker.record_rag(time.perf_counter() - rag_start)
        except Exception:
            pass

        model_used = settings.LLM_MODEL or "grounded-rag-engine"
        answer_text = ""
        retrieval_confidence = "LOW"

        # 3. Handle Insufficient Evidence
        if not chunks:
            answer_text = INSUFFICIENT_EVIDENCE_MESSAGE
            retrieval_confidence = "LOW"
            elapsed_ms = (time.perf_counter() - start_time) * 1000

            session = await qa_repo.create_session(
                repository_id=str(repository_id),
                user_id=str(user_id) if user_id else None,
                question=question,
                answer=answer_text,
                retrieval_confidence=retrieval_confidence,
                response_time_ms=elapsed_ms,
                model_used=model_used,
            )
            return session, []

        # Calculate retrieval confidence based on top relevance score
        top_score = chunks[0].relevance_score if chunks else 0.0
        if top_score >= 0.70:
            retrieval_confidence = "HIGH"
        elif top_score >= 0.40:
            retrieval_confidence = "MEDIUM"
        else:
            retrieval_confidence = "LOW"

        # 4. Generate Grounded Answer via LLM
        has_api_key = bool(settings.ANTHROPIC_API_KEY or settings.OPENAI_API_KEY)
        if has_api_key:
            try:
                system_prompt, user_prompt = build_grounded_rag_prompts(
                    question=question,
                    repo_name=repo_name,
                    chunks=chunks,
                )
                llm = self._get_llm_client()
                llm_resp: LLMResponse = await llm.generate(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                )
                if llm_resp and llm_resp.content:
                    answer_text = llm_resp.content
                    model_used = llm_resp.model
            except Exception as exc:
                logger.warning(f"LLM generation failed: {exc}. Using deterministic AST synthesis.")
                answer_text = ""

        # 5. Deterministic Grounded Synthesis Fallback (offline / no API key)
        if not answer_text:
            answer_text = self._synthesize_grounded_fallback(question, repo_name, chunks)

        elapsed_ms = (time.perf_counter() - start_time) * 1000

        # 6. Persist QASession in database
        session = await qa_repo.create_session(
            repository_id=str(repository_id),
            user_id=str(user_id) if user_id else None,
            question=question,
            answer=answer_text,
            retrieval_confidence=retrieval_confidence,
            response_time_ms=elapsed_ms,
            model_used=model_used,
        )

        # 7. Persist Citations
        citations: List[Citation] = []
        for chunk in chunks:
            citation = await qa_repo.add_citation(
                qa_session_id=str(session.id),
                function_id=chunk.function_id if chunk.function_id else None,
                file_path=chunk.file_path,
                line_start=chunk.line_start,
                line_end=chunk.line_end,
                relevance_score=chunk.relevance_score,
            )
            citations.append(citation)

        return session, citations

    def _synthesize_grounded_fallback(
        self, question: str, repo_name: str, chunks: List[RetrievedChunk]
    ) -> str:
        """
        Synthesizes a strictly grounded answer from AST facts without hallucinations.
        Used when LLM API keys are not available or for offline testing.
        """
        lines = [
            f"Based on semantic retrieval from repository **{repo_name}**, "
            f"found {len(chunks)} relevant function(s):\n"
        ]
        for c in chunks:
            fn_title = f"`{c.class_name}.{c.function_name}()`" if c.class_name else f"`{c.function_name}()`"
            lines.append(
                f"### {fn_title}\n"
                f"- **Location:** `{c.file_path}` (Lines {c.line_start}–{c.line_end})\n"
                f"- **Return Type:** `{c.return_type}`\n"
                f"- **Relevance:** {round(c.relevance_score * 100, 1)}%\n"
            )
            if c.docstring:
                lines.append(f"- **Docstring:** {c.docstring.strip()}\n")
            if c.source_snippet:
                lines.append(f"```python\n{c.source_snippet.strip()}\n```\n")

        lines.append(
            "\n*All factual details are directly sourced from the indexed AST code facts above.*"
        )
        return "\n".join(lines)


# Singleton instance
qa_service = QAService()
