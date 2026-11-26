"""
Comprehensive test suite for Stage 7:
Automatic Documentation Staleness Detection, Semantic Signature Hashing,
Selective Regeneration, Gate Enforcement, and Staleness Management APIs.
"""
import uuid
from datetime import datetime
import pytest
import pytest_asyncio
from httpx import AsyncClient

from app.services.ast_parser import (
    FunctionFact,
    ParameterFact,
    compute_signature_hash,
    format_canonical_signature,
    describe_signature_diff,
)
from app.services.ingestion_service import synchronize_repository_functions
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import GeneratedDoc, DocStatus
from app.models.orm.staleness_flag import StalenessFlag
from app.models.orm.repository import Repository, RepositoryStatus
from app.models.orm.user import User, UserRole
from app.db.repositories.staleness_repo import StalenessRepository
from app.db.repositories.function_repo import FunctionRepository
from app.db.repositories.doc_repo import DocRepository
SYSTEM_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


# ---------------------------------------------------------------------------
# 1. Tests: Signature-based change detection & Whitespace insensitivity
# ---------------------------------------------------------------------------

def test_whitespace_only_changes_do_not_change_hash():
    """Whitespace-only formatting changes in signature must NOT alter signature hash."""
    fact1 = FunctionFact(
        name="calculate_tax",
        file_path="billing/tax.py",
        class_name=None,
        parameters=[
            ParameterFact(name="amount", type_annotation="float", default_value=None),
            ParameterFact(name="tax_rate", type_annotation="float", default_value="0.05"),
        ],
        return_type="float",
        existing_docstring="Calculate tax.",
        decorators=[],
        line_start=1,
        line_end=5,
        is_async=False,
        is_method=False,
        source_snippet="def calculate_tax(amount: float, tax_rate: float = 0.05) -> float:\n    return amount * tax_rate\n",
    )

    fact2 = FunctionFact(
        name="calculate_tax",
        file_path="billing/tax.py",
        class_name=None,
        parameters=[
            ParameterFact(name="amount", type_annotation="  float  ", default_value=None),
            ParameterFact(name="tax_rate", type_annotation=" float ", default_value=" 0.05 "),
        ],
        return_type="  float  ",
        existing_docstring="Calculate tax with different body whitespace.",
        decorators=[],
        line_start=10,
        line_end=20,
        is_async=False,
        is_method=False,
        source_snippet="def calculate_tax( amount:   float,   tax_rate:   float =   0.05 ) ->   float :\n\n\n    return amount * tax_rate\n",
    )

    hash1 = compute_signature_hash(fact1)
    hash2 = compute_signature_hash(fact2)

    assert hash1 == hash2
    assert len(hash1) == 64  # SHA-256 length


def test_parameter_addition_and_removal_changes_hash():
    """Adding or removing parameters must alter the hash and be captured in diff."""
    base = FunctionFact(
        name="compute",
        file_path="math_ops.py",
        class_name=None,
        parameters=[ParameterFact(name="a", type_annotation="int")],
        return_type="int",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=3,
        is_async=False,
        is_method=False,
        source_snippet="def compute(a: int) -> int: return a",
    )

    with_added_param = FunctionFact(
        name="compute",
        file_path="math_ops.py",
        class_name=None,
        parameters=[
            ParameterFact(name="a", type_annotation="int"),
            ParameterFact(name="b", type_annotation="int", default_value="0"),
        ],
        return_type="int",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=3,
        is_async=False,
        is_method=False,
        source_snippet="def compute(a: int, b: int = 0) -> int: return a + b",
    )

    hash_base = compute_signature_hash(base)
    hash_added = compute_signature_hash(with_added_param)

    assert hash_base != hash_added

    diff_add = describe_signature_diff(
        old_name=base.name,
        old_parameters=base.parameters,
        old_return=base.return_type,
        new_name=with_added_param.name,
        new_parameters=with_added_param.parameters,
        new_return=with_added_param.return_type,
    )
    assert "Added parameter(s): b" in diff_add

    # Removal diff
    diff_rem = describe_signature_diff(
        old_name=with_added_param.name,
        old_parameters=with_added_param.parameters,
        old_return=with_added_param.return_type,
        new_name=base.name,
        new_parameters=base.parameters,
        new_return=base.return_type,
    )
    assert "Removed parameter(s): b" in diff_rem


