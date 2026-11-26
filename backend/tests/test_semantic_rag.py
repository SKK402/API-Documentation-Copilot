"""
Comprehensive Unit & Integration Tests for Stage 6: Semantic RAG and Codebase Question Answering.
Covers:
- Embedding generation (sentence-transformers & fallback)
- ChromaDB indexing, duplicate prevention, and incremental updates
- Removal of obsolete function vectors
- Repository-level filtering & cross-workspace isolation
- Retrieval relevance and optional filters
- Grounded answer generation and source citation correctness
- Unsupported question handling & insufficient evidence assertions
- Q&A session history persistence
- LLM failure resilience & deterministic AST synthesis fallback
- Vector indexing REST API endpoints
"""
import uuid
import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, patch

from app.models.orm.function import Function, FunctionStatus
from app.models.orm.repository import Repository, RepositoryStatus
from app.models.orm.user import User, UserRole
from app.schemas.qa import QARequest
from app.services.chroma_service import (
    FunctionChunk,
    clean_collection_name,
    get_chroma_client,
    get_indexing_status,
    get_repository_collection,
    index_function_chunks,
    delete_repository_index,
)
from app.services.embedding_service import (
    DeterministicFallbackEmbeddingProvider,
    EmbeddingService,
    SentenceTransformerEmbeddingProvider,
)
from app.services.llm_client import LLMError, LLMResponse, MockLLMProvider
from app.services.qa_service import (
    INSUFFICIENT_EVIDENCE_MESSAGE,
    QAService,
    format_citation_string,
)
from app.services.retrieval_service import (
    RetrievedChunk,
    RetrievalService,
    calculate_relevance_score,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_function_chunk():
    repo_id = str(uuid.uuid4())
    fn_id = str(uuid.uuid4())
    return FunctionChunk(
        repository_id=repo_id,
        function_id=fn_id,
        function_name="calculate_order_total",
        class_name="CheckoutService",
        file_path="services/checkout.py",
        source_code=(
            "def calculate_order_total(items: list, tax_rate: float = 0.05) -> float:\n"
            "    subtotal = sum(item['price'] * item['qty'] for item in items)\n"
            "    return subtotal * (1.0 + tax_rate)\n"
        ),
        start_line=10,
        end_line=13,
        signature_hash="hash_calculate_total_123",
        parameters=[
            {"name": "items", "type": "list", "default": None},
            {"name": "tax_rate", "type": "float", "default": "0.05"},
        ],
        return_type="float",
        decorators=["@transactional"],
        is_async=False,
        is_method=True,
        calls=["sum"],
        documentation="Calculates the total monetary amount for an order including sales tax.",
        existing_docstring="Calculate order total with sales tax.",
    )


# ---------------------------------------------------------------------------
# 1. Embedding Generation Tests
# ---------------------------------------------------------------------------

def test_deterministic_fallback_embedding_generation():
    provider = DeterministicFallbackEmbeddingProvider(dim=384)
    assert provider.dimension == 384

    v1 = provider.embed_query("calculate order total")
    assert len(v1) == 384
    # Check deterministic output
    v2 = provider.embed_query("calculate order total")
    assert v1 == v2

    # Different queries produce different embeddings
    v3 = provider.embed_query("user authentication login jwt")
    assert v1 != v3

    # Batch embedding
    batch = provider.embed_documents(["query one", "query two"])
    assert len(batch) == 2
    assert len(batch[0]) == 384


def test_embedding_service_facade():
    service = EmbeddingService(provider=DeterministicFallbackEmbeddingProvider(dim=384))
    assert service.dimension == 384

    res = service.embed_query("find payment gateway")
    assert len(res) == 384

    batch = service.embed_documents(["doc 1", "doc 2", "doc 3"])
    assert len(batch) == 3


# ---------------------------------------------------------------------------
# 2. Code Chunking Tests
# ---------------------------------------------------------------------------

def test_function_chunk_properties(sample_function_chunk: FunctionChunk):
    assert sample_function_chunk.chunk_id == f"fn_{sample_function_chunk.function_id}"

    text = sample_function_chunk.to_embedding_text()
    assert "CheckoutService -> Method calculate_order_total" in text
    assert "services/checkout.py:10-13" in text
    assert "tax_rate: float" in text
    assert "Docstring: Calculate order total with sales tax." in text
    assert "subtotal = sum" in text

    meta = sample_function_chunk.to_metadata()
    assert meta["repository_id"] == sample_function_chunk.repository_id
    assert meta["function_name"] == "calculate_order_total"
    assert meta["line_start"] == 10
    assert meta["line_end"] == 13
    assert meta["signature_hash"] == "hash_calculate_total_123"
    assert meta["parameters_count"] == 2


# ---------------------------------------------------------------------------
# 3. ChromaDB Indexing, Duplicate Prevention & Incremental Updates
# ---------------------------------------------------------------------------

def test_chroma_indexing_and_duplicate_prevention(sample_function_chunk: FunctionChunk):
    repo_id = sample_function_chunk.repository_id
    try:
        # First index
        res1 = index_function_chunks(repo_id, [sample_function_chunk], incremental=True)
        assert res1["status"] == "INDEXED"
        assert res1["upserted_count"] == 1
        assert res1["indexed_count"] == 1

        # Second index with identical chunk (duplicate prevention)
        res2 = index_function_chunks(repo_id, [sample_function_chunk], incremental=True)
        assert res2["status"] == "INDEXED"
        assert res2["upserted_count"] == 0  # Unchanged chunk skipped
        assert res2["skipped_count"] == 1
        assert res2["indexed_count"] == 1

    finally:
        delete_repository_index(repo_id)


def test_chroma_incremental_indexing_updates(sample_function_chunk: FunctionChunk):
    repo_id = sample_function_chunk.repository_id
    try:
        index_function_chunks(repo_id, [sample_function_chunk], incremental=True)

        # Modify chunk signature hash and code
        updated_chunk = FunctionChunk(
            repository_id=sample_function_chunk.repository_id,
            function_id=sample_function_chunk.function_id,
            function_name="calculate_order_total",
            class_name="CheckoutService",
            file_path="services/checkout.py",
            source_code="def calculate_order_total(items: list, discount: float = 0.0): pass",
            start_line=10,
            end_line=12,
            signature_hash="new_signature_hash_v2",
            parameters=[{"name": "items", "type": "list"}],
            return_type="float",
        )

        # Index updated chunk
        res = index_function_chunks(repo_id, [updated_chunk], incremental=True)
        assert res["upserted_count"] == 1
        assert res["skipped_count"] == 0
        assert res["indexed_count"] == 1

    finally:
        delete_repository_index(repo_id)


def test_chroma_deletes_vectors_for_removed_functions():
    repo_id = str(uuid.uuid4())
    try:
        chunk_a = FunctionChunk(
            repository_id=repo_id,
            function_id="fn_A",
            function_name="func_a",
            class_name=None,
            file_path="a.py",
            source_code="def func_a(): pass",
            start_line=1,
            end_line=2,
            signature_hash="hash_a",
        )
        chunk_b = FunctionChunk(
            repository_id=repo_id,
            function_id="fn_B",
            function_name="func_b",
            class_name=None,
            file_path="b.py",
            source_code="def func_b(): pass",
            start_line=1,
            end_line=2,
            signature_hash="hash_b",
        )

        # Index both functions
        res1 = index_function_chunks(repo_id, [chunk_a, chunk_b], incremental=True)
        assert res1["indexed_count"] == 2

        # Re-index with only chunk_a (chunk_b removed from codebase)
        res2 = index_function_chunks(repo_id, [chunk_a], incremental=True)
        assert res2["deleted_count"] == 1
        assert res2["indexed_count"] == 1

    finally:
        delete_repository_index(repo_id)


# ---------------------------------------------------------------------------
# 4. Repository-Level Filtering & Cross-Workspace Isolation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_repository_level_filtering_and_workspace_isolation():
    repo_1 = str(uuid.uuid4())
    repo_2 = str(uuid.uuid4())

    try:
        chunk_1 = FunctionChunk(
            repository_id=repo_1,
            function_id="fn_secret_1",
            function_name="auth_process_secret_token",
            class_name=None,
            file_path="auth/secret.py",
            source_code="def auth_process_secret_token(): return 'secret_key'",
            start_line=1,
            end_line=3,
            signature_hash="hash_secret_1",
        )
        chunk_2 = FunctionChunk(
            repository_id=repo_2,
            function_id="fn_public_2",
            function_name="render_homepage_template",
            class_name=None,
            file_path="ui/views.py",
            source_code="def render_homepage_template(): pass",
            start_line=1,
            end_line=3,
            signature_hash="hash_home_2",
        )

        index_function_chunks(repo_1, [chunk_1])
        index_function_chunks(repo_2, [chunk_2])

        retriever = RetrievalService()

        # Query repo_1 for "homepage"
        results_1 = await retriever.retrieve(repository_id=repo_1, query="render homepage template")
        # Should NOT return chunk_2 from repo_2
        assert all(c.repository_id == repo_1 for c in results_1)
        assert not any(c.function_name == "render_homepage_template" for c in results_1)

        # Query repo_2 for "secret token"
        results_2 = await retriever.retrieve(repository_id=repo_2, query="auth process secret token")
        # Should NOT return chunk_1 from repo_1
        assert all(c.repository_id == repo_2 for c in results_2)
        assert not any(c.function_name == "auth_process_secret_token" for c in results_2)

    finally:
        delete_repository_index(repo_1)
        delete_repository_index(repo_2)


# ---------------------------------------------------------------------------
# 5. Retrieval Relevance & Filter Support
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_retrieval_relevance_and_filters():
    repo_id = str(uuid.uuid4())
    try:
        chunk_tax = FunctionChunk(
            repository_id=repo_id,
            function_id="fn_tax",
            function_name="calculate_sales_tax",
            class_name="TaxEngine",
            file_path="billing/tax.py",
            source_code="def calculate_sales_tax(amount: float) -> float:\n    return amount * 0.08",
            start_line=5,
            end_line=7,
            signature_hash="hash_tax",
        )
        chunk_email = FunctionChunk(
            repository_id=repo_id,
            function_id="fn_email",
            function_name="send_welcome_email",
            class_name="Mailer",
            file_path="notifications/mailer.py",
            source_code="def send_welcome_email(user_email: str) -> bool:\n    return True",
            start_line=12,
            end_line=14,
            signature_hash="hash_email",
        )

        index_function_chunks(repo_id, [chunk_tax, chunk_email])
        retriever = RetrievalService()

        # Search query matching tax
        results = await retriever.retrieve(repository_id=repo_id, query="how to calculate sales tax")
        assert len(results) >= 1
        assert results[0].function_name == "calculate_sales_tax"
        assert results[0].relevance_score > 0.0

        # Filter by file_path
        results_filtered = await retriever.retrieve(
            repository_id=repo_id,
            query="calculate sales tax",
            file_filter="notifications/mailer.py",
        )
        assert len(results_filtered) == 0 or results_filtered[0].file_path == "notifications/mailer.py"

    finally:
        delete_repository_index(repo_id)


# ---------------------------------------------------------------------------
# 6. Grounded Answer Generation & Citation Correctness
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_grounded_answer_and_citation_correctness(db_session):
    repo_id = uuid.uuid4()
    repo = Repository(
        id=repo_id,
        name="ecommerce-backend",
        git_url="https://github.com/company/ecommerce-backend.git",
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        status=RepositoryStatus.READY,
        function_count=1,
    )
    db_session.add(repo)

    fn_id = uuid.uuid4()
    fn = Function(
        id=fn_id,
        repository_id=repo_id,
        name="charge_card",
        file_path="payments/gateway.py",
        signature_hash="charge_hash_1",
        parameters=[{"name": "token", "type": "str"}, {"name": "amount_cents", "type": "int"}],
        return_type="bool",
        line_start=45,
        line_end=58,
        source_snippet="def charge_card(token: str, amount_cents: int) -> bool:\n    return True\n",
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn)
    await db_session.commit()

    # Index into Chroma
    chunk = FunctionChunk(
        repository_id=str(repo_id),
        function_id=str(fn_id),
        function_name=fn.name,
        class_name="PaymentGateway",
        file_path=fn.file_path,
        source_code=fn.source_snippet,
        start_line=fn.line_start,
        end_line=fn.line_end,
        signature_hash=fn.signature_hash,
        parameters=fn.parameters,
        return_type=fn.return_type,
    )
    index_function_chunks(str(repo_id), [chunk])

    try:
        service = QAService()
        session, citations = await service.answer_question(
            repository_id=str(repo_id),
            question="What parameters does charge_card accept?",
            db=db_session,
        )

        assert session is not None
        assert session.answer != ""
        assert len(citations) >= 1

        # Check Citation formatting and correctness
        cit = citations[0]
        assert cit.file_path == "payments/gateway.py"
        assert cit.line_start == 45
        assert cit.line_end == 58
        assert cit.relevance_score is not None

        # Format citation string
        retrieved_chunk = RetrievedChunk(
            function_id=str(fn_id),
            repository_id=str(repo_id),
            function_name=fn.name,
            class_name="PaymentGateway",
            file_path=fn.file_path,
            line_start=fn.line_start,
            line_end=fn.line_end,
            relevance_score=0.92,
            document_text="",
            source_snippet=fn.source_snippet,
        )
        cit_str = format_citation_string(retrieved_chunk)
        assert cit_str == "payments/gateway.py  PaymentGateway.charge_card()  Lines 45-58"

    finally:
        delete_repository_index(str(repo_id))


# ---------------------------------------------------------------------------
# 7. Unsupported Question Handling & Insufficient Evidence
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_unsupported_question_insufficient_evidence(db_session):
    repo_id = uuid.uuid4()
    repo = Repository(
        id=repo_id,
        name="empty-repo",
        git_url="https://github.com/company/empty-repo.git",
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        status=RepositoryStatus.READY,
        function_count=0,
    )
    db_session.add(repo)
    await db_session.commit()

    service = QAService()
    session, citations = await service.answer_question(
        repository_id=str(repo_id),
        question="How do I configure quantum encryption in this repo?",
        db=db_session,
    )

    assert session is not None
    assert session.retrieval_confidence == "LOW"
    assert "insufficient evidence" in session.answer.lower()
    # Zero citations for completely ungrounded question
    assert len(citations) == 0


# ---------------------------------------------------------------------------
# 8. LLM Failure Resilience
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_llm_failure_graceful_deterministic_fallback(db_session):
    repo_id = uuid.uuid4()
    repo = Repository(
        id=repo_id,
        name="resilience-repo",
        git_url="https://github.com/company/resilience-repo.git",
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        status=RepositoryStatus.READY,
        function_count=1,
    )
    db_session.add(repo)
    await db_session.commit()

    chunk = FunctionChunk(
        repository_id=str(repo_id),
        function_id="fn_resilient",
        function_name="process_item",
        class_name=None,
        file_path="process.py",
        source_code="def process_item(item_id: str) -> bool: return True",
        start_line=1,
        end_line=2,
        signature_hash="hash_p",
    )
    index_function_chunks(str(repo_id), [chunk])

    try:
        # Mock LLM provider that raises LLMError
        mock_failing_client = AsyncMock()
        mock_failing_client.generate.side_effect = LLMError("Rate limit / upstream failure")

        service = QAService(llm_client=mock_failing_client)
        session, citations = await service.answer_question(
            repository_id=str(repo_id),
            question="What is process_item?",
            db=db_session,
        )

        # Must fall back gracefully to deterministic AST synthesis without failing
        assert session is not None
        assert "process_item" in session.answer
        assert len(citations) == 1
        assert citations[0].file_path == "process.py"

    finally:
        delete_repository_index(str(repo_id))


# ---------------------------------------------------------------------------
# 9. API Endpoints & History Integration Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_qa_api_complete_workflow(client, db_session):
    repo_id = uuid.uuid4()
    repo = Repository(
        id=repo_id,
        name="api-test-repo",
        git_url="https://github.com/company/api-test-repo.git",
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        status=RepositoryStatus.READY,
        function_count=1,
    )
    db_session.add(repo)

    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo_id,
        name="validate_token",
        file_path="auth/jwt.py",
        signature_hash="jwt_hash_1",
        parameters=[{"name": "token", "type": "str"}],
        return_type="dict",
        line_start=15,
        line_end=25,
        source_snippet="def validate_token(token: str) -> dict: return {}",
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn)
    await db_session.commit()

    try:
        # 1. Trigger Index API
        index_resp = await client.post(f"/api/v1/repositories/{repo_id}/index")
        assert index_resp.status_code == 200
        idx_data = index_resp.json()
        assert idx_data["status"] == "INDEXED"
        assert idx_data["indexed_count"] == 1

        # 2. Check Index Status API
        status_resp = await client.get(f"/api/v1/repositories/{repo_id}/index/status")
        assert status_resp.status_code == 200
        assert status_resp.json()["status"] == "INDEXED"
        assert status_resp.json()["indexed_functions_count"] == 1

        # 3. Post Question API
        qa_payload = {
            "repository_id": str(repo_id),
            "question": "Where is token validation implemented?",
        }
        ask_resp = await client.post("/api/v1/qa", json=qa_payload)
        assert ask_resp.status_code == 200
        qa_data = ask_resp.json()
        assert qa_data["question"] == qa_payload["question"]
        assert len(qa_data["citations"]) >= 1
        assert qa_data["citations"][0]["file_path"] == "auth/jwt.py"
        session_id = qa_data["id"]

        # 4. Fetch History via Query Param API
        hist_resp = await client.get(f"/api/v1/qa/history?repository_id={repo_id}")
        assert hist_resp.status_code == 200
        hist_data = hist_resp.json()
        assert hist_data["total"] >= 1
        assert hist_data["items"][0]["id"] == session_id

        # 5. Fetch History via Path Param API (Legacy compatibility)
        hist_path_resp = await client.get(f"/api/v1/qa/{repo_id}/history")
        assert hist_path_resp.status_code == 200
        assert hist_path_resp.json()["total"] >= 1

        # 6. Fetch Single Session API
        session_resp = await client.get(f"/api/v1/qa/{session_id}")
        assert session_resp.status_code == 200
        assert session_resp.json()["id"] == session_id
        assert len(session_resp.json()["citations"]) >= 1

    finally:
        delete_repository_index(str(repo_id))


