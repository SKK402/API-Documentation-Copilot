"""
Embedding Service — Configurable embedding provider abstraction for Codebase Semantic RAG.
Supports SentenceTransformers, OpenAI embeddings, and deterministic fallback provider for testing.
"""
from __future__ import annotations

import abc
import hashlib
import logging
import math
from typing import List, Optional, Union

from app.core.config import settings

logger = logging.getLogger(__name__)


class BaseEmbeddingProvider(abc.ABC):
    """Abstract base class for vector embedding providers."""

    @property
    @abc.abstractmethod
    def dimension(self) -> int:
        """Returns embedding vector dimension."""
        pass

    @abc.abstractmethod
    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """Embeds a batch of text documents into vectors."""
        pass

    @abc.abstractmethod
    def embed_query(self, text: str) -> List[float]:
        """Embeds a single query string into a vector."""
        pass


class DeterministicFallbackEmbeddingProvider(BaseEmbeddingProvider):
    """
    Fast, deterministic embedding provider for offline runs and unit tests.
    Generates unit-normalized 384-dimensional dense vectors using cryptographic hashing
    and token n-gram distribution. Guarantees deterministic semantic similarity for
    identical or overlapping token sets without external network calls or heavy weights.
    """

    def __init__(self, dim: int = 384):
        self._dim = dim

    @property
    def dimension(self) -> int:
        return self._dim

    def _embed_single(self, text: str) -> List[float]:
        if not text:
            return [0.0] * self._dim

        # Vector accumulator
        vec = [0.0] * self._dim
        tokens = text.lower().split()
        if not tokens:
            tokens = [text.lower()]

        for i, token in enumerate(tokens):
            h = hashlib.sha256(token.encode("utf-8")).digest()
            # Spread hash bytes across dimensions
            for b_idx, byte_val in enumerate(h):
                dim_idx = (b_idx * 13 + i * 7) % self._dim
                # Map byte to [-1.0, 1.0]
                val = ((byte_val / 127.5) - 1.0)
                vec[dim_idx] += val

            # Also hash character bigrams for subword matching
            if len(token) > 2:
                for j in range(len(token) - 1):
                    bg = token[j : j + 2]
                    bg_h = hashlib.md5(bg.encode("utf-8")).digest()
                    bg_idx = (bg_h[0] * 31 + bg_h[1]) % self._dim
                    vec[bg_idx] += 0.5

        # Normalize to unit length (L2 norm)
        norm = math.sqrt(sum(x * x for x in vec))
        if norm > 1e-9:
            vec = [x / norm for x in vec]
        return vec

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return [self._embed_single(t) for t in texts]

    def embed_query(self, text: str) -> List[float]:
        return self._embed_single(text)


class SentenceTransformerEmbeddingProvider(BaseEmbeddingProvider):
    """SentenceTransformers embedding provider using local open-source transformer models."""

    def __init__(self, model_name: Optional[str] = None):
        self.model_name = model_name or settings.EMBEDDING_MODEL or "all-MiniLM-L6-v2"
        self._model = None
        self._dimension = 384

    def _get_model(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
                self._model = SentenceTransformer(self.model_name)
                # Cache actual dimension
                sample = self._model.encode("test", convert_to_numpy=True)
                self._dimension = len(sample)
                logger.info(f"Loaded SentenceTransformer model '{self.model_name}' (dim={self._dimension})")
            except Exception as exc:
                logger.warning(
                    f"Failed to load SentenceTransformer model '{self.model_name}' ({exc}). "
                    f"Using deterministic fallback provider."
                )
                self._model = DeterministicFallbackEmbeddingProvider(dim=self._dimension)
        return self._model

    @property
    def dimension(self) -> int:
        if self._model is None:
            self._get_model()
        return self._dimension

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        model = self._get_model()
        if isinstance(model, BaseEmbeddingProvider):
            return model.embed_documents(texts)
        if not texts:
            return []
        embeddings = model.encode(texts, convert_to_numpy=True, show_progress_bar=False)
        return [vec.tolist() for vec in embeddings]

    def embed_query(self, text: str) -> List[float]:
        model = self._get_model()
        if isinstance(model, BaseEmbeddingProvider):
            return model.embed_query(text)
        embedding = model.encode(text, convert_to_numpy=True, show_progress_bar=False)
        return embedding.tolist()


class OpenAIEmbeddingProvider(BaseEmbeddingProvider):
    """OpenAI embedding provider (e.g. text-embedding-3-small)."""

    def __init__(self, api_key: Optional[str] = None, model: str = "text-embedding-3-small"):
        self.api_key = api_key or settings.OPENAI_API_KEY
        self.model = model
        self._dimension = 1536

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        from openai import OpenAI
        client = OpenAI(api_key=self.api_key)
        response = client.embeddings.create(input=texts, model=self.model)
        return [data.embedding for data in response.data]

    def embed_query(self, text: str) -> List[float]:
        from openai import OpenAI
        client = OpenAI(api_key=self.api_key)
        response = client.embeddings.create(input=[text], model=self.model)
        return response.data[0].embedding


class EmbeddingService:
    """
    Main embedding service facade.
    Provides singleton-like access to configured embedding provider with automatic fallback.
    """

    def __init__(self, provider: Optional[BaseEmbeddingProvider] = None):
        if provider is not None:
            self.provider = provider
        else:
            self.provider = self._init_default_provider()

    def _init_default_provider(self) -> BaseEmbeddingProvider:
        # Check if environment requests mock or fallback
        if settings.ENVIRONMENT in ("testing", "test"):
            return DeterministicFallbackEmbeddingProvider()

        # Check for SentenceTransformers
        try:
            return SentenceTransformerEmbeddingProvider(model_name=settings.EMBEDDING_MODEL)
        except Exception as exc:
            logger.warning(f"Could not initialize SentenceTransformer provider: {exc}. Using fallback.")
            return DeterministicFallbackEmbeddingProvider()

    @property
    def dimension(self) -> int:
        return self.provider.dimension

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """Embeds a batch of documents."""
        if not texts:
            return []
        return self.provider.embed_documents(texts)

    def embed_query(self, text: str) -> List[float]:
        """Embeds a single query."""
        if not text:
            return [0.0] * self.dimension
        return self.provider.embed_query(text)

    def get_embedding(self, text: str) -> List[float]:
        """Convenience alias for embed_query."""
        return self.embed_query(text)

    @staticmethod
    def cosine_similarity(v1: List[float], v2: List[float]) -> float:
        """Calculates cosine similarity between two vectors (or dot product for unit vectors)."""
        if not v1 or not v2 or len(v1) != len(v2):
            return 0.0
        dot = sum(a * b for a, b in zip(v1, v2))
        norm_a = math.sqrt(sum(a * a for a in v1))
        norm_b = math.sqrt(sum(b * b for b in v2))
        if norm_a <= 1e-9 or norm_b <= 1e-9:
            return 0.0
        return float(dot / (norm_a * norm_b))


# Singleton instance
embedding_service = EmbeddingService()
