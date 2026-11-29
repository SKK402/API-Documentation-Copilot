import pytest
from app.core.observability import metrics_tracker, MetricsTracker


def test_metrics_tracker_subsystems():
    tracker = MetricsTracker()

    # Subsystem duration records
    tracker.record_ast_parse(0.012)
    tracker.record_ast_parse(0.024)
    tracker.record_ingestion(1.45)
    tracker.record_llm_call(duration_seconds=0.35, prompt_tokens=150, completion_tokens=80, cost_usd=0.0012, success=True)
    tracker.record_llm_call(duration_seconds=0.40, prompt_tokens=200, completion_tokens=100, cost_usd=0.0016, success=False)
    tracker.record_critic(0.05)
    tracker.record_rag(0.015)
    tracker.record_doc_generation(success=True)
    tracker.record_doc_generation(success=False)
    tracker.record_job_status("job-123", "COMPLETED")
    tracker.record_job_status("job-124", "FAILED")

    summary = tracker.get_summary()

    # Verify AST parsing metrics
    ast_m = summary["subsystems"]["ast_parsing"]
    assert ast_m["count"] == 2
    assert ast_m["avg_ms"] > 0

    # Verify Ingestion metrics
    assert summary["subsystems"]["repository_ingestion"]["count"] == 1

    # Verify LLM generation metrics
    llm_m = summary["subsystems"]["llm_generation"]
    assert llm_m["call_count"] == 2
    assert llm_m["failed_calls"] == 1
    assert llm_m["total_prompt_tokens"] == 350
    assert llm_m["total_completion_tokens"] == 180
    assert llm_m["total_tokens"] == 530
    assert llm_m["estimated_cost_usd"] == 0.0028

    # Verify Critic & RAG
    assert summary["subsystems"]["critic_verification"]["count"] == 1
    assert summary["subsystems"]["rag_retrieval"]["count"] == 1

    # Verify Doc gen & background jobs
    doc_m = summary["subsystems"]["doc_generation"]
    assert doc_m["total_generated"] == 2
    assert doc_m["failed_generations"] == 1
    assert doc_m["failure_rate_pct"] == 50.0

    assert summary["subsystems"]["background_jobs"]["COMPLETED"] == 1
    assert summary["subsystems"]["background_jobs"]["FAILED"] == 1


@pytest.mark.asyncio
async def test_request_correlation_headers(client):
    # Test correlation ID generated automatically
    response = await client.get("/health")
    assert response.status_code == 200
    assert "x-request-id" in response.headers
    assert "x-response-time" in response.headers
    assert response.headers["x-response-time"].endswith("ms")

    # Test custom correlation ID propagation
    custom_id = "test-corr-uuid-987654"
    res_custom = await client.get("/health", headers={"X-Request-ID": custom_id})
    assert res_custom.status_code == 200
    assert res_custom.headers["x-request-id"] == custom_id


@pytest.mark.asyncio
async def test_observability_api_endpoint(client):
    response = await client.get("/api/v1/analytics/observability")
    assert response.status_code == 200
    data = response.json()
    assert "uptime_seconds" in data
    assert "total_requests" in data
    assert "status_codes" in data
    assert "request_latency" in data
    assert "subsystems" in data
    assert "ast_parsing" in data["subsystems"]
    assert "llm_generation" in data["subsystems"]