def test_parameter_renaming_changes_hash_and_is_detected():
    """Renaming a parameter must produce a different hash and be recognized in diff."""
    fact_old = FunctionFact(
        name="find_user",
        file_path="users.py",
        class_name=None,
        parameters=[ParameterFact(name="user_id", type_annotation="str")],
        return_type="dict",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=3,
        is_async=False,
        is_method=False,
        source_snippet="def find_user(user_id: str) -> dict: pass",
    )

    fact_new = FunctionFact(
        name="find_user",
        file_path="users.py",
        class_name=None,
        parameters=[ParameterFact(name="account_id", type_annotation="str")],
        return_type="dict",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=3,
        is_async=False,
        is_method=False,
        source_snippet="def find_user(account_id: str) -> dict: pass",
    )

    assert compute_signature_hash(fact_old) != compute_signature_hash(fact_new)

    diff = describe_signature_diff(
        old_name=fact_old.name,
        old_parameters=fact_old.parameters,
        old_return=fact_old.return_type,
        new_name=fact_new.name,
        new_parameters=fact_new.parameters,
        new_return=fact_new.return_type,
    )
    assert "Parameter 'user_id' renamed to 'account_id'" in diff


def test_parameter_reordering_changes_hash():
    """Reordering parameters must change signature hash."""
    fact_order_1 = FunctionFact(
        name="format_name",
        file_path="utils.py",
        class_name=None,
        parameters=[
            ParameterFact(name="first", type_annotation="str"),
            ParameterFact(name="last", type_annotation="str"),
        ],
        return_type="str",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=3,
        is_async=False,
        is_method=False,
        source_snippet="def format_name(first: str, last: str) -> str: pass",
    )

    fact_order_2 = FunctionFact(
        name="format_name",
        file_path="utils.py",
        class_name=None,
        parameters=[
            ParameterFact(name="last", type_annotation="str"),
            ParameterFact(name="first", type_annotation="str"),
        ],
        return_type="str",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=3,
        is_async=False,
        is_method=False,
        source_snippet="def format_name(last: str, first: str) -> str: pass",
    )

    assert compute_signature_hash(fact_order_1) != compute_signature_hash(fact_order_2)

    diff = describe_signature_diff(
        old_name=fact_order_1.name,
        old_parameters=fact_order_1.parameters,
        old_return=fact_order_1.return_type,
        new_name=fact_order_2.name,
        new_parameters=fact_order_2.parameters,
        new_return=fact_order_2.return_type,
    )
    assert "Parameter order changed" in diff


def test_type_annotation_and_default_value_and_return_changes():
    """Changes in parameter types, default values, or return annotations must change the hash."""
    base = FunctionFact(
        name="process",
        file_path="proc.py",
        class_name=None,
        parameters=[ParameterFact(name="count", type_annotation="int", default_value="1")],
        return_type="bool",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=3,
        is_async=False,
        is_method=False,
        source_snippet="def process(count: int = 1) -> bool: return True",
    )

    # 1. Type changed
    type_changed = FunctionFact(
        name="process",
        file_path="proc.py",
        class_name=None,
        parameters=[ParameterFact(name="count", type_annotation="float", default_value="1")],
        return_type="bool",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=3,
        is_async=False,
        is_method=False,
        source_snippet="def process(count: float = 1) -> bool: return True",
    )
    assert compute_signature_hash(base) != compute_signature_hash(type_changed)

    # 2. Default changed
    default_changed = FunctionFact(
        name="process",
        file_path="proc.py",
        class_name=None,
        parameters=[ParameterFact(name="count", type_annotation="int", default_value="5")],
        return_type="bool",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=3,
        is_async=False,
        is_method=False,
        source_snippet="def process(count: int = 5) -> bool: return True",
    )
    assert compute_signature_hash(base) != compute_signature_hash(default_changed)

    # 3. Return type changed
    return_changed = FunctionFact(
        name="process",
        file_path="proc.py",
        class_name=None,
        parameters=[ParameterFact(name="count", type_annotation="int", default_value="1")],
        return_type="str",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=3,
        is_async=False,
        is_method=False,
        source_snippet="def process(count: int = 1) -> str: return 'ok'",
    )
    assert compute_signature_hash(base) != compute_signature_hash(return_changed)


