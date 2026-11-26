"""
Unit and integration tests for Documentation Critic and Verification Engine.
Verifies that fabricated parameters, types, defaults, exceptions, and unsupported claims
are flagged, confidence levels (HIGH, MEDIUM, LOW) are accurately calculated,
and workflow gates enforce review flags.
"""
import pytest
import pytest_asyncio
import uuid
from typing import Dict, Any

from app.services.ast_parser import FunctionFact, ParameterFact
from app.services.critic import (
    DocumentationCritic,
    CriticVerificationResult,
    parse_markdown_documentation,
    extract_call_kwargs_from_example,
)
from app.models.orm.critic_finding import ConfidenceLevel, CriticFinding
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import GeneratedDoc, DocStatus
from app.services.llm_client import LLMClient, MockLLMProvider


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def base_function_fact() -> FunctionFact:
    """Fixture providing a verified AST FunctionFact."""
    return FunctionFact(
        name="calculate_tax",
        file_path="billing/tax.py",
        class_name="TaxCalculator",
        parameters=[
            ParameterFact(
                name="amount",
                type_annotation="float",
                default_value=None,
                is_positional_only=False,
                is_keyword_only=False,
            ),
            ParameterFact(
                name="tax_rate",
                type_annotation="float",
                default_value="0.05",
                is_positional_only=False,
                is_keyword_only=True,
            ),
        ],
        return_type="float",
        existing_docstring=None,
        decorators=["@staticmethod"],
        line_start=10,
        line_end=16,
        is_async=False,
        is_method=True,
        source_snippet=(
            "    @staticmethod\n"
            "    def calculate_tax(amount: float, *, tax_rate: float = 0.05) -> float:\n"
            "        if amount < 0:\n"
            "            raise ValueError('Amount cannot be negative')\n"
            "        return amount * tax_rate\n"
        ),
        signature_hash="hash123",
        calls=["ValueError"],
    )


@pytest.fixture
def untyped_function_fact() -> FunctionFact:
    """Fixture providing an untyped function fact (missing type annotations)."""
    return FunctionFact(
        name="legacy_compute",
        file_path="legacy/compute.py",
        class_name=None,
        parameters=[
            ParameterFact(name="x", type_annotation=None, default_value=None),
            ParameterFact(name="y", type_annotation=None, default_value=None),
        ],
        return_type=None,
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=5,
        is_async=False,
        is_method=False,
        source_snippet="def legacy_compute(x, y):\n    return x + y\n",
        signature_hash="legacy123",
        calls=[],
    )


def build_markdown_doc(
    fn_name: str = "calculate_tax",
    description: str = "Calculates regional tax based on amount and rate.",
    params: str = (
        "| `amount` | `float` | *None* | The gross monetary amount. |\n"
        "| `tax_rate` | `float` | `0.05` | The applicable tax rate fraction. |"
    ),
    returns_type: str = "float",
    returns_desc: str = "Total tax amount calculated.",
    exceptions: str = "- **`ValueError`**: Raised when amount is negative.",
    usage_example: str = "calculate_tax(100.0, tax_rate=0.08)",
) -> str:
    """Helper to generate standardized Markdown documentation string."""
    return f"""# `{fn_name}`

## Description
{description}

## Parameters
| Parameter | Type | Default Value | Description |
| :--- | :--- | :--- | :--- |
{params}

## Returns
- **Return Type:** `{returns_type}`
- **Description:** {returns_desc}

## Exceptions
{exceptions}

## Usage Example
```python
{usage_example}
```
"""


# ---------------------------------------------------------------------------
# 1. Tests: Grounded / Accurate Documentation (HIGH Confidence)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_verified_documentation_produces_high_confidence(base_function_fact: FunctionFact):
    """Verifies that documentation matching AST facts receives HIGH confidence and zero unsupported claims."""
    critic = DocumentationCritic()
    markdown = build_markdown_doc()

    result: CriticVerificationResult = await critic.verify(base_function_fact, markdown)

    assert result.confidence == ConfidenceLevel.HIGH
    assert len(result.unsupported_claims) == 0
    assert result.deterministic_checks_passed is True
    assert result.total_claims > 0
    assert result.supported_claims_count == result.total_claims


