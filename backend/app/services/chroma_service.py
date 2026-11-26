"""
ChromaDB Service — Manages ChromaDB client connections, function-level code chunking,
vector persistence, duplicate prevention, incremental indexing, and repository isolation.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.config import settings
from app.services.embedding_service import embedding_service

logger = logging.getLogger(__name__)

_chroma_client = None


# ---------------------------------------------------------------------------
# Client Connection & Health
# ---------------------------------------------------------------------------

def get_chroma_client():
    """
    Returns an initialized ChromaDB client.
    Attempts connection to the remote ChromaDB HTTP service.
    Falls back to a persistent local client for development / isolated environments.
    In testing environment, uses an ephemeral in-memory client.
    """
    global _chroma_client
    if _chroma_client is not None:
        return _chroma_client

    import chromadb
    from chromadb.config import Settings as ChromaSettings

    # Fast path for testing environment: use EphemeralClient
    if settings.ENVIRONMENT in ("testing", "test"):
        try:
            client = chromadb.EphemeralClient(
                settings=ChromaSettings(anonymized_telemetry=False, is_persistent=False)
            )
            logger.info("Initialized ChromaDB EphemeralClient for testing")
            _chroma_client = client
            return _chroma_client
        except Exception as exc:
            logger.warning(f"EphemeralClient failed: {exc}")

    # First attempt: Connect via HTTP client (standard Docker compose / remote setup)
    try:
        http_settings = ChromaSettings(anonymized_telemetry=False)
        client = chromadb.HttpClient(
            host=settings.CHROMADB_HOST,
            port=settings.CHROMADB_PORT,
            settings=http_settings,
        )
        # Test heartbeat
        client.heartbeat()
        logger.info(
            f"Successfully connected to ChromaDB HTTP service at {settings.CHROMADB_HOST}:{settings.CHROMADB_PORT}"
        )
        _chroma_client = client
        return _chroma_client
    except Exception as exc:
        logger.warning(
            f"Could not connect to ChromaDB at {settings.CHROMADB_HOST}:{settings.CHROMADB_PORT} ({exc}). "
            f"Falling back to persistent local storage."
        )

    # Fallback attempt: Persistent local storage client
    try:
        persist_dir = os.path.join(settings.TEMP_WORKSPACE_DIR, "chroma_data")
        os.makedirs(persist_dir, exist_ok=True)
        persist_settings = ChromaSettings(anonymized_telemetry=False, is_persistent=True)
        client = chromadb.PersistentClient(
            path=persist_dir,
            settings=persist_settings,
        )
        logger.info(f"Initialized ChromaDB PersistentClient at {persist_dir}")
        _chroma_client = client
        return _chroma_client
    except Exception as exc:
        logger.error(f"Failed to initialize ChromaDB PersistentClient: {exc}")
        # Final fallback: Ephemeral in-memory client
        try:
            ephemeral_settings = ChromaSettings(anonymized_telemetry=False, is_persistent=False)
            client = chromadb.EphemeralClient(settings=ephemeral_settings)
            logger.info("Initialized ChromaDB EphemeralClient as final fallback")
            _chroma_client = client
            return _chroma_client
        except Exception as inner_exc:
            logger.error(f"Failed to initialize ChromaDB EphemeralClient: {inner_exc}")
            raise exc


def get_or_create_collection(name: str = "api_documentation_facts"):
    """Get or create a ChromaDB collection for vector embeddings."""
    client = get_chroma_client()
    return client.get_or_create_collection(name=name)


def check_chroma_health() -> Dict[str, Any]:
    """Check health and heartbeat of the ChromaDB instance."""
    try:
        client = get_chroma_client()
        heartbeat = client.heartbeat()
        return {
            "status": "connected",
            "heartbeat": heartbeat,
            "mode": type(client).__name__,
        }
    except Exception as exc:
        logger.error(f"ChromaDB health check failed: {exc}")
        return {
            "status": "disconnected",
            "error": str(exc),
        }


# ---------------------------------------------------------------------------
# Function-level Code Chunking
# ---------------------------------------------------------------------------

@dataclass
class FunctionChunk:
    """
    Function-level code chunk.
    Contains code, AST facts, documentation, and line numbers.
    Avoids mixing unrelated functions into the same chunk.
    """
    repository_id: str
    function_id: str
    function_name: str
    class_name: Optional[str]
    file_path: str
    source_code: str
    start_line: int
    end_line: int
    signature_hash: str
    parameters: List[Dict[str, Any]] = field(default_factory=list)
    return_type: Optional[str] = None
    decorators: List[str] = field(default_factory=list)
    is_async: bool = False
    is_method: bool = False
    calls: List[str] = field(default_factory=list)
    documentation: Optional[str] = None
    existing_docstring: Optional[str] = None

    @property
    def chunk_id(self) -> str:
        """Deterministic vector identifier."""
        return f"fn_{self.function_id}"

    def to_embedding_text(self) -> str:
        """
        Builds a rich, semantic representation optimized for natural-language code search.
        Includes function signature, location, parameters, docstrings, and source snippet.
        """
        parts = []
        loc = f"File: {self.file_path}:{self.start_line}-{self.end_line}"
        if self.class_name:
            fn_title = f"Class {self.class_name} -> Method {self.function_name}"
        else:
            fn_title = f"Function {self.function_name}"
        parts.append(f"{fn_title} ({loc})")

        # Signature
        params_str = ", ".join(
            [f"{p.get('name', '')}: {p.get('type') or 'Any'}" for p in self.parameters]
        )
        async_prefix = "async " if self.is_async else ""
        ret_type = self.return_type or "Any"
        parts.append(f"Signature: {async_prefix}def {self.function_name}({params_str}) -> {ret_type}")

        # Decorators
        if self.decorators:
            parts.append(f"Decorators: {', '.join(self.decorators)}")

        # Documentation / Docstring
        if self.existing_docstring:
            parts.append(f"Docstring: {self.existing_docstring.strip()}")
        if self.documentation and self.documentation != self.existing_docstring:
            parts.append(f"Documentation:\n{self.documentation.strip()}")

        # Calls / dependencies
        if self.calls:
            parts.append(f"Calls: {', '.join(self.calls)}")

        # Source code
        if self.source_code:
            parts.append(f"Source Code:\n{self.source_code.strip()}")

        return "\n\n".join(parts)

    def to_metadata(self) -> Dict[str, Any]:
        """Flattened metadata dictionary compatible with ChromaDB scalar requirements."""
        return {
            "repository_id": str(self.repository_id),
            "function_id": str(self.function_id),
            "function_name": str(self.function_name),
            "class_name": str(self.class_name or ""),
            "file_path": str(self.file_path),
            "line_start": int(self.start_line),
            "line_end": int(self.end_line),
            "signature_hash": str(self.signature_hash or ""),
            "is_async": bool(self.is_async),
            "is_method": bool(self.is_method),
            "return_type": str(self.return_type or "Unknown"),
            "has_docstring": bool(self.existing_docstring),
            "has_generated_doc": bool(self.documentation),
            "parameters_count": len(self.parameters),
            "indexed_at": datetime.utcnow().isoformat(),
        }


def clean_collection_name(repository_id: str) -> str:
    """Generates a valid ChromaDB collection name scoped to repository ID."""
    clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "_", str(repository_id))
    # Chroma collection names must start and end with alphanumeric, 3-63 chars
    name = f"repo_{clean_id}"[:63]
    if len(name) < 3:
        name = f"repo_{name.ljust(3, '0')}"
    return name


# ---------------------------------------------------------------------------
# In-Memory Indexing Status Tracker
# ---------------------------------------------------------------------------

_indexing_status: Dict[str, Dict[str, Any]] = {}


def get_indexing_status(repository_id: str) -> Dict[str, Any]:
    """Retrieves current indexing status and metrics for a repository."""
    repo_id_str = str(repository_id)
    if repo_id_str in _indexing_status:
        return _indexing_status[repo_id_str]

    # Check if collection already exists in Chroma
    try:
        client = get_chroma_client()
        col_name = clean_collection_name(repo_id_str)
        try:
            col = client.get_collection(col_name)
            count = col.count()
            status = {
                "repository_id": repo_id_str,
                "status": "INDEXED" if count > 0 else "NOT_INDEXED",
                "indexed_functions_count": count,
                "total_functions_count": count,
                "last_indexed_at": None,
                "error": None,
            }
            _indexing_status[repo_id_str] = status
            return status
        except Exception:
            pass
    except Exception:
        pass

    return {
        "repository_id": repo_id_str,
        "status": "NOT_INDEXED",
        "indexed_functions_count": 0,
        "total_functions_count": 0,
        "last_indexed_at": None,
        "error": None,
    }


def update_indexing_status(repository_id: str, **kwargs) -> Dict[str, Any]:
    """Updates the indexing status record for a repository."""
    repo_id_str = str(repository_id)
    cur = get_indexing_status(repo_id_str)
    cur.update(kwargs)
    _indexing_status[repo_id_str] = cur
    return cur


# ---------------------------------------------------------------------------
# Repository Vector Indexing
# ---------------------------------------------------------------------------

def get_repository_collection(repository_id: str):
    """
    Returns repository-scoped collection.
    Guarantees repository isolation at the vector storage level.
    """
    client = get_chroma_client()
    col_name = clean_collection_name(repository_id)
    return client.get_or_create_collection(
        name=col_name,
        metadata={"repository_id": str(repository_id)},
    )


def index_function_chunks(
    repository_id: str,
    chunks: List[FunctionChunk],
    incremental: bool = True,
) -> Dict[str, Any]:
    """
    Indexes function-level code chunks into ChromaDB:
    - Guarantees repository-scoped isolation.
    - Avoids duplicate indexing.
    - Supports incremental indexing (skips unchanged functions by signature_hash).
    - Updates changed functions.
    - Deletes vectors for removed functions.
    """
    repo_id_str = str(repository_id)
    update_indexing_status(
        repo_id_str,
        status="INDEXING",
        total_functions_count=len(chunks),
        error=None,
    )

    try:
        col = get_repository_collection(repo_id_str)

        # 1. Fetch existing entries to support incremental indexing & duplicate avoidance
        existing_data = col.get(include=["metadatas"])
        existing_ids: Set[str] = set(existing_data.get("ids", []))
        existing_metadatas: Dict[str, Dict[str, Any]] = {}
        for idx, item_id in enumerate(existing_data.get("ids", [])):
            metas = existing_data.get("metadatas", [])
            if metas and idx < len(metas) and metas[idx]:
                existing_metadatas[item_id] = metas[idx]

        active_chunk_ids: Set[str] = set()
        chunks_to_upsert: List[FunctionChunk] = []

        for chunk in chunks:
            c_id = chunk.chunk_id
            active_chunk_ids.add(c_id)

            if incremental and c_id in existing_metadatas:
                prev_hash = existing_metadatas[c_id].get("signature_hash", "")
                if prev_hash == chunk.signature_hash:
                    # Function has not changed; skip re-embedding
                    continue

            chunks_to_upsert.append(chunk)

        # 2. Delete vectors for removed functions (functions no longer present in repository)
        removed_ids = list(existing_ids - active_chunk_ids)
        if removed_ids:
            logger.info(f"Removing {len(removed_ids)} obsolete vectors from collection {col.name}")
            col.delete(ids=removed_ids)

        # 3. Generate embeddings and upsert changed/new chunks
        upserted_count = 0
        if chunks_to_upsert:
            logger.info(
                f"Embedding and indexing {len(chunks_to_upsert)} functions for repository {repo_id_str} "
                f"({len(chunks) - len(chunks_to_upsert)} unchanged chunks skipped)"
            )
            texts = [c.to_embedding_text() for c in chunks_to_upsert]
            embeddings = embedding_service.embed_documents(texts)
            ids = [c.chunk_id for c in chunks_to_upsert]
            metadatas = [c.to_metadata() for c in chunks_to_upsert]
            documents = texts

            # Chroma batch upsert (max 500 per batch)
            batch_size = 200
            for i in range(0, len(ids), batch_size):
                b_ids = ids[i : i + batch_size]
                b_embeddings = embeddings[i : i + batch_size]
                b_metadatas = metadatas[i : i + batch_size]
                b_docs = documents[i : i + batch_size]
                col.upsert(
                    ids=b_ids,
                    embeddings=b_embeddings,
                    metadatas=b_metadatas,
                    documents=b_docs,
                )
            upserted_count = len(chunks_to_upsert)

        final_count = col.count()
        status_info = update_indexing_status(
            repo_id_str,
            status="INDEXED",
            indexed_functions_count=final_count,
            total_functions_count=len(chunks),
            last_indexed_at=datetime.utcnow().isoformat(),
            error=None,
        )
        return {
            "status": "INDEXED",
            "indexed_count": final_count,
            "upserted_count": upserted_count,
            "deleted_count": len(removed_ids),
            "skipped_count": len(chunks) - len(chunks_to_upsert),
        }

    except Exception as exc:
        logger.error(f"Indexing failed for repository {repo_id_str}: {exc}", exc_info=True)
        update_indexing_status(
            repo_id_str,
            status="ERROR",
            error=str(exc),
        )
        raise exc


def delete_repository_index(repository_id: str) -> bool:
    """Deletes all indexed vectors and collection for a repository."""
    client = get_chroma_client()
    col_name = clean_collection_name(repository_id)
    try:
        client.delete_collection(name=col_name)
        update_indexing_status(
            str(repository_id),
            status="NOT_INDEXED",
            indexed_functions_count=0,
            total_functions_count=0,
        )
        return True
    except Exception as exc:
        logger.warning(f"Could not delete collection {col_name}: {exc}")
        return False