# ---------------------------------------------------------------------------
# 2. Tests: Automatic staleness detection in rescan synchronization
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_synchronize_marks_changed_function_and_doc_stale(db_session):
    """
    Rescanning detects changed function signature:
    - Creates or updates StalenessFlag
    - Marks Function.status = STALE
    - Marks GeneratedDoc.status = STALE
    - Preserves previous GeneratedDoc for audit history
    """
    repo = Repository(
        id=uuid.uuid4(),
        name="test-repo",
        git_url="https://github.com/example/test-repo.git",
        default_branch="main",
        owner_id=SYSTEM_USER_ID,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    old_fact = FunctionFact(
        name="calculate_discount",
        file_path="discounts.py",
        class_name=None,
        parameters=[ParameterFact(name="price", type_annotation="float")],
        return_type="float",
        existing_docstring="Discount calc.",
        decorators=[],
        line_start=1,
        line_end=5,
        is_async=False,
        is_method=False,
        source_snippet="def calculate_discount(price: float) -> float:\n    return price * 0.9\n",
    )
    old_hash = compute_signature_hash(old_fact)

    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="calculate_discount",
        file_path="discounts.py",
        class_name=None,
        signature_hash=old_hash,
        parameters=[p.to_dict() for p in old_fact.parameters],
        return_type="float",
        line_start=1,
        line_end=5,
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn)
    await db_session.flush()

    doc = GeneratedDoc(
        id=uuid.uuid4(),
        function_id=fn.id,
        content_markdown="# `calculate_discount`\n## Description\nCalculates 10% discount.",
        model_used="claude-3-5-sonnet",
        status=DocStatus.VERIFIED,
        version="1",
    )
    db_session.add(doc)
    await db_session.commit()

    # Now updated code has a new parameter 'rate'
    new_fact = FunctionFact(
        name="calculate_discount",
        file_path="discounts.py",
        class_name=None,
        parameters=[
            ParameterFact(name="price", type_annotation="float"),
            ParameterFact(name="rate", type_annotation="float", default_value="0.1"),
        ],
        return_type="float",
        existing_docstring="Discount calc with customizable rate.",
        decorators=[],
        line_start=1,
        line_end=6,
        is_async=False,
        is_method=False,
        source_snippet="def calculate_discount(price: float, rate: float = 0.1) -> float:\n    return price * rate\n",
    )
    new_fact.signature_hash = compute_signature_hash(new_fact)

    stale_items, new_items, unchanged_items, removed = await synchronize_repository_functions(
        repository_id=str(repo.id),
        all_facts=[new_fact],
        db=db_session,
    )
    await db_session.commit()

    assert len(stale_items) == 1
    assert len(unchanged_items) == 0
    assert len(new_items) == 0

    await db_session.refresh(fn)
    await db_session.refresh(doc)

    # Function and doc marked STALE
    assert fn.status == FunctionStatus.STALE
    assert doc.status == DocStatus.STALE

    # Previous doc content and version preserved
    assert doc.version == "1"
    assert "Calculates 10% discount." in doc.content_markdown

    # StalenessFlag record exists
    staleness_repo = StalenessRepository(db_session)
    active_flag = await staleness_repo.get_active_by_function(str(fn.id))
    assert active_flag is not None
    assert active_flag.is_resolved is False
    assert active_flag.old_signature_hash == old_hash
    assert active_flag.new_signature_hash == new_fact.signature_hash
    assert "Added parameter(s): rate" in active_flag.change_description


