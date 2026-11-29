"""
Observability and Metrics — Request correlation IDs, structured logging,
and in-memory latency/cost/token metrics tracking.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import defaultdict
from typing import Any, Dict, List, Optional

import structlog
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

logger = structlog.get_logger(__name__)


class MetricsTracker:
    """
    Thread-safe structured operational metrics tracker.
    Tracks API latency distributions, status codes, token usage,
    estimated cost, AST parsing times, and RAG retrieval latency.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self.start_time = time.time()

        # Request metrics
        self.total_requests: int = 0
        self.status_codes: Dict[str, int] = defaultdict(int)
        self.endpoint_latencies: Dict[str, List[float]] = defaultdict(list)
        self.endpoint_errors: Dict[str, int] = defaultdict(int)

        # Subsystem durations (in seconds)
        self.ast_parsing_durations: List[float] = []
        self.ingestion_durations: List[float] = []
        self.llm_generation_durations: List[float] = []
        self.critic_durations: List[float] = []
        self.rag_retrieval_durations: List[float] = []

        # LLM token & cost usage
        self.total_prompt_tokens: int = 0
        self.total_completion_tokens: int = 0
        self.total_llm_cost_usd: float = 0.0
        self.llm_call_count: int = 0
        self.failed_llm_calls: int = 0

        # Background jobs & doc generation metrics
        self.total_doc_generations: int = 0
        self.failed_doc_generations: int = 0
        self.job_statuses: Dict[str, int] = defaultdict(int)

    def record_request(self, method: str, path: str, status_code: int, latency_seconds: float) -> None:
        """Records an HTTP API request."""
        with self._lock:
            self.total_requests += 1
            code_category = f"{status_code // 100}xx"
            self.status_codes[code_category] += 1
            self.status_codes[str(status_code)] += 1

            # Normalize path for grouping (e.g. replace UUIDs with {id})
            norm_path = f"{method} {path}"
            # Keep at most 200 latency samples per endpoint to bound memory
            samples = self.endpoint_latencies[norm_path]
            if len(samples) >= 200:
                samples.pop(0)
            samples.append(latency_seconds)

            if status_code >= 400:
                self.endpoint_errors[norm_path] += 1

    def record_ast_parse(self, duration_seconds: float) -> None:
        """Records an AST parsing run duration."""
        with self._lock:
            if len(self.ast_parsing_durations) >= 500:
                self.ast_parsing_durations.pop(0)
            self.ast_parsing_durations.append(duration_seconds)

    def record_ingestion(self, duration_seconds: float) -> None:
        """Records repository cloning/ingestion duration."""
        with self._lock:
            if len(self.ingestion_durations) >= 200:
                self.ingestion_durations.pop(0)
            self.ingestion_durations.append(duration_seconds)

    def record_llm_call(
        self,
        duration_seconds: float,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cost_usd: float = 0.0,
        success: bool = True,
    ) -> None:
        """Records an LLM API call with token and cost metrics."""
        with self._lock:
            self.llm_call_count += 1
            if len(self.llm_generation_durations) >= 500:
                self.llm_generation_durations.pop(0)
            self.llm_generation_durations.append(duration_seconds)

            self.total_prompt_tokens += prompt_tokens
            self.total_completion_tokens += completion_tokens
            self.total_llm_cost_usd += cost_usd

            if not success:
                self.failed_llm_calls += 1

    def record_critic(self, duration_seconds: float) -> None:
        """Records critic verification duration."""
        with self._lock:
            if len(self.critic_durations) >= 500:
                self.critic_durations.pop(0)
            self.critic_durations.append(duration_seconds)

    def record_rag(self, duration_seconds: float) -> None:
        """Records RAG vector search and answer generation duration."""
        with self._lock:
            if len(self.rag_retrieval_durations) >= 500:
                self.rag_retrieval_durations.pop(0)
            self.rag_retrieval_durations.append(duration_seconds)

    def record_doc_generation(self, success: bool, function_id: Optional[str] = None, error: Optional[str] = None) -> None:
        """Records documentation generation success or failure."""
        with self._lock:
            self.total_doc_generations += 1
            if not success:
                self.failed_doc_generations += 1

    def record_job_status(self, job_id: str, status: str) -> None:
        """Records background job status updates."""
        with self._lock:
            self.job_statuses[status] += 1

    @staticmethod
    def _percentile(values: List[float], pct: float) -> float:
        """Calculates percentile for a list of floats."""
        if not values:
            return 0.0
        sorted_vals = sorted(values)
        k = (len(sorted_vals) - 1) * (pct / 100.0)
        f = int(k)
        c = min(f + 1, len(sorted_vals) - 1)
        d0 = sorted_vals[f] * (c - k)
        d1 = sorted_vals[c] * (k - f)
        return round(d0 + d1, 4)

    def get_summary(self) -> Dict[str, Any]:
        """Returns structured metrics summary dictionary."""
        with self._lock:
            uptime = round(time.time() - self.start_time, 2)

            all_latencies: List[float] = []
            for lats in self.endpoint_latencies.values():
                all_latencies.extend(lats)

            return {
                "uptime_seconds": uptime,
                "total_requests": self.total_requests,
                "status_codes": dict(self.status_codes),
                "request_latency": {
                    "avg_ms": round((sum(all_latencies) / len(all_latencies) * 1000), 2) if all_latencies else 0.0,
                    "p50_ms": round(self._percentile(all_latencies, 50) * 1000, 2),
                    "p95_ms": round(self._percentile(all_latencies, 95) * 1000, 2),
                    "p99_ms": round(self._percentile(all_latencies, 99) * 1000, 2),
                },
                "subsystems": {
                    "ast_parsing": {
                        "count": len(self.ast_parsing_durations),
                        "avg_ms": round((sum(self.ast_parsing_durations) / len(self.ast_parsing_durations) * 1000), 2) if self.ast_parsing_durations else 0.0,
                        "p95_ms": round(self._percentile(self.ast_parsing_durations, 95) * 1000, 2),
                    },
                    "repository_ingestion": {
                        "count": len(self.ingestion_durations),
                        "avg_sec": round((sum(self.ingestion_durations) / len(self.ingestion_durations)), 3) if self.ingestion_durations else 0.0,
                    },
                    "llm_generation": {
                        "call_count": self.llm_call_count,
                        "failed_calls": self.failed_llm_calls,
                        "avg_sec": round((sum(self.llm_generation_durations) / len(self.llm_generation_durations)), 3) if self.llm_generation_durations else 0.0,
                        "total_prompt_tokens": self.total_prompt_tokens,
                        "total_completion_tokens": self.total_completion_tokens,
                        "total_tokens": self.total_prompt_tokens + self.total_completion_tokens,
                        "estimated_cost_usd": round(self.total_llm_cost_usd, 4),
                    },
                    "critic_verification": {
                        "count": len(self.critic_durations),
                        "avg_ms": round((sum(self.critic_durations) / len(self.critic_durations) * 1000), 2) if self.critic_durations else 0.0,
                        "p95_ms": round(self._percentile(self.critic_durations, 95) * 1000, 2),
                    },
                    "rag_retrieval": {
                        "count": len(self.rag_retrieval_durations),
                        "avg_ms": round((sum(self.rag_retrieval_durations) / len(self.rag_retrieval_durations) * 1000), 2) if self.rag_retrieval_durations else 0.0,
                        "p95_ms": round(self._percentile(self.rag_retrieval_durations, 95) * 1000, 2),
                    },
                    "doc_generation": {
                        "total_generated": self.total_doc_generations,
                        "failed_generations": self.failed_doc_generations,
                        "failure_rate_pct": round((self.failed_doc_generations / max(1, self.total_doc_generations)) * 100, 2),
                    },
                    "background_jobs": dict(self.job_statuses),
                },
            }

    def reset(self) -> None:
        """Resets all metrics (for testing)."""
        with self._lock:
            self.total_requests = 0
            self.status_codes.clear()
            self.endpoint_latencies.clear()
            self.endpoint_errors.clear()
            self.ast_parsing_durations.clear()
            self.ingestion_durations.clear()
            self.llm_generation_durations.clear()
            self.critic_durations.clear()
            self.rag_retrieval_durations.clear()
            self.total_prompt_tokens = 0
            self.total_completion_tokens = 0
            self.total_llm_cost_usd = 0.0
            self.llm_call_count = 0
            self.failed_llm_calls = 0
            self.total_doc_generations = 0
            self.failed_doc_generations = 0
            self.job_statuses.clear()


