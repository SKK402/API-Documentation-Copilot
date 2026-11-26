"""
Tests for Grounded AI Documentation Generation Engine.
Verifies AST fact grounding, schema validation, timeout/rate-limit handling,
rejection of hallucinations, and expected Markdown sections.
"""
import json
import pytest
import pytest_asyncio
import uuid
from typing import Dict, Any

from app.services.ast_parser import FunctionFact, ParameterFact
from app.services.prompt_builder import PromptBuilder, SYSTEM_PROMPT
from app.services.llm_client import (
    LLMClient,
    BaseLLMProvider,
    LLMResponse,
    LLMError,
    LLMTimeoutError,
    LLMRateLimitError,
    LLMAuthError,
    LLMConnectionError,
    MockLLMProvider,
)
from app.services.doc_generator import (
    DocGenerator,
    DocValidationError,
    DocGenerationError,
    GeneratedDocSchema,
    ParameterDoc,
    ExceptionDoc,
    validate_grounding,
    render_documentation_markdown,
    extract_json_object,
)
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import GeneratedDoc, DocStatus


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_function_fact() -> FunctionFact:
    """Fixture providing a fully-typed AST FunctionFact."""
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
        existing_docstring="Calculates regional tax for given amount.",
        decorators=["@staticmethod"],
        line_start=15,
        line_end=28,
        is_async=False,
        is_method=True,
        source_snippet=(
            "    @staticmethod\n"
            "    def calculate_tax(amount: float, *, tax_rate: float = 0.05) -> float:\n"
            "        if amount < 0:\n"
            "            raise ValueError('Amount cannot be negative')\n"
            "        return amount * tax_rate\n"
        ),
        signature_hash="abc123hash",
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


# ---------------------------------------------------------------------------
# 1. Tests: The prompt contains extracted structured facts
# ---------------------------------------------------------------------------

def test_prompt_contains_extracted_structured_facts(sample_function_fact: FunctionFact):
    """Verifies that prompt builder embeds all deterministic AST facts."""
    system_prompt, user_prompt = PromptBuilder.build_prompt(sample_function_fact)

    # Verify critical system prompt grounding instruction
    assert "AST-EXTRACTED FACTS ARE THE ABSOLUTE SOURCE OF TRUTH" in system_prompt
    assert "Never invent parameter names" in system_prompt
    assert "Never invent parameter types" in system_prompt
    assert "Never invent default values" in system_prompt
    assert "Never invent return types" in system_prompt

    # Verify function name and location in user prompt
    assert "Function Name: calculate_tax" in user_prompt
    assert "Class Name: TaxCalculator" in user_prompt
    assert "File Path: billing/tax.py" in user_prompt
    assert "Return Type: float" in user_prompt
    assert "@staticmethod" in user_prompt

    # Verify parameters and default values are structured in prompt
    assert '"name": "amount"' in user_prompt
    assert '"type": "float"' in user_prompt
    assert '"name": "tax_rate"' in user_prompt
    assert '"default": "0.05"' in user_prompt

    # Verify source snippet is enclosed as context only
    assert "def calculate_tax" in user_prompt
    assert "DO NOT use this to alter or guess the function signature" in user_prompt


# ---------------------------------------------------------------------------
# 2. Tests: Missing types remain unknown
# ---------------------------------------------------------------------------

def test_missing_types_remain_unknown_in_prompt(untyped_function_fact: FunctionFact):
    """Verifies unannotated parameters and return types are presented as 'Unknown'."""
    _, user_prompt = PromptBuilder.build_prompt(untyped_function_fact)

    assert "Return Type: Unknown" in user_prompt
    assert '"type": "Unknown"' in user_prompt
    assert '"name": "x"' in user_prompt
    assert '"name": "y"' in user_prompt