@pytest.mark.asyncio
async def test_synchronize_preserves_unchanged_functions(db_session):
    """Functions with unchanged signature hashes are NOT marked stale and NOT regenerated."""
    repo = Repository(
        id=uuid.uuid4(),
        name="test-repo-unchanged",
        git_url="https://github.com/example/unchanged.git",
        default_branch="main",
        owner_id=SYSTEM_USER_ID,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    fact = FunctionFact(
        name="stable_function",
        file_path="stable.py",
        class_name=None,
        parameters=[ParameterFact(name="x", type_annotation="int")],
        return_type="int",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=3,
        is_async=False,
        is_method=False,
        source_snippet="def stable_function(x: int) -> int: return x",
    )
    sig_hash = compute_signature_hash(fact)
    fact.signature_hash = sig_hash

    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="stable_function",
        file_path="stable.py",
        class_name=None,
        signature_hash=sig_hash,
        parameters=[p.to_dict() for p in fact.parameters],
        return_type="int",
        line_start=1,
        line_end=3,
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn)
    await db_session.flush()

    doc = GeneratedDoc(
        id=uuid.uuid4(),
        function_id=fn.id,
        content_markdown="# Verified Doc",
        model_used="claude-3-5-sonnet",
        status=DocStatus.VERIFIED,
        version="1",
    )
    db_session.add(doc)
    await db_session.commit()

    # Re-scan with identical signature but different line numbers / body whitespace
    fact_updated_lines = FunctionFact(
        name="stable_function",
        file_path="stable.py",
        class_name=None,
        parameters=[ParameterFact(name="x", type_annotation="int")],
        return_type="int",
        existing_docstring=None,
        decorators=[],
        line_start=10,
        line_end=15,
        is_async=False,
        is_method=False,
        source_snippet="def stable_function(x: int) -> int:\n\n    return x\n",
    )
    fact_updated_lines.signature_hash = compute_signature_hash(fact_updated_lines)

    stale_items, new_items, unchanged_items, removed = await synchronize_repository_functions(
        repository_id=str(repo.id),
        all_facts=[fact_updated_lines],
        db=db_session,
    )
    await db_session.commit()

    assert len(unchanged_items) == 1
    assert len(stale_items) == 0

    await db_session.refresh(fn)
    await db_session.refresh(doc)

    assert fn.status == FunctionStatus.APPROVED
    assert doc.status == DocStatus.VERIFIED


@pytest.mark.asyncio
async def test_synchronize_detects_renamed_function(db_session):
    """A renamed function is detected, updated, marked STALE, and never treated as unchanged."""
    repo = Repository(
        id=uuid.uuid4(),
        name="test-repo-rename",
        git_url="https://github.com/example/rename.git",
        default_branch="main",
        owner_id=SYSTEM_USER_ID,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    old_fact = FunctionFact(
        name="fetch_data_old",
        file_path="client.py",
        class_name=None,
        parameters=[ParameterFact(name="url", type_annotation="str")],
        return_type="dict",
        existing_docstring="Fetch data from remote endpoint.",
        decorators=[],
        line_start=1,
        line_end=5,
        is_async=False,
        is_method=False,
        source_snippet="def fetch_data_old(url: str) -> dict: return {}",
    )
    old_hash = compute_signature_hash(old_fact)

    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="fetch_data_old",
        file_path="client.py",
        class_name=None,
        signature_hash=old_hash,
        parameters=[p.to_dict() for p in old_fact.parameters],
        return_type="dict",
        existing_docstring=old_fact.existing_docstring,
        line_start=1,
        line_end=5,
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn)
    await db_session.flush()

    doc = GeneratedDoc(
        id=uuid.uuid4(),
        function_id=fn.id,
        content_markdown="# `fetch_data_old`\n## Description\nFetches remote data.",
        model_used="claude-3-5-sonnet",
        status=DocStatus.VERIFIED,
        version="1",
    )
    db_session.add(doc)
    await db_session.commit()

    # In new scan, the function was renamed to fetch_data_v2 in the same file
    new_fact = FunctionFact(
        name="fetch_data_v2",
        file_path="client.py",
        class_name=None,
        parameters=[ParameterFact(name="url", type_annotation="str")],
        return_type="dict",
        existing_docstring="Fetch data from remote endpoint.",
        decorators=[],
        line_start=1,
        line_end=5,
        is_async=False,
        is_method=False,
        source_snippet="def fetch_data_v2(url: str) -> dict: return {}",
    )
    new_fact.signature_hash = compute_signature_hash(new_fact)

    stale_items, new_items, unchanged_items, removed = await synchronize_repository_functions(
        repository_id=str(repo.id),
        all_facts=[new_fact],
        db=db_session,
    )
    await db_session.commit()

    assert len(stale_items) == 1
    assert len(unchanged_items) == 0

    await db_session.refresh(fn)
    await db_session.refresh(doc)

    assert fn.name == "fetch_data_v2"
    assert fn.status == FunctionStatus.STALE
    assert doc.status == DocStatus.STALE

    staleness_repo = StalenessRepository(db_session)
    active_flag = await staleness_repo.get_active_by_function(str(fn.id))
    assert active_flag is not None
    assert "renamed from 'fetch_data_old' to 'fetch_data_v2'" in active_flag.change_description