# Global singleton metrics tracker
metrics_tracker = MetricsTracker()


# ---------------------------------------------------------------------------
# Request Correlation ID & Observability Middleware
# ---------------------------------------------------------------------------

class RequestObservabilityMiddleware(BaseHTTPMiddleware):
    """
    Middleware that:
    1. Extracts or generates a unique correlation ID (X-Request-ID).
    2. Contextualizes structured logging with request_id, client IP, method, and path.
    3. Measures request latency and injects X-Request-ID and X-Response-Time headers.
    4. Records request performance in MetricsTracker.
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        start_time = time.perf_counter()

        # Bind context variables for structured logging
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
        )

        try:
            response = await call_next(request)
            latency = time.perf_counter() - start_time
            latency_ms = round(latency * 1000, 2)

            # Record metrics
            metrics_tracker.record_request(
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                latency_seconds=latency,
            )

            # Inject response headers
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Response-Time"] = f"{latency_ms:.2f}ms"

            # Structured request log (skipping noisy health polling from spamming logs)
            if request.url.path not in ("/health", "/health/live", "/health/ready"):
                logger.info(
                    "http_request_finished",
                    status_code=response.status_code,
                    latency_ms=latency_ms,
                )

            return response

        except Exception as exc:
            latency = time.perf_counter() - start_time
            latency_ms = round(latency * 1000, 2)
            metrics_tracker.record_request(
                method=request.method,
                path=request.url.path,
                status_code=500,
                latency_seconds=latency,
            )
            logger.error(
                "http_request_failed",
                error=str(exc),
                latency_ms=latency_ms,
                exc_info=True,
            )
            raise exc
