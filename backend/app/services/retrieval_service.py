"""
Retrieval Service — Semantic similarity search across indexed codebase function chunks.
Enforces repository isolation, configurable top-K, source metadata extraction, and relevance scoring.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.services.chroma_service import (
    clean_collection_name,
    get_chroma_client,
    get_repository_collection,
)
from app.services.embedding_service import embedding_service

logger = logging.getLogger(__name__)


@dataclass
class RetrievedChunk:
    """Structured representation of a semantically retrieved function chunk."""
    function_id: str
    repository_id: str
    function_name: str
    class_name: Optional[str]
    file_path: str
    line_start: int
    line_end: int
    relevance_score: float
    document_text: str
    source_snippet: str
    return_type: str = "Unknown"
    docstring: Optional[str] = None
    parameters_count: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_citation_dict(self) -> Dict[str, Any]:
        """Formats into standard citation dictionary."""
        return {
            "function_id": self.function_id,
            "function_name": self.function_name,
            "file_path": self.file_path,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "relevance_score": round(self.relevance_score, 4),
            "source_excerpt": self.source_snippet,
        }


def calculate_relevance_score(distance: float, scaling_factor: float = 1.0) -> float:
    """
    Converts Chroma distance to a normalized similarity/relevance score [0.0, 1.0].
    Chroma uses L2 or Cosine distance. For cosine distance in [0, 2],
    similarity is 1 - (distance / 2).
    """
    if distance < 0.0:
        return 1.0
    # Guard against large distances in L2
    # Updated in commit 2 for comment deduplication test
    score = 1.0 - (distance / 2.0)
    return max(0.0, min(1.0, score))


class RetrievalService:
    """
    Semantic similarity retrieval service.
    Converts natural-language questions to embeddings and retrieves relevant function chunks.
    """

    def __init__(self):
        self.embedding_service = embedding_service

    async def retrieve(
        self,
        repository_id: str,
        query: str,
        top_k: int = 5,
        file_filter: Optional[str] = None,
        function_filter: Optional[str] = None,
    ) -> List[RetrievedChunk]:
        """
        Executes semantic search against repository-scoped vector collection.
        Enforces repository isolation and optional file / function name filtering.
        """
        if not query or not query.strip():
            return []

        clean_top_k = max(1, min(20, top_k))
        repo_id_str = str(repository_id)

        try:
            client = get_chroma_client()
            col_name = clean_collection_name(repo_id_str)

            # Check if collection exists
            try:
                col = client.get_collection(col_name)
            except Exception:
                logger.info(f"No ChromaDB collection found for repository '{repo_id_str}'")
                return []

            if col.count() == 0:
                logger.info(f"Collection '{col_name}' is empty")
                return []

            # 1. Embed query
            query_embedding = self.embedding_service.embed_query(query)

            # 2. Build Chroma metadata where filter
            where_conditions = []
            where_conditions.append({"repository_id": repo_id_str})

            if file_filter and file_filter.strip():
                where_conditions.append({"file_path": file_filter.strip()})

            if function_filter and function_filter.strip():
                where_conditions.append({"function_name": function_filter.strip()})

            if len(where_conditions) == 1:
                where_filter = where_conditions[0]
            else:
                where_filter = {"$and": where_conditions}

            # 3. Query ChromaDB
            query_results = col.query(
                query_embeddings=[query_embedding],
                n_results=min(clean_top_k, col.count()),
                where=where_filter,
                include=["documents", "metadatas", "distances"],
            )

            # 4. Parse results into structured RetrievedChunk objects
            retrieved: List[RetrievedChunk] = []

            ids = query_results.get("ids", [[]])[0]
            docs = query_results.get("documents", [[]])[0]
            metas = query_results.get("metadatas", [[]])[0]
            distances = query_results.get("distances", [[]])[0]

            for i in range(len(ids)):
                meta = metas[i] if i < len(metas) and metas[i] else {}
                doc = docs[i] if i < len(docs) and docs[i] else ""
                dist = distances[i] if i < len(distances) and distances[i] is not None else 1.0

                # Verify workspace/repo isolation
                chunk_repo_id = str(meta.get("repository_id", ""))
                if chunk_repo_id and chunk_repo_id != repo_id_str:
                    logger.warning(
                        f"Cross-repository isolation violation detected: skipped vector {ids[i]} "
                        f"belonging to {chunk_repo_id} during query on {repo_id_str}"
                    )
                    continue

                # Extract source snippet from doc if stored
                source_snippet = ""
                if "Source Code:\n" in doc:
                    source_snippet = doc.split("Source Code:\n", 1)[1].strip()
                elif doc:
                    source_snippet = doc

                relevance = calculate_relevance_score(dist)

                retrieved.append(
                    RetrievedChunk(
                        function_id=str(meta.get("function_id", ids[i].replace("fn_", ""))),
                        repository_id=repo_id_str,
                        function_name=str(meta.get("function_name", "unknown")),
                        class_name=meta.get("class_name") or None,
                        file_path=str(meta.get("file_path", "")),
                        line_start=int(meta.get("line_start", 1)),
                        line_end=int(meta.get("line_end", 1)),
                        relevance_score=relevance,
                        document_text=doc,
                        source_snippet=source_snippet,
                        return_type=str(meta.get("return_type", "Unknown")),
                        docstring=meta.get("docstring"),
                        parameters_count=int(meta.get("parameters_count", 0)),
                        metadata=meta,
                    )
                )

            # Sort descending by relevance score
            retrieved.sort(key=lambda x: x.relevance_score, reverse=True)
            return retrieved

        except Exception as exc:
            logger.error(f"Retrieval error for repository {repo_id_str}: {exc}", exc_info=True)
            return []


# Singleton instance
retrieval_service = RetrievalService()