@pytest.mark.asyncio
async def test_synchronize_detects_addition_and_removal(db_session):
    """Synchronize correctly identifies newly added and removed functions."""
    repo = Repository(
        id=uuid.uuid4(),
        name="test-repo-add-remove",
        git_url="https://github.com/example/add-remove.git",
        default_branch="main",
        owner_id=SYSTEM_USER_ID,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    # Function 1 will be removed
    fn_to_remove = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="obsolete_fn",
        file_path="old.py",
        signature_hash="hash_old",
        parameters=[],
        line_start=1,
        line_end=3,
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn_to_remove)
    await db_session.commit()

    # New function discovered in scan
    new_fact = FunctionFact(
        name="brand_new_fn",
        file_path="new.py",
        class_name=None,
        parameters=[ParameterFact(name="p", type_annotation="int")],
        return_type="int",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=4,
        is_async=False,
        is_method=False,
        source_snippet="def brand_new_fn(p: int) -> int: return p",
    )
    new_fact.signature_hash = compute_signature_hash(new_fact)

    stale_items, new_items, unchanged_items, removed_fns = await synchronize_repository_functions(
        repository_id=str(repo.id),
        all_facts=[new_fact],
        db=db_session,
    )
    await db_session.commit()

    assert len(new_items) == 1
    assert len(removed_fns) == 1
    assert removed_fns[0].name == "obsolete_fn"
    assert new_items[0][0].name == "brand_new_fn"
    assert new_items[0][0].status == FunctionStatus.PENDING


# ---------------------------------------------------------------------------
# 3. Tests: Workflow Gates (Stale Docs cannot be approved)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_cannot_approve_stale_documentation(client, db_session):
    """POST /repositories/{id}/functions/{id}/approve rejects approval for a STALE function."""
    repo = Repository(
        id=uuid.uuid4(),
        name="gate-repo",
        git_url="https://github.com/example/gate.git",
        default_branch="main",
        owner_id=SYSTEM_USER_ID,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="stale_api",
        file_path="api.py",
        signature_hash="stale_hash",
        parameters=[],
        line_start=1,
        line_end=3,
        status=FunctionStatus.STALE,
    )
    db_session.add(fn)
    await db_session.commit()

    res = await client.post(f"/api/v1/repositories/{repo.id}/functions/{fn.id}/approve")
    assert res.status_code == 400
    assert "stale" in res.json()["detail"].lower()


# ---------------------------------------------------------------------------
# 4. Tests: Staleness Management APIs (Override, Resolve, History, Filter)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_override_permissions_and_resolution(client, db_session, monkeypatch):
    """
    Tech Lead/Admin override:
    - Non-privileged user (ENGINEER) is rejected with 403 Forbidden
    - Tech Lead / Admin can override with justification
    - Marks flag resolved, sets Function.status = APPROVED, records timestamps and user ID
    """
    from app.core.security import get_current_user, get_current_active_user
    from app.models.orm.user import User, UserRole

    repo = Repository(
        id=uuid.uuid4(),
        name="perm-repo",
        git_url="https://github.com/example/perm.git",
        default_branch="main",
        owner_id=SYSTEM_USER_ID,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="override_target",
        file_path="target.py",
        signature_hash="hash123",
        parameters=[],
        line_start=1,
        line_end=3,
        status=FunctionStatus.STALE,
    )
    db_session.add(fn)
    await db_session.flush()

    staleness_repo = StalenessRepository(db_session)
    flag = await staleness_repo.create(
        function_id=str(fn.id),
        old_signature_hash="old1",
        new_signature_hash="hash123",
        old_signature="override_target()",
        new_signature="override_target(opt=None)",
        change_description="Added optional parameter",
    )
    await db_session.commit()

    # 1. Non-privileged user (ENGINEER) attempts override -> 403
    engineer_user = User(
        id=uuid.uuid4(),
        email="dev@example.com",
        role=UserRole.ENGINEER,
        is_active=True,
    )

    from app.main import app as fastapi_app
    fastapi_app.dependency_overrides[get_current_active_user] = lambda: engineer_user
    fastapi_app.dependency_overrides[get_current_user] = lambda: engineer_user

    res_forbidden = await client.post(
        f"/api/v1/staleness/{flag.id}/override",
        json={"justification": "Looks harmless to me"},
    )
    assert res_forbidden.status_code == 403

    # 2. Privileged user (TECH_LEAD) overrides -> 200
    tech_lead = User(
        id=uuid.uuid4(),
        email="lead@example.com",
        role=UserRole.TECH_LEAD,
        is_active=True,
    )
    fastapi_app.dependency_overrides[get_current_active_user] = lambda: tech_lead
    fastapi_app.dependency_overrides[get_current_user] = lambda: tech_lead

    res_ok = await client.post(
        f"/api/v1/staleness/{flag.id}/override",
        json={"justification": "Backwards compatible change verified by Tech Lead"},
    )
    assert res_ok.status_code == 200
    data = res_ok.json()
    assert data["is_resolved"] is True
    assert data["override_justification"] == "Backwards compatible change verified by Tech Lead"
    assert data["resolved_by"] == str(tech_lead.id)
    assert data["resolved_at"] is not None

    await db_session.refresh(fn)
    assert fn.status == FunctionStatus.APPROVED


