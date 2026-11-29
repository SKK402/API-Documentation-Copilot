"""
Documentation Generator Service — Generates strictly grounded, evidence-based
technical documentation from Tree-Sitter AST facts and source code evidence.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.repositories.doc_repo import DocRepository
from app.db.repositories.function_repo import FunctionRepository
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import DocStatus, GeneratedDoc
from app.services.ast_parser import FunctionFact
from app.services.llm_client import LLMClient, LLMError, LLMResponse
from app.services.prompt_builder import (
    PromptBuilder,
    _normalize_fact,
    build_signature_string,
    estimate_complexity,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class DocGenerationError(Exception):
    """Base exception for documentation generation errors."""
    pass


class DocValidationError(DocGenerationError):
    """Raised when generated doc violates schema or grounding constraints."""
    pass


# ---------------------------------------------------------------------------
# Structured Validation Schemas (Pydantic v2)
# ---------------------------------------------------------------------------

class ParameterDoc(BaseModel):
    """Structured documentation for a single function parameter."""
    name: str
    type: str = "Unknown"
    default: Optional[str] = None
    description: str = ""
    required: Optional[bool] = None
    constraints: Optional[str] = None


class ExceptionDoc(BaseModel):
    """Structured documentation for an exception raised with evidence."""
    exception_type: str
    condition: str


class GeneratedDocSchema(BaseModel):
    """Structured JSON schema for validated model documentation output."""
    function_name: str
    description: str
    overview: Optional[str] = None
    signature: Optional[str] = None
    parameters: List[ParameterDoc] = Field(default_factory=list)
    return_type: str = "Unknown"
    return_description: Optional[str] = None
    internal_logic: Optional[List[str]] = Field(default_factory=list)
    usage_example: Optional[str] = None
    edge_cases: Optional[List[str]] = Field(default_factory=list)
    exceptions: List[ExceptionDoc] = Field(default_factory=list)
    dependencies: Optional[List[str]] = Field(default_factory=list)
    side_effects: Optional[List[str]] = Field(default_factory=list)
    unknown_fields: List[str] = Field(default_factory=list)
    complexity_level: Optional[str] = "medium"


# ---------------------------------------------------------------------------
# Generation Result Container
# ---------------------------------------------------------------------------

@dataclass
class DocGenerationResult:
    """Result container for a documentation generation run."""
    function_id: Optional[str]
    function_name: str
    content_markdown: str
    structured_data: Dict[str, Any]
    model_used: str
    token_usage: Dict[str, int]
    cost_usd: float
    latency_seconds: float
    doc_id: Optional[str] = None
    status: str = "DRAFT"


# ---------------------------------------------------------------------------
# JSON Cleaning Utility
# ---------------------------------------------------------------------------

def extract_json_object(raw_text: str) -> str:
    """Extracts raw JSON object string from potential markdown code fences."""
    cleaned = raw_text.strip()
    # Remove ```json ... ``` or ``` ... ``` wrappers
    if "```" in cleaned:
        code_block_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned)
        if code_block_match:
            cleaned = code_block_match.group(1).strip()

    # Find boundaries of the outermost JSON object
    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        cleaned = cleaned[first_brace : last_brace + 1]

    return cleaned


# ---------------------------------------------------------------------------
# Grounding Validator
# ---------------------------------------------------------------------------

def validate_grounding(
    fact_dict: Dict[str, Any], doc: GeneratedDocSchema
) -> None:
    """
    Deterministically validates model output against AST source-of-truth facts.
    Rejects any hallucinations of parameter names, missing types, default values,
    return types, or unsupported exceptions.
    """
    # 1. Validate function name
    expected_fn_name = fact_dict.get("name", "")
    if doc.function_name != expected_fn_name:
        raise DocValidationError(
            f"Function name mismatch: expected '{expected_fn_name}', got '{doc.function_name}'"
        )

    # 2. Extract AST parameter ground truth
    raw_ast_params = fact_dict.get("parameters", [])
    ast_params_by_name: Dict[str, Dict[str, Any]] = {}
    for p in raw_ast_params:
        if isinstance(p, dict):
            ast_params_by_name[p.get("name", "")] = p
        elif hasattr(p, "name"):
            ast_params_by_name[p.name] = {
                "name": p.name,
                "type": getattr(p, "type_annotation", None),
                "default": getattr(p, "default_value", None),
            }

    doc_params_by_name = {p.name: p for p in doc.parameters}

    # 3. Grounding Rule: Never invent parameter names
    for doc_p_name in doc_params_by_name.keys():
        if doc_p_name not in ast_params_by_name:
            raise DocValidationError(
                f"Invented parameter name '{doc_p_name}'. Allowed AST parameters: {list(ast_params_by_name.keys())}"
            )

    # Check for missing parameters
    for ast_p_name in ast_params_by_name.keys():
        if ast_p_name not in doc_params_by_name:
            raise DocValidationError(
                f"Missing parameter '{ast_p_name}' in generated documentation."
            )

    # 4. Grounding Rule: Parameter types & missing types remain unknown
    for p_name, doc_p in doc_params_by_name.items():
        ast_p = ast_params_by_name[p_name]
        ast_type = ast_p.get("type") or ast_p.get("type_annotation")
        doc_type = (doc_p.type or "").strip()

        if not ast_type or ast_type in ("Unknown", "None", ""):
            # Type was not present in AST; model must label it Unknown
            if doc_type.lower() not in ("unknown", "none", "any", "unannotated", ""):
                raise DocValidationError(
                    f"Invented parameter type for '{p_name}': model claimed '{doc_p.type}', "
                    f"but AST source of truth has no type annotation (must be 'Unknown')."
                )
        else:
            # AST had a type; ensure model didn't contradict the ground truth
            ast_clean = ast_type.replace(" ", "")
            doc_clean = doc_type.replace(" ", "")
            if doc_clean.lower() != "unknown" and ast_clean.lower() not in doc_clean.lower():
                raise DocValidationError(
                    f"Parameter type mismatch for '{p_name}': AST has '{ast_type}', but model generated '{doc_p.type}'."
                )

    # 5. Grounding Rule: Never invent default values
    for p_name, doc_p in doc_params_by_name.items():
        ast_p = ast_params_by_name[p_name]
        ast_default = ast_p.get("default") or ast_p.get("default_value")
        doc_default = (doc_p.default or "").strip() if doc_p.default else None

        if not ast_default or ast_default in ("None", ""):
            if doc_default and doc_default.lower() not in ("none", "null", "none documented", ""):
                raise DocValidationError(
                    f"Invented default value for parameter '{p_name}': model claimed '{doc_p.default}', "
                    f"but AST source of truth has no default value."
                )

    # 6. Grounding Rule: Never invent return types
    ast_return = fact_dict.get("return_type")
    doc_return = (doc.return_type or "").strip()

    if not ast_return or ast_return in ("Unknown", "None", ""):
        if doc_return.lower() not in ("unknown", "none", "any", "unannotated", ""):
            raise DocValidationError(
                f"Invented return type: model claimed '{doc.return_type}', "
                f"but AST source of truth has no return type annotation (must be 'Unknown')."
            )

    # 7. Grounding Rule: Exceptions supported by evidence
    source_snippet = fact_dict.get("source_snippet", "")
    existing_docstring = fact_dict.get("existing_docstring") or ""
    calls = " ".join(fact_dict.get("calls", []))
    evidence_text = f"{source_snippet}\n{existing_docstring}\n{calls}"

    for exc in doc.exceptions:
        exc_name = exc.exception_type.strip()
        # Verify that the specific exception name appears in the code evidence
        if exc_name not in evidence_text:
            raise DocValidationError(
                f"Invented exception '{exc_name}': no evidence of this exception being raised, called, or documented in source snippet."
            )


# ---------------------------------------------------------------------------
# Documentation Quality & Completeness Validator
# ---------------------------------------------------------------------------

def validate_documentation_quality(
    doc: GeneratedDocSchema,
    fact_dict: Dict[str, Any],
    min_quality_score: float = 0.5,
) -> float:
    """
    Validates documentation completeness and quality adaptively without forcing arbitrary word counts.
    Returns calculated quality score between 0.0 and 1.0.
    Raises DocValidationError if quality falls below minimum threshold.
    """
    score = 0.0
    total_weights = 0.0

    # 1. Overview / Description completeness (weight 2.0)
    total_weights += 2.0
    desc = (doc.overview or doc.description or "").strip()
    if len(desc) >= 15:
        score += 2.0
    elif len(desc) > 0:
        score += 1.0

    # 2. Parameters quality (weight 2.0)
    total_weights += 2.0
    raw_params = fact_dict.get("parameters", [])
    if not raw_params:
        score += 2.0
    else:
        desc_count = sum(1 for p in doc.parameters if p.description and len(p.description.strip()) > 3)
        score += 2.0 * (desc_count / len(raw_params))

    # 3. Returns quality (weight 1.5)
    total_weights += 1.5
    if doc.return_type != "Unknown" or (doc.return_description and len(doc.return_description.strip()) > 3):
        score += 1.5
    else:
        score += 1.0

    # 4. Usage example quality (weight 1.5)
    total_weights += 1.5
    if doc.usage_example and len(doc.usage_example.strip()) > 5:
        score += 1.5
    elif estimate_complexity(fact_dict) == "simple":
        score += 1.5

    # 5. Logic & Error Handling (weight 1.0)
    total_weights += 1.0
    if doc.internal_logic or doc.exceptions or doc.edge_cases:
        score += 1.0
    elif estimate_complexity(fact_dict) == "simple":
        score += 1.0

    calculated_score = score / total_weights if total_weights > 0 else 1.0
    if calculated_score < min_quality_score:
        raise DocValidationError(
            f"Documentation failed quality/completeness validation (score {calculated_score:.2f} < {min_quality_score:.2f}). "
            f"Description or section explanations are insufficiently complete."
        )
    return calculated_score


# ---------------------------------------------------------------------------
# Markdown Renderer
# ---------------------------------------------------------------------------

def render_documentation_markdown(
    doc: GeneratedDocSchema, fact_dict: Dict[str, Any]
) -> str:
    """
    Renders structured, validated documentation into clean, GitHub-flavored Markdown
    containing all 10 required technical sections:
    1. Function Overview
    2. Function Signature
    3. Parameters Table (name, type, default, required, description)
    4. Return Value (type, description, conditions)
    5. Internal Logic / Implementation
    6. Usage Examples (with async syntax if applicable)
    7. Edge Cases
    8. Exceptions and Error Handling
    9. Dependencies and Related Functions
    10. Side Effects and Limitations
    """
    fn_name = doc.function_name
    class_name = fact_dict.get("class_name")
    full_name = f"{class_name}.{fn_name}" if class_name else fn_name
    file_path = fact_dict.get("file_path", "")
    line_start = fact_dict.get("line_start", "")
    line_end = fact_dict.get("line_end", "")
    is_async = fact_dict.get("is_async", False)

    # Signature
    signature = doc.signature or build_signature_string(fact_dict)
    overview_text = (doc.overview or doc.description).strip()

    lines: List[str] = [
        f"# `{full_name}`",
        "",
        f"**File:** `{file_path}` (Lines {line_start}–{line_end})  ",
        f"**Verified AST Signature:** `{fact_dict.get('signature_hash', '')[:12]}`",
        "",
        "## Function Overview",
        overview_text,
        "",
        "## Description",
        doc.description.strip(),
        "",
        "## Function Signature",
        "```python",
        signature,
        "```",
        f"- **Execution Mode:** {'Asynchronous (`async def`)' if is_async else 'Synchronous'}",
        f"- **Return Annotation:** `{doc.return_type}`",
        "",
        "## Parameters",
    ]

    # Parameters table with types, defaults, and descriptions
    if doc.parameters:
        lines.extend([
            "| Parameter | Type | Default Value | Description |",
            "| :--- | :--- | :--- | :--- |",
        ])
        for p in doc.parameters:
            p_name = f"`{p.name}`"
            p_type = f"`{p.type}`" if p.type else "`Unknown`"
            p_default = f"`{p.default}`" if p.default is not None and str(p.default).strip() not in ("", "None") else "*None*"
            desc_parts = []
            if p.required is True:
                desc_parts.append("**Required.**")
            elif p.required is False:
                desc_parts.append("*Optional.*")
            if p.constraints:
                desc_parts.append(f"Constraints: {p.constraints.strip()}")
            if p.description:
                desc_parts.append(p.description.strip())
            p_desc = " ".join(desc_parts) if desc_parts else "*No description provided.*"
            lines.append(f"| {p_name} | {p_type} | {p_default} | {p_desc} |")
        lines.append("")
    else:
        lines.extend([
            "*This function takes no parameters.*",
            "",
        ])

    # Return type and description
    lines.extend([
        "## Returns",
        "",
        f"- **Return Type:** `{doc.return_type}`",
    ])
    if doc.return_description and doc.return_description.strip():
        lines.append(f"- **Description:** {doc.return_description.strip()}")
    else:
        lines.append("- **Description:** *No return description supported by evidence.*")
    lines.append("")

    # Internal Logic / Implementation
    lines.extend([
        "## Internal Logic",
        "",
    ])
    if doc.internal_logic:
        for idx, step in enumerate(doc.internal_logic, 1):
            lines.append(f"{idx}. {step.strip()}")
        lines.append("")
    else:
        lines.extend([
            "*Straightforward execution flow with no complex branching documented.*",
            "",
        ])

    # Usage Example
    lines.extend([
        "## Usage Example",
        "",
    ])
    if doc.usage_example and doc.usage_example.strip():
        ex = doc.usage_example.strip()
        if not ex.startswith("```"):
            ex = f"```python\n{ex}\n```"
        lines.append(ex)
        lines.append("")
    else:
        lines.extend([
            "*No usage example supported by code evidence.*",
            "",
        ])

    # Edge Cases
    lines.extend([
        "## Edge Cases",
        "",
    ])
    if doc.edge_cases:
        for ec in doc.edge_cases:
            lines.append(f"- {ec.strip()}")
        lines.append("")
    else:
        lines.extend([
            "*No specific edge cases established by source code.*",
            "",
        ])

    # Exceptions
    lines.extend([
        "## Exceptions",
        "",
    ])
    if doc.exceptions:
        for exc in doc.exceptions:
            lines.append(f"- **`{exc.exception_type}`**: {exc.condition.strip()}")
        lines.append("")
    else:
        lines.extend([
            "*No exceptions explicitly raised or documented with supporting evidence.*",
            "",
        ])

    # Dependencies and Related Functions
    lines.extend([
        "## Dependencies and Related Functions",
        "",
    ])
    if doc.dependencies:
        for dep in doc.dependencies:
            lines.append(f"- `{dep.strip()}`" if not dep.startswith("`") else f"- {dep.strip()}")
        lines.append("")
    elif fact_dict.get("calls"):
        for call_fn in fact_dict.get("calls", []):
            lines.append(f"- Calls `{call_fn}`")
        lines.append("")
    else:
        lines.extend([
            "*No external calls or module dependencies detected in implementation.*",
            "",
        ])

    # Side Effects and Limitations
    lines.extend([
        "## Side Effects and Limitations",
        "",
    ])
    if doc.side_effects:
        for se in doc.side_effects:
            lines.append(f"- {se.strip()}")
        lines.append("")
    else:
        lines.extend([
            "*Pure function without external side effects (no database writes, disk I/O, or network requests).*",
            "",
        ])

    # Explicit unknowns (if any)
    if doc.unknown_fields:
        lines.extend([
            "## Identified Unknowns",
            "",
            "The following items lack static type annotations or definitive behavioral evidence in source code:",
            "",
        ])
        for unk in doc.unknown_fields:
            lines.append(f"- {unk}")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Documentation Generator Engine
# ---------------------------------------------------------------------------

class DocGenerator:
    """
    Grounded documentation generation engine using configurable LLM abstraction.
    Enforces AST facts as single source of truth, performs Pydantic schema validation,
    and formats documentation into Markdown.
    """

    def __init__(
        self,
        llm_client: Optional[LLMClient] = None,
        prompt_builder: Optional[PromptBuilder] = None,
    ):
        self.llm_client = llm_client or LLMClient()
        self.prompt_builder = prompt_builder or PromptBuilder()

    async def generate_doc_for_fact(
        self,
        fact: Union[FunctionFact, Dict[str, Any]],
        function_id: Optional[str] = None,
    ) -> DocGenerationResult:
        """
        Generates and validates documentation for a single AST function fact.
        Raises DocValidationError if the model output hallucinates or violates schema.
        """
        fact_dict = _normalize_fact(fact)
        fn_name = fact_dict.get("name", "unknown")

        # 1. Build grounded prompt
        system_prompt, user_prompt = self.prompt_builder.build_prompt(fact_dict)

        # 2. Invoke LLM client (with built-in retry and timeout)
        try:
            llm_response: LLMResponse = await self.llm_client.generate(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            )
        except LLMError as exc:
            logger.error(f"LLM API failure generating doc for '{fn_name}': {exc}")
            raise DocGenerationError(f"LLM API failure for '{fn_name}': {exc}") from exc

        # 3. Parse JSON response
        cleaned_json_str = extract_json_object(llm_response.content)
        try:
            json_data = json.loads(cleaned_json_str)
        except json.JSONDecodeError as exc:
            logger.warning(f"Invalid JSON returned for '{fn_name}': {llm_response.content[:200]}")
            raise DocValidationError(f"Model output was not valid JSON: {exc}") from exc

        # 4. Validate with Pydantic structured schema
        try:
            doc_schema = GeneratedDocSchema.model_validate(json_data)
        except ValidationError as exc:
            logger.warning(f"Schema validation failed for '{fn_name}': {exc}")
            raise DocValidationError(f"Model output failed structured schema validation: {exc}") from exc

        # 5. Deterministic Grounding Verification against AST source of truth
        validate_grounding(fact_dict, doc_schema)

        # 5b. Quality and Completeness Validation
        validate_documentation_quality(doc_schema, fact_dict)

        # 6. Render Markdown documentation
        markdown_content = render_documentation_markdown(doc_schema, fact_dict)

        token_usage = {
            "prompt_tokens": llm_response.prompt_tokens,
            "completion_tokens": llm_response.completion_tokens,
            "total_tokens": llm_response.total_tokens,
        }

        return DocGenerationResult(
            function_id=function_id,
            function_name=fn_name,
            content_markdown=markdown_content,
            structured_data=doc_schema.model_dump(),
            model_used=llm_response.model,
            token_usage=token_usage,
            cost_usd=llm_response.cost_usd,
            latency_seconds=llm_response.latency_seconds,
            status=DocStatus.DRAFT.value,
        )

    async def save_documentation(
        self,
        result: DocGenerationResult,
        db: AsyncSession,
    ) -> GeneratedDoc:
        """Persists generated documentation to the PostgreSQL database."""
        if not result.function_id:
            raise ValueError("Cannot persist GeneratedDoc without a valid function_id.")

        doc_repo = DocRepository(db)
        fn_repo = FunctionRepository(db)

        # Determine incremented version preserving audit history
        latest_doc = await doc_repo.get_latest_by_function(result.function_id)
        next_version = "1"
        if latest_doc and latest_doc.version:
            try:
                next_version = str(int(latest_doc.version) + 1)
            except ValueError:
                next_version = f"{latest_doc.version}.1"

        # Create GeneratedDoc record
        doc_record = await doc_repo.create(
            function_id=result.function_id,
            content_markdown=result.content_markdown,
            raw_json=result.structured_data,
            model_used=result.model_used,
            token_usage=result.token_usage,
            llm_cost_usd=result.cost_usd,
            status=result.status,
            version=next_version,
        )
        result.doc_id = str(doc_record.id)

        # Update Function status to REVIEW
        fn = await fn_repo.get_by_id(result.function_id)
        if fn:
            fn.status = FunctionStatus.REVIEW
            await fn_repo.update(fn)

        return doc_record

    def save_markdown_file(
        self,
        result: DocGenerationResult,
        output_path: Union[str, Path],
    ) -> Path:
        """Saves generated Markdown documentation to a physical file."""
        target_path = Path(output_path)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with open(target_path, "w", encoding="utf-8") as f:
            f.write(result.content_markdown)
        return target_path

    async def generate_and_save(
        self,
        fact: Union[FunctionFact, Dict[str, Any]],
        function_id: str,
        db: AsyncSession,
        run_critic: bool = True,
    ) -> GeneratedDoc:
        """End-to-end generation, validation, critic verification, and persistence for a function."""
        result = await self.generate_doc_for_fact(fact, function_id=function_id)
        saved_doc = await self.save_documentation(result, db)
        if run_critic:
            try:
                from app.services.critic import DocumentationCritic
                critic = DocumentationCritic(llm_client=self.llm_client)
                await critic.verify_and_save(saved_doc, fact, db)
            except Exception as exc:
                logger.warning(f"Critic verification encountered error: {exc}")

        # Resolve active staleness flag if new documentation achieved verified status
        if saved_doc.status == DocStatus.VERIFIED:
            from app.db.repositories.staleness_repo import StalenessRepository
            staleness_repo = StalenessRepository(db)
            active_flag = await staleness_repo.get_active_by_function(str(function_id))
            if active_flag:
                await staleness_repo.resolve_flag(active_flag)

        return saved_doc

    async def generate_for_repository(
        self,
        repository_id: str,
        facts: List[FunctionFact],
        db: AsyncSession,
        job_id: Optional[str] = None,
    ) -> List[GeneratedDoc]:
        """
        Batch generates documentation for all functions discovered during repository scan.
        Gracefully handles per-function errors so the overall scan workflow is preserved.
        """
        from app.services.job_manager import job_manager

        fn_repo = FunctionRepository(db)
        total_facts = len(facts)
        generated_docs: List[GeneratedDoc] = []

        logger.info(
            f"Starting documentation generation for {total_facts} functions in repo {repository_id}"
        )

        provider_name = (settings.LLM_PROVIDER or "anthropic").lower()
        has_key = bool(
            (provider_name in ("anthropic", "claude") and settings.ANTHROPIC_API_KEY)
            or (provider_name in ("openai", "gpt") and settings.OPENAI_API_KEY)
            or provider_name in ("mock", "test")
        )
        if not has_key:
            logger.info(
                f"LLM API key not configured for provider '{provider_name}'. "
                f"Functions remain PENDING. Skipping automated doc generation during scan."
            )
            return []

        for idx, fact in enumerate(facts):
            # Look up function record in database
            fn_record = await fn_repo.get_by_signature(
                repository_id=repository_id,
                name=fact.name,
                file_path=fact.file_path,
            )
            if not fn_record:
                logger.warning(
                    f"Function record not found in DB for {fact.name} ({fact.file_path})"
                )
                continue

            if job_id:
                job_manager.update_job(
                    job_id,
                    status="IN_PROGRESS",
                    progress=f"Generating documentation ({idx + 1}/{total_facts}): {fact.name}",
                )

            try:
                # Mark status as generating
                fn_record.status = FunctionStatus.GENERATING
                await fn_repo.update(fn_record)
                await db.commit()

                # Generate and save
                doc = await self.generate_and_save(
                    fact=fact,
                    function_id=str(fn_record.id),
                    db=db,
                )
                await db.commit()
                generated_docs.append(doc)
                logger.info(
                    f"Successfully generated doc for {fact.name} ({idx + 1}/{total_facts})"
                )

            except Exception as exc:
                logger.error(
                    f"Failed to generate documentation for {fact.name}: {exc}",
                    exc_info=True,
                )
                await db.rollback()
                fn_record.status = FunctionStatus.ERROR
                await fn_repo.update(fn_record)
                await db.commit()

        logger.info(
            f"Completed documentation generation: {len(generated_docs)}/{total_facts} succeeded."
        )
        return generated_docs
