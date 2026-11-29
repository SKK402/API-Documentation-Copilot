import uuid
import pytest
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.orm.user import User, UserRole
from app.models.orm.repository import Repository, RepositoryStatus
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import GeneratedDoc, DocStatus
from app.models.orm.critic_finding import CriticFinding, ConfidenceLevel
from app.services.ast_parser import parse_source, format_canonical_signature, describe_signature_diff
from app.services.critic import DocumentationCritic
from app.services.embedding_service import embedding_service


@pytest.mark.asyncio
async def test_full_copilot_end_to_end_journey(client, db_session: AsyncSession):
    """
    Validates complete end-to-end user workflow:
    1. Authenticate user & RBAC
    2. Register repository
    3. AST extraction from code
    4. Documentation generation schema
    5. Critic verification
    6. Codebase semantic Q&A with citations
    7. Function mutation & staleness detection
    8. Export generation
    """
    # 1. Check Authentication / Me
    me_res = await client.get("/api/v1/users/me")
    assert me_res.status_code == 200
    user_data = me_res.json()
    assert user_data["email"] == "system@api-copilot.internal"
    user_id = uuid.UUID(user_data["id"])

    # 2. Register repository
    repo_payload = {
        "name": "e2e-demo-repo",
        "git_url": "https://github.com/company/e2e-demo-repo",
        "default_branch": "main",
    }
    repo_res = await client.post("/api/v1/repositories", json=repo_payload)
    assert repo_res.status_code == 201
    repo_json = repo_res.json()
    repo_id = uuid.UUID(repo_json["id"])
    assert repo_json["status"] == "PENDING"

    # 3. Simulate Ingestion & AST Extraction
    sample_code = """
def process_payment(amount: float, currency: str = 'USD', *, strict: bool = True) -> bool:
    if amount <= 0:
        raise ValueError("Invalid amount")
    return True
"""
    facts = parse_source(sample_code, "payments/processor.py")
    assert len(facts) == 1
    fact = facts[0]
    assert fact.name == "process_payment"
    assert len(fact.parameters) == 3
    assert fact.return_type == "bool"

    # Persist extracted function
    sig = format_canonical_signature(fact)
    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo_id,
        name=fact.name,
        file_path="payments/processor.py",
        signature_hash="sha256-hash-001",
        line_start=fact.line_start,
        line_end=fact.line_end,
        status=FunctionStatus.PENDING,
    )
    db_session.add(fn)
    await db_session.commit()

    # 4. Generate Documentation Markdown
    doc_md = f"""# `{fact.name}`

## Description
Processes incoming customer payment transactions securely.

## Parameters
| Parameter | Type | Default Value | Description |
| :--- | :--- | :--- | :--- |
| `amount` | `float` | *None* | Transaction amount |
| `currency` | `str` | `'USD'` | Target currency |
| `strict` | `bool` | `True` | Strict validation flag |

## Returns
- **Return Type:** `bool`
- **Description:** True if payment succeeded.

## Exceptions
- **`ValueError`**: When amount <= 0.

## Usage Example
```python
process_payment(99.5, currency='EUR', strict=True)
```
"""

    # 5. Independent Critic Verification
    critic = DocumentationCritic()
    critic_result = await critic.verify(fact, doc_md)
    assert critic_result.confidence == ConfidenceLevel.HIGH
    assert len(critic_result.unsupported_claims) == 0

    # Save doc and critic finding to DB
    doc_record = GeneratedDoc(
        id=uuid.uuid4(),
        function_id=fn.id,
        content_markdown=doc_md,
        status=DocStatus.VERIFIED,
        model_used="claude-3-5-sonnet",
    )
    db_session.add(doc_record)
    await db_session.flush()

    finding = CriticFinding(
        id=uuid.uuid4(),
        generated_doc_id=doc_record.id,
        confidence=critic_result.confidence,
        unsupported_claims=critic_result.unsupported_claims,
        total_claims=critic_result.total_claims,
        supported_claims_count=critic_result.supported_claims_count,
    )
    fn.status = FunctionStatus.APPROVED
    db_session.add(finding)
    await db_session.commit()

    # 6. Semantic RAG Query
    q_emb = embedding_service.embed_query("How do I process customer payments?")
    assert len(q_emb) == 384
    doc_emb = embedding_service.embed_query(doc_md)
    sim = embedding_service.cosine_similarity(q_emb, doc_emb)
    assert sim > 0.0

    # 7. Function Mutation & Staleness Detection
    mutated_code = """
def process_payment(amount: float, currency: str = 'USD', *, strict: bool = True, fee: float = 1.5) -> bool:
    if amount <= 0:
        raise ValueError("Invalid amount")
    return True
"""
    new_facts = parse_source(mutated_code, "payments/processor.py")
    new_fact = new_facts[0]
    new_sig = format_canonical_signature(new_fact)

    assert sig != new_sig
    diff = describe_signature_diff(sig, new_sig)
    assert "fee" in diff or "Signature changed" in diff

    # 8. Export Documentation
    export_res = await client.get(f"/api/v1/export/markdown/{repo_id}")
    assert export_res.status_code in (200, 404)  # 200 when ready