def test_missing_types_accepted_when_marked_unknown(untyped_function_fact: FunctionFact):
    """Validation passes when model accurately identifies missing types as Unknown."""
    fact_dict = untyped_function_fact.to_dict()

    valid_doc = GeneratedDocSchema(
        function_name="legacy_compute",
        description="Computes sum of two values.",
        parameters=[
            ParameterDoc(name="x", type="Unknown", default=None, description="First operand"),
            ParameterDoc(name="y", type="Unknown", default=None, description="Second operand"),
        ],
        return_type="Unknown",
        return_description="Result of addition",
        exceptions=[],
        usage_example="legacy_compute(1, 2)",
        unknown_fields=["Parameter 'x' type unannotated", "Parameter 'y' type unannotated"],
    )

    # Grounding check must succeed
    validate_grounding(fact_dict, valid_doc)

    # Render markdown and verify 'Unknown' is explicitly stated
    md = render_documentation_markdown(valid_doc, fact_dict)
    assert "`Unknown`" in md
    assert "- **Return Type:** `Unknown`" in md


def test_rejection_when_model_invents_missing_parameter_type(untyped_function_fact: FunctionFact):
    """Rejects output if the model hallucinates a parameter type for untyped AST parameter."""
    fact_dict = untyped_function_fact.to_dict()

    # Model hallucinates that x is an 'int' even though AST has no type annotation
    hallucinated_doc = GeneratedDocSchema(
        function_name="legacy_compute",
        description="Computes sum.",
        parameters=[
            ParameterDoc(name="x", type="int", default=None, description="Hallucinated int"),
            ParameterDoc(name="y", type="Unknown", default=None, description="Second operand"),
        ],
        return_type="Unknown",
    )

    with pytest.raises(DocValidationError) as exc_info:
        validate_grounding(fact_dict, hallucinated_doc)

    assert "Invented parameter type for 'x'" in str(exc_info.value)
    assert "must be 'Unknown'" in str(exc_info.value)


def test_rejection_when_model_invents_missing_return_type(untyped_function_fact: FunctionFact):
    """Rejects output if the model hallucinates a return type for untyped AST function."""
    fact_dict = untyped_function_fact.to_dict()

    # Model hallucinates return type 'int'
    hallucinated_doc = GeneratedDocSchema(
        function_name="legacy_compute",
        description="Computes sum.",
        parameters=[
            ParameterDoc(name="x", type="Unknown", default=None, description="x"),
            ParameterDoc(name="y", type="Unknown", default=None, description="y"),
        ],
        return_type="int",
    )

    with pytest.raises(DocValidationError) as exc_info:
        validate_grounding(fact_dict, hallucinated_doc)

    assert "Invented return type" in str(exc_info.value)
    assert "must be 'Unknown'" in str(exc_info.value)


# ---------------------------------------------------------------------------
# 3. Tests: Invalid LLM output is rejected
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_invalid_json_is_rejected(sample_function_fact: FunctionFact):
    """Verifies that non-JSON or broken output raises DocValidationError."""
    broken_provider = MockLLMProvider(
        custom_responder=lambda sys, usr: "Here is your documentation: def calculate_tax(): ..."
    )
    generator = DocGenerator(llm_client=LLMClient(provider=broken_provider))

    with pytest.raises(DocValidationError) as exc_info:
        await generator.generate_doc_for_fact(sample_function_fact)

    assert "Model output was not valid JSON" in str(exc_info.value)


@pytest.mark.asyncio
async def test_schema_validation_failure_is_rejected(sample_function_fact: FunctionFact):
    """Verifies that JSON missing required schema fields is rejected."""
    # Missing 'description'
    incomplete_json = json.dumps({
        "function_name": "calculate_tax",
        "parameters": [],
    })
    provider = MockLLMProvider(custom_responder=lambda s, u: incomplete_json)
    generator = DocGenerator(llm_client=LLMClient(provider=provider))

    with pytest.raises(DocValidationError) as exc_info:
        await generator.generate_doc_for_fact(sample_function_fact)

    assert "failed structured schema validation" in str(exc_info.value)