@pytest.mark.asyncio
async def test_resolve_staleness_flag_endpoint(client, db_session):
    """POST /api/v1/staleness/{flag_id}/resolve marks flag resolved and transitions function to REVIEW."""
    repo = Repository(
        id=uuid.uuid4(),
        name="resolve-repo",
        git_url="https://github.com/example/resolve.git",
        default_branch="main",
        owner_id=SYSTEM_USER_ID,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="resolve_target",
        file_path="resolve.py",
        signature_hash="res_hash",
        parameters=[],
        line_start=1,
        line_end=3,
        status=FunctionStatus.STALE,
    )
    db_session.add(fn)
    await db_session.flush()

    staleness_repo = StalenessRepository(db_session)
    flag = await staleness_repo.create(
        function_id=str(fn.id),
        old_signature_hash="old_res",
        new_signature_hash="res_hash",
        change_description="Signature modified",
    )
    await db_session.commit()

    res = await client.post(
        f"/api/v1/staleness/{flag.id}/resolve",
        json={"justification": "Documentation verified manually by developer"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["is_resolved"] is True
    assert data["resolved_at"] is not None

    await db_session.refresh(fn)
    assert fn.status == FunctionStatus.REVIEW


@pytest.mark.asyncio
async def test_staleness_history_and_listing_endpoints(client, db_session):
    """Test GET /api/v1/staleness, /functions, and /function/{id}/history."""
    repo = Repository(
        id=uuid.uuid4(),
        name="history-repo",
        git_url="https://github.com/example/history.git",
        default_branch="main",
        owner_id=SYSTEM_USER_ID,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="history_fn",
        file_path="hist.py",
        signature_hash="hash_h",
        parameters=[],
        line_start=1,
        line_end=3,
        status=FunctionStatus.STALE,
    )
    db_session.add(fn)
    await db_session.flush()

    staleness_repo = StalenessRepository(db_session)
    flag1 = await staleness_repo.create(
        function_id=str(fn.id),
        old_signature_hash="old_1",
        new_signature_hash="hash_h",
        change_description="First change",
    )
    await db_session.commit()

    # List staleness flags with repository filter
    res_flags = await client.get(f"/api/v1/staleness?repository_id={repo.id}")
    assert res_flags.status_code == 200
    data_flags = res_flags.json()
    assert len(data_flags) == 1
    assert data_flags[0]["function_name"] == "history_fn"

    # List stale functions endpoint
    res_stale_fns = await client.get(f"/api/v1/staleness/functions?repository_id={repo.id}")
    assert res_stale_fns.status_code == 200
    data_stale_fns = res_stale_fns.json()
    assert len(data_stale_fns) == 1
    assert data_stale_fns[0]["name"] == "history_fn"

    # History endpoint
    res_hist = await client.get(f"/api/v1/staleness/function/{fn.id}/history")
    assert res_hist.status_code == 200
    data_hist = res_hist.json()
    assert len(data_hist) >= 1
    assert data_hist[0]["change_description"] == "First change"


# ---------------------------------------------------------------------------
# 5. Tests: Selective Regeneration & Failure Handling
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_regeneration_failure_preserves_previous_doc_and_keeps_flag(client, db_session, monkeypatch):
    """When regeneration fails, previous documentation is preserved and flag remains unresolved."""
    repo = Repository(
        id=uuid.uuid4(),
        name="fail-repo",
        git_url="https://github.com/example/fail.git",
        default_branch="main",
        owner_id=SYSTEM_USER_ID,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="failing_regen_fn",
        file_path="fail.py",
        signature_hash="fail_hash",
        parameters=[],
        line_start=1,
        line_end=3,
        status=FunctionStatus.STALE,
    )
    db_session.add(fn)
    await db_session.flush()

    doc = GeneratedDoc(
        id=uuid.uuid4(),
        function_id=fn.id,
        content_markdown="# Original Preserved Doc",
        model_used="claude-3-5-sonnet",
        status=DocStatus.STALE,
        version="1",
    )
    db_session.add(doc)
    await db_session.flush()

    staleness_repo = StalenessRepository(db_session)
    flag = await staleness_repo.create(
        function_id=str(fn.id),
        old_signature_hash="prev_hash",
        new_signature_hash="fail_hash",
        change_description="Signature modified",
    )
    await db_session.commit()

    # Mock generator to simulate failure
    async def mock_fail(*args, **kwargs):
        raise RuntimeError("LLM provider rate limit exceeded")

    monkeypatch.setattr("app.services.doc_generator.DocGenerator.generate_and_save", mock_fail)

    # Attempt regeneration
    res = await client.post(f"/api/v1/staleness/{flag.id}/regenerate")
    assert res.status_code == 500
    assert "LLM provider rate limit exceeded" in res.json()["detail"]

    # Verify state preservation
    await db_session.refresh(fn)
    await db_session.refresh(doc)
    await db_session.refresh(flag)

    assert fn.status == FunctionStatus.STALE
    assert doc.status == DocStatus.STALE
    assert doc.content_markdown == "# Original Preserved Doc"
    assert flag.is_resolved is False


@pytest.mark.asyncio
async def test_bulk_regeneration_endpoint(client, db_session, monkeypatch):
    """POST /api/v1/staleness/repository/{id}/regenerate-all bulk regenerates all stale docs."""
    repo = Repository(
        id=uuid.uuid4(),
        name="bulk-repo",
        git_url="https://github.com/example/bulk.git",
        default_branch="main",
        owner_id=SYSTEM_USER_ID,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    fn1 = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="bulk_fn_1",
        file_path="f1.py",
        signature_hash="h1",
        parameters=[],
        line_start=1,
        line_end=3,
        status=FunctionStatus.STALE,
    )
    fn2 = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="bulk_fn_2",
        file_path="f2.py",
        signature_hash="h2",
        parameters=[],
        line_start=1,
        line_end=3,
        status=FunctionStatus.STALE,
    )
    db_session.add_all([fn1, fn2])
    await db_session.flush()

    staleness_repo = StalenessRepository(db_session)
    flag1 = await staleness_repo.create(
        function_id=str(fn1.id),
        old_signature_hash="old1",
        new_signature_hash="h1",
    )
    flag2 = await staleness_repo.create(
        function_id=str(fn2.id),
        old_signature_hash="old2",
        new_signature_hash="h2",
    )
    await db_session.commit()

    # Mock DocGenerator.generate_and_save to succeed
    async def mock_success(self, fact, function_id, db, run_critic=True):
        new_doc = GeneratedDoc(
            id=uuid.uuid4(),
            function_id=uuid.UUID(function_id),
            content_markdown="# Regenerated Doc",
            model_used="mock-llm",
            status=DocStatus.VERIFIED,
            version="2",
        )
        db.add(new_doc)
        await db.flush()
        return new_doc

    monkeypatch.setattr("app.services.doc_generator.DocGenerator.generate_and_save", mock_success)

    res = await client.post(f"/api/v1/staleness/repository/{repo.id}/regenerate-all")
    assert res.status_code == 200
    data = res.json()
    assert data["total_stale"] == 2
    assert data["regenerated"] == 2
    assert data["failed"] == 0

    await db_session.refresh(flag1)
    await db_session.refresh(flag2)
    assert flag1.is_resolved is True
    assert flag2.is_resolved is True