# ---------------------------------------------------------------------------
# 2. Tests: Injected Fabricated Parameters
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_injected_fabricated_parameter_name_flagged(base_function_fact: FunctionFact):
    """Critic flags injected parameter name that does not exist in AST."""
    critic = DocumentationCritic()
    injected_params = (
        "| `amount` | `float` | *None* | The gross monetary amount. |\n"
        "| `tax_rate` | `float` | `0.05` | Tax rate. |\n"
        "| `currency` | `str` | `USD` | Injected fabricated currency parameter. |"
    )
    markdown = build_markdown_doc(params=injected_params)

    result = await critic.verify(base_function_fact, markdown)

    unsupported_claims = [c.claim for c in result.unsupported_claims]
    assert any("currency" in c for c in unsupported_claims)
    assert result.deterministic_checks_passed is False


# ---------------------------------------------------------------------------
# 3. Tests: Injected Fabricated Types
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_injected_fabricated_parameter_type_flagged(untyped_function_fact: FunctionFact):
    """Critic flags fabricated parameter type for an untyped function."""
    critic = DocumentationCritic()
    injected_params = (
        "| `x` | `int` | *None* | Injected int type when AST is untyped. |\n"
        "| `y` | `Unknown` | *None* | Unknown operand. |"
    )
    markdown = build_markdown_doc(
        fn_name="legacy_compute",
        params=injected_params,
        returns_type="Unknown",
        exceptions="*No exceptions explicitly raised.*",
        usage_example="legacy_compute(1, 2)",
    )

    result = await critic.verify(untyped_function_fact, markdown)

    unsupported = [c for c in result.unsupported_claims if "Parameter 'x'" in c.claim]
    assert len(unsupported) > 0
    assert "fabricated" in unsupported[0].explanation.lower()


@pytest.mark.asyncio
async def test_injected_mismatched_parameter_type_flagged(base_function_fact: FunctionFact):
    """Critic flags parameter type mismatch (e.g. str instead of float)."""
    critic = DocumentationCritic()
    injected_params = (
        "| `amount` | `str` | *None* | Mismatched string type. |\n"
        "| `tax_rate` | `float` | `0.05` | Tax rate. |"
    )
    markdown = build_markdown_doc(params=injected_params)

    result = await critic.verify(base_function_fact, markdown)

    unsupported = [c for c in result.unsupported_claims if "Parameter 'amount'" in c.claim]
    assert len(unsupported) > 0
    assert "Type mismatch" in unsupported[0].explanation


# ---------------------------------------------------------------------------
# 4. Tests: Injected Fabricated Defaults
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_injected_fabricated_default_value_flagged(base_function_fact: FunctionFact):
    """Critic flags fabricated default value for a parameter with no default in AST."""
    critic = DocumentationCritic()
    # In AST, 'amount' has default=None. Inject default=100.0
    injected_params = (
        "| `amount` | `float` | `100.0` | Injected default value. |\n"
        "| `tax_rate` | `float` | `0.05` | Tax rate. |"
    )
    markdown = build_markdown_doc(params=injected_params)

    result = await critic.verify(base_function_fact, markdown)

    unsupported = [c for c in result.unsupported_claims if "amount" in c.claim and "default" in c.claim]
    assert len(unsupported) > 0
    assert "fabricated" in unsupported[0].explanation.lower()


# ---------------------------------------------------------------------------
# 5. Tests: Injected Fabricated Return Type
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_injected_fabricated_return_type_flagged(untyped_function_fact: FunctionFact):
    """Critic flags fabricated return type for an unannotated function."""
    critic = DocumentationCritic()
    markdown = build_markdown_doc(
        fn_name="legacy_compute",
        params=(
            "| `x` | `Unknown` | *None* | First operand. |\n"
            "| `y` | `Unknown` | *None* | Second operand. |"
        ),
        returns_type="int",  # Fabricated return type
        exceptions="*No exceptions explicitly raised.*",
        usage_example="legacy_compute(1, 2)",
    )

    result = await critic.verify(untyped_function_fact, markdown)

    unsupported = [c for c in result.unsupported_claims if "Return type" in c.claim]
    assert len(unsupported) > 0
    assert "fabricated" in unsupported[0].explanation.lower()