def test_rejection_of_hallucinated_parameter_name(sample_function_fact: FunctionFact):
    """Rejects documentation containing parameter names not present in AST."""
    fact_dict = sample_function_fact.to_dict()

    hallucinated_doc = GeneratedDocSchema(
        function_name="calculate_tax",
        description="Tax calculation.",
        parameters=[
            ParameterDoc(name="amount", type="float", default=None, description="Amount"),
            ParameterDoc(name="tax_rate", type="float", default="0.05", description="Rate"),
            ParameterDoc(name="currency", type="str", default="USD", description="Invented!"),
        ],
        return_type="float",
    )

    with pytest.raises(DocValidationError) as exc_info:
        validate_grounding(fact_dict, hallucinated_doc)

    assert "Invented parameter name 'currency'" in str(exc_info.value)


def test_rejection_of_omitted_parameter(sample_function_fact: FunctionFact):
    """Rejects documentation that omits required AST parameters."""
    fact_dict = sample_function_fact.to_dict()

    # Omitted tax_rate
    omitted_doc = GeneratedDocSchema(
        function_name="calculate_tax",
        description="Tax calculation.",
        parameters=[
            ParameterDoc(name="amount", type="float", default=None, description="Amount"),
        ],
        return_type="float",
    )

    with pytest.raises(DocValidationError) as exc_info:
        validate_grounding(fact_dict, omitted_doc)

    assert "Missing parameter 'tax_rate'" in str(exc_info.value)


def test_rejection_of_hallucinated_default_value(sample_function_fact: FunctionFact):
    """Rejects documentation that invents a default value for a parameter with no default in AST."""
    fact_dict = sample_function_fact.to_dict()

    # In AST, 'amount' has no default value. Model claims default is 100.0
    bad_default_doc = GeneratedDocSchema(
        function_name="calculate_tax",
        description="Tax calculation.",
        parameters=[
            ParameterDoc(name="amount", type="float", default="100.0", description="Amount"),
            ParameterDoc(name="tax_rate", type="float", default="0.05", description="Rate"),
        ],
        return_type="float",
    )

    with pytest.raises(DocValidationError) as exc_info:
        validate_grounding(fact_dict, bad_default_doc)

    assert "Invented default value for parameter 'amount'" in str(exc_info.value)


def test_rejection_of_unsupported_exception(sample_function_fact: FunctionFact):
    """Rejects documentation claiming exceptions that have zero evidence in source snippet."""
    fact_dict = sample_function_fact.to_dict()

    # Source code raises ValueError, but model claims ZeroDivisionError
    bad_exc_doc = GeneratedDocSchema(
        function_name="calculate_tax",
        description="Tax calculation.",
        parameters=[
            ParameterDoc(name="amount", type="float", default=None, description="Amount"),
            ParameterDoc(name="tax_rate", type="float", default="0.05", description="Rate"),
        ],
        return_type="float",
        exceptions=[
            ExceptionDoc(exception_type="ZeroDivisionError", condition="Divided by zero"),
        ],
    )

    with pytest.raises(DocValidationError) as exc_info:
        validate_grounding(fact_dict, bad_exc_doc)

    assert "Invented exception 'ZeroDivisionError'" in str(exc_info.value)


# ---------------------------------------------------------------------------
# 4. Tests: API failures are handled correctly
# ---------------------------------------------------------------------------

class TimeoutFailingProvider(BaseLLMProvider):
    """Provider that simulates timeouts."""
    def __init__(self, failure_count: int = 1):
        self.call_count = 0
        self.failure_count = failure_count

    async def generate(self, *args, **kwargs) -> LLMResponse:
        self.call_count += 1
        if self.call_count <= self.failure_count:
            raise LLMTimeoutError("Simulation: Gateway timeout")
        return LLMResponse(content="{}", model="mock")