# ---------------------------------------------------------------------------
# 10. Cross-Workspace Isolation at API Boundary
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_cross_workspace_isolation_api(client, db_session):
    other_user_id = uuid.uuid4()
    other_user = User(
        id=other_user_id,
        email="other@user.com",
        hashed_password="hash",
        full_name="Other User",
        role=UserRole.ENGINEER,
        is_active=True,
    )
    db_session.add(other_user)

    repo_b = Repository(
        id=uuid.uuid4(),
        name="private-repo-b",
        git_url="https://github.com/company/private-repo-b.git",
        owner_id=other_user_id,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo_b)
    await db_session.commit()

    # Engineer user attempting to query another engineer's repository
    engineer_user = User(
        id=uuid.UUID("22222222-2222-2222-2222-222222222222"),
        email="engineer@user.com",
        hashed_password="hash",
        full_name="Engineer User",
        role=UserRole.ENGINEER,
        is_active=True,
    )
    db_session.add(engineer_user)
    await db_session.commit()

    from app.main import app as fastapi_app
    from app.core.security import get_current_user_optional, get_current_active_user, get_current_user

    fastapi_app.dependency_overrides[get_current_user_optional] = lambda: engineer_user
    fastapi_app.dependency_overrides[get_current_active_user] = lambda: engineer_user
    fastapi_app.dependency_overrides[get_current_user] = lambda: engineer_user

    try:
        qa_payload = {
            "repository_id": str(repo_b.id),
            "question": "What is in private repo b?",
        }
        res = await client.post("/api/v1/qa", json=qa_payload)
        # Must enforce 403 Forbidden
        assert res.status_code == 403
    finally:
        fastapi_app.dependency_overrides.pop(get_current_user_optional, None)
        fastapi_app.dependency_overrides.pop(get_current_active_user, None)
        fastapi_app.dependency_overrides.pop(get_current_user, None)