# ---------------------------------------------------------------------------
# 6. Tests: Injected Fabricated Exceptions
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_injected_fabricated_exception_flagged(base_function_fact: FunctionFact):
    """Critic flags exceptions that have zero supporting evidence in code."""
    critic = DocumentationCritic()
    # Source code raises ValueError, but doc claims PaymentError and ZeroDivisionError
    injected_exceptions = (
        "- **`PaymentError`**: When payment fails.\n"
        "- **`ZeroDivisionError`**: When tax rate is zero."
    )
    markdown = build_markdown_doc(exceptions=injected_exceptions)

    result = await critic.verify(base_function_fact, markdown)

    unsupported_claims = [c.claim for c in result.unsupported_claims]
    assert "Raises PaymentError" in unsupported_claims
    assert "Raises ZeroDivisionError" in unsupported_claims


# ---------------------------------------------------------------------------
# 7. Tests: Injected Fabricated Usage Examples
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_injected_fabricated_usage_example_kwargs_flagged(base_function_fact: FunctionFact):
    """Critic flags usage example that passes non-existent keyword arguments."""
    critic = DocumentationCritic()
    # Injected argument 'discount_rate' does not exist in AST
    bad_example = "calculate_tax(100.0, discount_rate=0.1, tax_rate=0.05)"
    markdown = build_markdown_doc(usage_example=bad_example)

    result = await critic.verify(base_function_fact, markdown)

    unsupported = [c for c in result.unsupported_claims if "discount_rate" in c.claim]
    assert len(unsupported) > 0
    assert "does not exist in function signature" in unsupported[0].explanation


# ---------------------------------------------------------------------------
# 8. Tests: Injected Semantic Claims
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_injected_unsupported_behavior_claims_flagged(base_function_fact: FunctionFact):
    """Critic flags unsupported behavioral claims (e.g. database save or credit card processing)."""
    critic = DocumentationCritic()
    unsupported_desc = (
        "Calculates tax, charges the user's credit card via Stripe, and saves to database."
    )
    markdown = build_markdown_doc(description=unsupported_desc)

    result = await critic.verify(base_function_fact, markdown)

    unsupported_claims = [c.claim for c in result.unsupported_claims]
    assert any("Payment" in c or "Database" in c for c in unsupported_claims)


# ---------------------------------------------------------------------------
# 9. Tests: PRD Confidence Classification Rules
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_confidence_rules_prd_compliance():
    """
    Verifies PRD Confidence Classification:
    - HIGH: No unsupported claims (0).
    - MEDIUM: Unsupported claims below 15% of total claims.
    - LOW: Unsupported claims at or above 15%.
    """
    critic = DocumentationCritic()

    # Case 1: LOW confidence (e.g. 1 unsupported claim out of 5 total claims = 20% >= 15%)
    mock_fact = FunctionFact(
        name="test_fn",
        file_path="test.py",
        class_name=None,
        parameters=[ParameterFact(name="a", type_annotation="int", default_value=None)],
        return_type="int",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=3,
        is_async=False,
        is_method=False,
        source_snippet="def test_fn(a: int) -> int:\n    return a\n",
        signature_hash="s1",
        calls=[],
    )
    # Inject fabricated exception & wrong parameter type in small doc (2 unsupported out of ~8 claims = 25% >= 15% -> LOW)
    low_md = build_markdown_doc(
        fn_name="test_fn",
        params="| `a` | `str` | *None* | Operand with mismatched type. |",
        returns_type="int",
        exceptions="- **`PaymentError`**: Fabricated.",
        usage_example="test_fn('test')",
    )
    low_result = await critic.verify(mock_fact, low_md)
    assert low_result.confidence == ConfidenceLevel.LOW
    assert len(low_result.unsupported_claims) >= 2

    # Case 2: MEDIUM confidence (unsupported claims < 15%)
    # Construct a function with 10 parameters (yielding >= 20 total claims) and 1 minor unsupported claim
    many_params = [ParameterFact(name=f"p{i}", type_annotation="int", default_value="0") for i in range(10)]
    large_fact = FunctionFact(
        name="large_fn",
        file_path="large.py",
        class_name=None,
        parameters=many_params,
        return_type="int",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=15,
        is_async=False,
        is_method=False,
        source_snippet="def large_fn(...): return 1",
        signature_hash="large1",
        calls=[],
    )
    # Generate 10 valid parameters, 1 return type, and 1 fabricated exception
    # Total claims: ~22. Unsupported claims: 1. Ratio: 1/22 = 4.5% < 15% -> MEDIUM
    param_table_rows = "\n".join([f"| `p{i}` | `int` | `0` | Desc {i}. |" for i in range(10)])
    med_md = build_markdown_doc(
        fn_name="large_fn",
        params=param_table_rows,
        returns_type="int",
        exceptions="- **`UnloggedException`**: Fabricated.",
        usage_example="large_fn()",
    )
    med_result = await critic.verify(large_fact, med_md)
    assert med_result.confidence == ConfidenceLevel.MEDIUM
    assert len(med_result.unsupported_claims) == 1