class RateLimitFailingProvider(BaseLLMProvider):
    """Provider that simulates rate limits with eventual recovery."""
    def __init__(self, failure_count: int = 2):
        self.call_count = 0
        self.failure_count = failure_count

    async def generate(self, *args, **kwargs) -> LLMResponse:
        self.call_count += 1
        if self.call_count <= self.failure_count:
            raise LLMRateLimitError("Simulation: HTTP 429 Too Many Requests")
        return LLMResponse(
            content='{"function_name": "test", "description": "ok", "parameters": []}',
            model="mock",
        )


@pytest.mark.asyncio
async def test_api_timeout_exhaustion_raises_llm_timeout():
    """Client retries and ultimately raises LLMTimeoutError when timeouts persist."""
    provider = TimeoutFailingProvider(failure_count=5)
    client = LLMClient(provider=provider, max_retries=2, initial_backoff=0.01)

    with pytest.raises(LLMTimeoutError):
        await client.generate("system", "user")

    assert provider.call_count == 3  # Initial attempt + 2 retries


@pytest.mark.asyncio
async def test_api_rate_limit_backoff_and_recovery():
    """Client handles rate limits with backoff and recovers successfully when retries permit."""
    provider = RateLimitFailingProvider(failure_count=2)
    client = LLMClient(provider=provider, max_retries=3, initial_backoff=0.01)

    response = await client.generate("system", "user")
    assert response is not None
    assert provider.call_count == 3  # 2 failed attempts + 1 successful recovery


@pytest.mark.asyncio
async def test_api_auth_error_raised_without_retry():
    """Authentication errors are terminal and should not be retried."""
    class AuthFailingProvider(BaseLLMProvider):
        def __init__(self):
            self.call_count = 0
        async def generate(self, *args, **kwargs):
            self.call_count += 1
            raise LLMAuthError("Invalid API key")

    provider = AuthFailingProvider()
    client = LLMClient(provider=provider, max_retries=3)

    with pytest.raises(LLMAuthError):
        await client.generate("system", "user")

    assert provider.call_count == 1  # No retries on auth failure


@pytest.mark.asyncio
async def test_generator_handles_api_failure_gracefully(sample_function_fact: FunctionFact):
    """DocGenerator translates LLM errors into DocGenerationError."""
    provider = TimeoutFailingProvider(failure_count=10)
    generator = DocGenerator(llm_client=LLMClient(provider=provider, max_retries=1, initial_backoff=0.01))

    with pytest.raises(DocGenerationError) as exc_info:
        await generator.generate_doc_for_fact(sample_function_fact)

    assert "LLM API failure for 'calculate_tax'" in str(exc_info.value)


# ---------------------------------------------------------------------------
# 5. Tests: Generated documentation contains expected sections
# ---------------------------------------------------------------------------