# ---------------------------------------------------------------------------
# 10. Tests: Database Persistence & Workflow Gates (Publish vs Flag)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_workflow_gates_low_confidence_flags_function(
    db_session, base_function_fact: FunctionFact
):
    """
    Verifies that LOW confidence documentation:
    - Sets GeneratedDoc.status = DocStatus.REJECTED
    - Sets Function.status = FunctionStatus.FLAGGED
    - Stores CriticFinding with unsupported claims in database
    - Never silently publishes
    """
    repo_id = uuid.uuid4()
    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo_id,
        name=base_function_fact.name,
        file_path=base_function_fact.file_path,
        signature_hash=base_function_fact.signature_hash,
        parameters=[p.to_dict() for p in base_function_fact.parameters],
        return_type=base_function_fact.return_type,
        line_start=1,
        line_end=5,
        status=FunctionStatus.GENERATING,
    )
    db_session.add(fn)
    await db_session.commit()

    # Markdown containing heavily fabricated claims (Raises PaymentError, bad return type)
    bad_md = build_markdown_doc(
        returns_type="dict",  # Fabricated return type
        exceptions="- **`PaymentError`**: Fabricated payment exception.",  # Fabricated exception
    )

    doc = GeneratedDoc(
        id=uuid.uuid4(),
        function_id=fn.id,
        content_markdown=bad_md,
        model_used="claude-3-5-sonnet",
        status=DocStatus.DRAFT,
        version="1",
    )
    db_session.add(doc)
    await db_session.commit()

    critic = DocumentationCritic()
    finding, result = await critic.verify_and_save(doc, base_function_fact, db_session)
    await db_session.commit()

    # Verify finding stored in DB
    assert finding is not None
    assert finding.confidence == ConfidenceLevel.LOW
    assert len(finding.unsupported_claims) >= 2

    # Refresh Function and GeneratedDoc from DB
    await db_session.refresh(fn)
    await db_session.refresh(doc)

    # Enforce Gate Rules:
    # LOW documentation must be flagged for manual review. Never silently publish.
    assert fn.status == FunctionStatus.FLAGGED
    assert doc.status == DocStatus.REJECTED


@pytest.mark.asyncio
async def test_workflow_gates_high_confidence_allows_review(
    db_session, base_function_fact: FunctionFact
):
    """
    Verifies that HIGH confidence documentation:
    - Sets GeneratedDoc.status = DocStatus.VERIFIED
    - Sets Function.status = FunctionStatus.REVIEW (ready for engineer approval)
    """
    repo_id = uuid.uuid4()
    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo_id,
        name=base_function_fact.name,
        file_path=base_function_fact.file_path,
        signature_hash=base_function_fact.signature_hash,
        parameters=[p.to_dict() for p in base_function_fact.parameters],
        return_type=base_function_fact.return_type,
        line_start=1,
        line_end=5,
        status=FunctionStatus.GENERATING,
    )
    db_session.add(fn)
    await db_session.commit()

    # Clean, verified Markdown
    good_md = build_markdown_doc()

    doc = GeneratedDoc(
        id=uuid.uuid4(),
        function_id=fn.id,
        content_markdown=good_md,
        model_used="claude-3-5-sonnet",
        status=DocStatus.DRAFT,
        version="1",
    )
    db_session.add(doc)
    await db_session.commit()

    critic = DocumentationCritic()
    finding, result = await critic.verify_and_save(doc, base_function_fact, db_session)
    await db_session.commit()

    assert finding.confidence == ConfidenceLevel.HIGH

    await db_session.refresh(fn)
    await db_session.refresh(doc)

    # Enforce Gate Rules:
    # HIGH and MEDIUM proceed to review workflow
    assert fn.status == FunctionStatus.REVIEW
    assert doc.status == DocStatus.VERIFIED