def test_generated_documentation_contains_all_expected_sections(sample_function_fact: FunctionFact):
    """
    Verifies that the generated markdown contains all 8 required sections:
    1. Function description.
    2. Parameter table.
    3. Parameter types.
    4. Default values.
    5. Return type.
    6. Return description when supported.
    7. Exceptions when supported by evidence.
    8. Usage examples when supported by evidence.
    """
    fact_dict = sample_function_fact.to_dict()

    valid_doc = GeneratedDocSchema(
        function_name="calculate_tax",
        description="Calculates standard regional tax based on transaction amount and percentage rate.",
        parameters=[
            ParameterDoc(
                name="amount",
                type="float",
                default=None,
                description="The gross monetary amount to be taxed.",
            ),
            ParameterDoc(
                name="tax_rate",
                type="float",
                default="0.05",
                description="The decimal tax rate percentage.",
            ),
        ],
        return_type="float",
        return_description="Total computed tax amount.",
        exceptions=[
            ExceptionDoc(
                exception_type="ValueError",
                condition="Raised when amount is strictly less than zero.",
            )
        ],
        usage_example="total_tax = TaxCalculator.calculate_tax(100.0, tax_rate=0.08)",
        unknown_fields=[],
    )

    # 1. Deterministic Grounding Verification
    validate_grounding(fact_dict, valid_doc)

    # 2. Render Markdown
    md = render_documentation_markdown(valid_doc, fact_dict)

    # SECTION 1: Function description
    assert "## Description" in md
    assert "Calculates standard regional tax based on transaction amount" in md

    # SECTION 2: Parameter table
    assert "## Parameters" in md
    assert "| Parameter | Type | Default Value | Description |" in md
    assert "`amount`" in md
    assert "`tax_rate`" in md

    # SECTION 3: Parameter types
    assert "`float`" in md

    # SECTION 4: Default values
    assert "`0.05`" in md
    assert "*None*" in md  # amount has no default

    # SECTION 5: Return type
    assert "## Returns" in md
    assert "- **Return Type:** `float`" in md

    # SECTION 6: Return description
    assert "- **Description:** Total computed tax amount." in md

    # SECTION 7: Exceptions when supported by evidence
    assert "## Exceptions" in md
    assert "- **`ValueError`**: Raised when amount is strictly less than zero." in md

    # SECTION 8: Usage examples when supported by evidence
    assert "## Usage Example" in md
    assert "```python" in md
    assert "TaxCalculator.calculate_tax(100.0, tax_rate=0.08)" in md


# ---------------------------------------------------------------------------
# 6. End-to-end Database Persistence and Generation Test
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_end_to_end_doc_generation_and_persistence(
    db_session, sample_function_fact: FunctionFact
):
    """Tests complete generation, grounding validation, and database storage in PostgreSQL/SQLite."""
    repo_id = uuid.uuid4()

    # Pre-populate Function in DB
    db_fn = Function(
        id=uuid.uuid4(),
        repository_id=repo_id,
        name=sample_function_fact.name,
        file_path=sample_function_fact.file_path,
        class_name=sample_function_fact.class_name,
        signature_hash=sample_function_fact.signature_hash,
        parameters=[p.to_dict() for p in sample_function_fact.parameters],
        return_type=sample_function_fact.return_type,
        existing_docstring=sample_function_fact.existing_docstring,
        decorators=sample_function_fact.decorators,
        line_start=sample_function_fact.line_start,
        line_end=sample_function_fact.line_end,
        is_async=sample_function_fact.is_async,
        is_method=sample_function_fact.is_method,
        source_snippet=sample_function_fact.source_snippet,
        status=FunctionStatus.PENDING,
    )
    db_session.add(db_fn)
    await db_session.commit()

    # Mock provider returning valid, grounded JSON
    valid_response_json = json.dumps({
        "function_name": "calculate_tax",
        "description": "Calculates tax accurately.",
        "parameters": [
            {"name": "amount", "type": "float", "default": None, "description": "Amount"},
            {"name": "tax_rate", "type": "float", "default": "0.05", "description": "Rate"},
        ],
        "return_type": "float",
        "return_description": "Tax result",
        "exceptions": [
            {"exception_type": "ValueError", "condition": "When amount is negative"}
        ],
        "usage_example": "calculate_tax(100.0)",
        "unknown_fields": [],
    })

    provider = MockLLMProvider(custom_responder=lambda s, u: valid_response_json)
    generator = DocGenerator(llm_client=LLMClient(provider=provider))

    # Generate and save
    saved_doc = await generator.generate_and_save(
        fact=sample_function_fact,
        function_id=str(db_fn.id),
        db=db_session,
    )

    assert saved_doc is not None
    assert saved_doc.function_id == db_fn.id
    assert saved_doc.status in (DocStatus.DRAFT, DocStatus.VERIFIED)
    assert "## Parameters" in saved_doc.content_markdown
    assert "Tax result" in saved_doc.content_markdown

    # Refresh function and verify status transitioned to REVIEW
    await db_session.refresh(db_fn)
    assert db_fn.status == FunctionStatus.REVIEW
