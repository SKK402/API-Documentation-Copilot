"""
Documentation Critic and Verification Engine — Independently verifies generated
Markdown documentation against Tree-Sitter AST extracted facts and source evidence.
Classifies documentation confidence (HIGH, MEDIUM, LOW) and enforces review gates.
"""
from __future__ import annotations

import ast
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.repositories.doc_repo import DocRepository
from app.db.repositories.function_repo import FunctionRepository
from app.models.orm.critic_finding import ConfidenceLevel, CriticFinding
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import DocStatus, GeneratedDoc
from app.services.ast_parser import FunctionFact
from app.services.llm_client import LLMClient, LLMError, LLMResponse
from app.services.prompt_builder import _normalize_fact

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Structured Schemas
# ---------------------------------------------------------------------------

class ClaimFinding(BaseModel):
    """Represents the verification result of an individual documentation claim."""
    claim: str
    is_supported: bool
    explanation: str


class ParsedMarkdownDoc(BaseModel):
    """Parsed structured elements from a generated Markdown document."""
    function_name: str = ""
    overview: str = ""
    description: str = ""
    signature: str = ""
    parameters: List[Dict[str, Optional[str]]] = Field(default_factory=list)
    return_type: str = "Unknown"
    return_description: Optional[str] = None
    internal_logic: List[str] = Field(default_factory=list)
    usage_example: Optional[str] = None
    edge_cases: List[str] = Field(default_factory=list)
    exceptions: List[Dict[str, str]] = Field(default_factory=list)
    dependencies: List[str] = Field(default_factory=list)
    side_effects: List[str] = Field(default_factory=list)
    unknown_fields: List[str] = Field(default_factory=list)


class CriticVerificationResult(BaseModel):
    """Overall outcome of the independent documentation verification."""
    unsupported_claims: List[ClaimFinding] = Field(default_factory=list)
    supported_claims_count: int = 0
    total_claims: int = 0
    confidence: ConfidenceLevel = ConfidenceLevel.HIGH
    deterministic_checks_passed: bool = True
    summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "unsupported_claims": [c.model_dump() for c in self.unsupported_claims],
            "supported_claims_count": self.supported_claims_count,
            "total_claims": self.total_claims,
            "confidence": self.confidence.value,
            "deterministic_checks_passed": self.deterministic_checks_passed,
            "summary": self.summary,
        }


# ---------------------------------------------------------------------------
# Markdown Parsing Utility
# ---------------------------------------------------------------------------

def parse_markdown_documentation(markdown_text: str) -> ParsedMarkdownDoc:
    """
    Deterministically parses structured sections from generated Markdown documentation:
    - Function name (# `name`)
    - Description (## Description)
    - Parameters table (## Parameters)
    - Returns (## Returns)
    - Exceptions (## Exceptions)
    - Usage Example (## Usage Example)
    """
    parsed = ParsedMarkdownDoc()
    if not markdown_text or not markdown_text.strip():
        return parsed

    text = markdown_text.strip()

    # 1. Function name from top heading
    title_match = re.search(r"^#\s+`?([a-zA-Z0-9_\.]+)`?", text, re.MULTILINE)
    if title_match:
        raw_name = title_match.group(1).strip()
        # If Class.func, take func
        parsed.function_name = raw_name.split(".")[-1]

    # Split into sections by Markdown header 2
    sections = re.split(r"\n##\s+", "\n" + text)

    for sec in sections:
        sec = sec.strip()
        if not sec:
            continue

        header_line, _, body = sec.partition("\n")
        header = header_line.strip().lower()

        if "function overview" in header or "overview" in header:
            parsed.overview = body.strip()
            if not parsed.description:
                parsed.description = body.strip()

        elif "description" in header:
            parsed.description = body.strip()

        elif "signature" in header:
            code_block_match = re.search(r"```(?:python)?\s*([\s\S]*?)\s*```", body)
            if code_block_match:
                parsed.signature = code_block_match.group(1).strip()
            else:
                parsed.signature = body.strip()

        elif "parameter" in header:
            # Parse markdown table rows
            table_lines = [line.strip() for line in body.splitlines() if line.strip().startswith("|")]
            for row in table_lines:
                cells = [c.strip() for c in row.split("|")]
                # Filter out empty ends from leading/trailing pipes
                cells = [c for c in cells if c != ""]
                if len(cells) >= 3:
                    p_name = cells[0].replace("`", "").strip()
                    p_type = cells[1].replace("`", "").strip()
                    p_default = cells[2].replace("`", "").replace("*", "").strip()
                    p_desc = cells[3].strip() if len(cells) > 3 else ""

                    # Skip header / delimiter rows
                    if p_name.lower() in ("parameter", "---", ":---", ":---:", "---:"):
                        continue
                    if set(p_name) <= {"-", ":"}:
                        continue

                    default_val = None if p_default.lower() in ("none", "*none*", "null", "") else p_default
                    parsed.parameters.append({
                        "name": p_name,
                        "type": p_type,
                        "default": default_val,
                        "description": p_desc,
                    })

        elif "return" in header:
            # Return type
            ret_type_match = re.search(r"-\s+\*\*Return Type:\*\*\s+`?([^`\n]+)`?", body, re.IGNORECASE)
            if ret_type_match:
                parsed.return_type = ret_type_match.group(1).strip()

            # Return description
            ret_desc_match = re.search(r"-\s+\*\*Description:\*\*\s+(.*)", body, re.IGNORECASE)
            if ret_desc_match:
                desc_text = ret_desc_match.group(1).strip().replace("*", "")
                if "no return description supported" not in desc_text.lower():
                    parsed.return_description = desc_text

        elif "internal logic" in header or "implementation" in header:
            logic_lines = [
                re.sub(r"^\d+\.\s+|^-\s+", "", l).strip()
                for l in body.splitlines()
                if re.match(r"^\d+\.\s+|^-\s+", l.strip())
            ]
            if logic_lines:
                parsed.internal_logic = logic_lines
            elif "no complex branching" not in body.lower():
                parsed.internal_logic = [body.strip()]

        elif "edge cases" in header:
            ec_lines = [
                re.sub(r"^-\s+", "", l).strip()
                for l in body.splitlines()
                if l.strip().startswith("-")
            ]
            parsed.edge_cases = ec_lines

        elif "exception" in header:
            # Parse listed exceptions: - **`ValueError`**: condition
            exc_matches = re.finditer(r"-\s+\*\*`?([a-zA-Z0-9_]+)`?\*\*:\s+(.*)", body)
            for m in exc_matches:
                exc_type = m.group(1).strip()
                cond = m.group(2).strip()
                parsed.exceptions.append({"type": exc_type, "condition": cond})

        elif "dependencies" in header or "related functions" in header:
            dep_lines = [
                re.sub(r"^-\s+", "", l).strip().replace("`", "")
                for l in body.splitlines()
                if l.strip().startswith("-")
            ]
            parsed.dependencies = dep_lines

        elif "side effects" in header or "limitations" in header:
            se_lines = [
                re.sub(r"^-\s+", "", l).strip()
                for l in body.splitlines()
                if l.strip().startswith("-")
            ]
            parsed.side_effects = se_lines

        elif "usage example" in header:
            code_block_match = re.search(r"```(?:python)?\s*([\s\S]*?)\s*```", body)
            if code_block_match:
                parsed.usage_example = code_block_match.group(1).strip()
            elif "no usage example" not in body.lower():
                parsed.usage_example = body.strip()

        elif "unknown" in header:
            unk_lines = [
                re.sub(r"^-\s+", "", l).strip()
                for l in body.splitlines()
                if l.strip().startswith("-")
            ]
            parsed.unknown_fields = unk_lines

    return parsed


# ---------------------------------------------------------------------------
# AST Extraction from Usage Examples
# ---------------------------------------------------------------------------

def extract_call_kwargs_from_example(example_code: str, target_fn_name: str) -> List[str]:
    """Extracts keyword argument names passed to the target function in usage examples."""
    kwargs: List[str] = []
    if not example_code or not example_code.strip():
        return kwargs

    try:
        tree = ast.parse(example_code)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func_name = ""
                if isinstance(node.func, ast.Name):
                    func_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    func_name = node.func.attr

                if func_name == target_fn_name:
                    for keyword in node.keywords:
                        if keyword.arg:
                            kwargs.append(keyword.arg)
    except Exception:
        # Fallback regex search if example has syntax quirks
        pattern = rf"{target_fn_name}\s*\((.*?)\)"
        match = re.search(pattern, example_code, re.DOTALL)
        if match:
            args_str = match.group(1)
            kwarg_matches = re.findall(r"([a-zA-Z0-9_]+)\s*=", args_str)
            kwargs.extend(kwarg_matches)

    return kwargs


# ---------------------------------------------------------------------------
# Critic Verification Engine
# ---------------------------------------------------------------------------

class DocumentationCritic:
    """
    Independent verification engine comparing generated documentation against
    deterministic AST facts and code evidence, with LLM semantic evaluation.
    """

    def __init__(self, llm_client: Optional[LLMClient] = None):
        self.llm_client = llm_client

    def verify_deterministic(
        self,
        fact: Union[FunctionFact, Dict[str, Any]],
        markdown_text: str,
    ) -> Tuple[List[ClaimFinding], int, bool]:
        """
        Executes strict deterministic verification of all AST facts against Markdown doc:
        1. Parameter names
        2. Parameter types (missing types must remain unknown)
        3. Default values (unspecified defaults must remain None)
        4. Return types (missing return types must remain unknown)
        5. Exceptions (must have evidence in code)
        6. Usage examples (must not pass non-existent keyword parameters)
        """
        fact_dict = _normalize_fact(fact)
        parsed_doc = parse_markdown_documentation(markdown_text)

        unsupported: List[ClaimFinding] = []
        supported_count = 0
        all_passed = True

        # Extract AST ground truth
        fn_name = fact_dict.get("name", "")
        ast_params_raw = fact_dict.get("parameters", [])
        ast_params: Dict[str, Dict[str, Any]] = {}
        for p in ast_params_raw:
            if isinstance(p, dict):
                ast_params[p.get("name", "")] = p
            elif hasattr(p, "name"):
                ast_params[p.name] = {
                    "name": p.name,
                    "type": getattr(p, "type_annotation", None),
                    "default": getattr(p, "default_value", None),
                }

        doc_params = {p.get("name", ""): p for p in parsed_doc.parameters if p.get("name")}

        # -------------------------------------------------------------------
        # 1. Parameter Names Check
        # -------------------------------------------------------------------
        for doc_p_name in doc_params.keys():
            if doc_p_name not in ast_params:
                all_passed = False
                unsupported.append(
                    ClaimFinding(
                        claim=f"Parameter '{doc_p_name}' exists",
                        is_supported=False,
                        explanation=(
                            f"Parameter '{doc_p_name}' does not exist in AST extracted facts. "
                            f"Valid parameters: {list(ast_params.keys())}."
                        ),
                    )
                )
            else:
                supported_count += 1

        for ast_p_name in ast_params.keys():
            if ast_p_name not in doc_params:
                all_passed = False
                unsupported.append(
                    ClaimFinding(
                        claim=f"Parameter '{ast_p_name}' is documented",
                        is_supported=False,
                        explanation=f"Required parameter '{ast_p_name}' from AST is missing in the documentation.",
                    )
                )

        # -------------------------------------------------------------------
        # 2. Parameter Types Check
        # -------------------------------------------------------------------
        for p_name, doc_p in doc_params.items():
            if p_name not in ast_params:
                continue
            ast_p = ast_params[p_name]
            ast_type = ast_p.get("type") or ast_p.get("type_annotation")
            doc_type = (doc_p.get("type") or "").strip()

            if not ast_type or ast_type in ("Unknown", "None", ""):
                # AST had no type annotation: must remain Unknown
                if doc_type.lower() not in ("unknown", "none", "any", "unannotated", "*none*", ""):
                    all_passed = False
                    unsupported.append(
                        ClaimFinding(
                            claim=f"Parameter '{p_name}' has type '{doc_type}'",
                            is_supported=False,
                            explanation=(
                                f"Parameter '{p_name}' has no type annotation in AST facts. "
                                f"Type '{doc_type}' is fabricated; it must be documented as 'Unknown'."
                            ),
                        )
                    )
                else:
                    supported_count += 1
            else:
                # AST had a type annotation
                ast_clean = ast_type.replace(" ", "").lower()
                doc_clean = doc_type.replace(" ", "").lower()
                if doc_clean != "unknown" and ast_clean not in doc_clean:
                    all_passed = False
                    unsupported.append(
                        ClaimFinding(
                            claim=f"Parameter '{p_name}' has type '{doc_type}'",
                            is_supported=False,
                            explanation=(
                                f"Type mismatch for '{p_name}': AST specifies '{ast_type}', "
                                f"but documentation claims '{doc_type}'."
                            ),
                        )
                    )
                else:
                    supported_count += 1

        # -------------------------------------------------------------------
        # 3. Default Values Check
        # -------------------------------------------------------------------
        for p_name, doc_p in doc_params.items():
            if p_name not in ast_params:
                continue
            ast_p = ast_params[p_name]
            ast_default = ast_p.get("default") or ast_p.get("default_value")
            doc_default = doc_p.get("default")

            if not ast_default or ast_default in ("None", ""):
                # AST had no default value
                if doc_default and str(doc_default).lower() not in ("none", "null", "none documented", "*none*", ""):
                    all_passed = False
                    unsupported.append(
                        ClaimFinding(
                            claim=f"Parameter '{p_name}' default value '{doc_default}'",
                            is_supported=False,
                            explanation=(
                                f"Parameter '{p_name}' has no default value in AST facts. "
                                f"Default value '{doc_default}' is fabricated."
                            ),
                        )
                    )
                else:
                    supported_count += 1
            else:
                # AST had a default value
                if doc_default is None or str(doc_default).strip() == "":
                    # Missing documented default when AST has one
                    all_passed = False
                    unsupported.append(
                        ClaimFinding(
                            claim=f"Parameter '{p_name}' default value",
                            is_supported=False,
                            explanation=f"Parameter '{p_name}' has default '{ast_default}' in AST, but none documented.",
                        )
                    )
                elif str(ast_default).strip() not in str(doc_default).strip():
                    all_passed = False
                    unsupported.append(
                        ClaimFinding(
                            claim=f"Parameter '{p_name}' default value '{doc_default}'",
                            is_supported=False,
                            explanation=(
                                f"Default value mismatch for '{p_name}': AST has '{ast_default}', "
                                f"but documentation claims '{doc_default}'."
                            ),
                        )
                    )
                else:
                    supported_count += 1

        # -------------------------------------------------------------------
        # 4. Return Type Check
        # -------------------------------------------------------------------
        ast_return = fact_dict.get("return_type")
        doc_return = (parsed_doc.return_type or "").strip()

        if not ast_return or ast_return in ("Unknown", "None", ""):
            if doc_return.lower() not in ("unknown", "none", "any", "unannotated", "*none*", ""):
                all_passed = False
                unsupported.append(
                    ClaimFinding(
                        claim=f"Return type '{doc_return}'",
                        is_supported=False,
                        explanation=(
                            f"Function '{fn_name}' has no return type annotation in AST facts. "
                            f"Return type '{doc_return}' is fabricated; it must be documented as 'Unknown'."
                        ),
                    )
                )
            else:
                supported_count += 1
        else:
            ast_clean = ast_return.replace(" ", "").lower()
            doc_clean = doc_return.replace(" ", "").lower()
            if doc_clean != "unknown" and ast_clean not in doc_clean:
                all_passed = False
                unsupported.append(
                    ClaimFinding(
                        claim=f"Return type '{doc_return}'",
                        is_supported=False,
                        explanation=(
                            f"Return type mismatch: AST specifies '{ast_return}', "
                            f"but documentation claims '{doc_return}'."
                        ),
                    )
                )
            else:
                supported_count += 1

        # -------------------------------------------------------------------
        # 5. Exceptions Check (Code Evidence)
        # -------------------------------------------------------------------
        source_snippet = fact_dict.get("source_snippet", "")
        existing_doc = fact_dict.get("existing_docstring") or ""
        calls_str = " ".join(fact_dict.get("calls", []))
        evidence_text = f"{source_snippet}\n{existing_doc}\n{calls_str}"

        for exc in parsed_doc.exceptions:
            exc_type = exc.get("type", "").strip()
            if not exc_type:
                continue

            # Verify that the exception name appears in code or calls
            if exc_type not in evidence_text:
                all_passed = False
                unsupported.append(
                    ClaimFinding(
                        claim=f"Raises {exc_type}",
                        is_supported=False,
                        explanation=f"No supporting evidence was found in source code for exception '{exc_type}'.",
                    )
                )
            else:
                supported_count += 1

        # -------------------------------------------------------------------
        # 6. Usage Examples Check (Parameter Consistency)
        # -------------------------------------------------------------------
        if parsed_doc.usage_example:
            used_kwargs = extract_call_kwargs_from_example(parsed_doc.usage_example, fn_name)
            for kw in used_kwargs:
                if kw not in ast_params:
                    all_passed = False
                    unsupported.append(
                        ClaimFinding(
                            claim=f"Usage example argument '{kw}'",
                            is_supported=False,
                            explanation=(
                                f"Argument '{kw}' in usage example does not exist in function signature. "
                                f"Allowed parameters: {list(ast_params.keys())}."
                            ),
                        )
                    )
                else:
                    supported_count += 1

        # -------------------------------------------------------------------
        # 7. Dependencies and Internal Calls Check
        # -------------------------------------------------------------------
        calls_lower = [c.lower() for c in fact_dict.get("calls", [])]
        source_lower = source_snippet.lower()
        evidence_lower = evidence_text.lower()

        if parsed_doc.dependencies:
            for dep in parsed_doc.dependencies:
                dep_clean = dep.strip().lower()
                # Ignore generic placeholder or note
                if any(phrase in dep_clean for phrase in ("no external calls", "no module dependencies", "none detected")):
                    supported_count += 1
                    continue
                # If dependency names a specific call or module, verify code evidence
                words = re.findall(r"[a-zA-Z0-9_]{3,}", dep_clean)
                has_dep_evidence = any(w in evidence_lower for w in words) if words else True
                if not has_dep_evidence:
                    all_passed = False
                    unsupported.append(
                        ClaimFinding(
                            claim=f"Dependency '{dep}'",
                            is_supported=False,
                            explanation=f"Dependency or internal call '{dep}' is not referenced in source code or calls.",
                        )
                    )
                else:
                    supported_count += 1

        # -------------------------------------------------------------------
        # 8. Side Effects Verification
        # -------------------------------------------------------------------
        if parsed_doc.side_effects:
            for se in parsed_doc.side_effects:
                se_clean = se.strip().lower()
                if any(phrase in se_clean for phrase in ("pure function", "no side effects", "no external side effects", "without external side effects")):
                    supported_count += 1
                    continue

                # Check database writes
                if any(w in se_clean for w in ("database write", "inserts into", "persists to sql", "save to db")):
                    if not any(w in source_lower for w in ("db", "session", "commit", "insert", "save")):
                        all_passed = False
                        unsupported.append(
                            ClaimFinding(
                                claim=f"Side effect '{se}'",
                                is_supported=False,
                                explanation=f"Documentation claims database side effect '{se}', but source code contains no database write operations.",
                            )
                        )
                    else:
                        supported_count += 1

                # Check file operations
                elif any(w in se_clean for w in ("file write", "writes to disk", "creates file")):
                    if not any(w in source_lower for w in ("open", "write", "pathlib", "mkdir")):
                        all_passed = False
                        unsupported.append(
                            ClaimFinding(
                                claim=f"Side effect '{se}'",
                                is_supported=False,
                                explanation=f"Documentation claims file write side effect '{se}', but source code has no file I/O operations.",
                            )
                        )
                    else:
                        supported_count += 1

                # Check network calls
                elif any(w in se_clean for w in ("network call", "http request", "api call", "webhook")):
                    if not any(w in source_lower for w in ("http", "requests", "httpx", "urllib", "socket", "client.")):
                        all_passed = False
                        unsupported.append(
                            ClaimFinding(
                                claim=f"Side effect '{se}'",
                                is_supported=False,
                                explanation=f"Documentation claims network side effect '{se}', but source code has no network call operations.",
                            )
                        )
                    else:
                        supported_count += 1
                else:
                    supported_count += 1

        return unsupported, supported_count, all_passed

    async def verify_semantic_claims(
        self,
        fact: Union[FunctionFact, Dict[str, Any]],
        parsed_doc: ParsedMarkdownDoc,
    ) -> Tuple[List[ClaimFinding], int]:
        """
        Uses independent LLM Critic call to verify semantic claims made in description,
        return description, and usage behavior that cannot be checked by deterministic AST.
        """
        fact_dict = _normalize_fact(fact)
        fn_name = fact_dict.get("name", "")
        source_snippet = fact_dict.get("source_snippet", "")
        calls = fact_dict.get("calls", [])

        # If LLM client is not supplied, use heuristic semantic checks
        if not self.llm_client:
            return self._heuristic_semantic_checks(fact_dict, parsed_doc)

        critic_system_prompt = (
            "You are an adversarial, independent technical Documentation Critic.\n"
            "Your task is to verify whether behavioral claims in the documentation are strictly supported "
            "by the provided source code.\n"
            "Check for: unsupported behavioral claims, fabricated external integrations (e.g. payment, db, network), "
            "and false performance or guarantee claims.\n"
            "Respond ONLY with a JSON object:\n"
            '{\n  "claims": [\n    {"claim": "<claim>", "is_supported": true/false, "explanation": "<reason>"}\n  ]\n}'
        )

        user_prompt = (
            f"Function Name: {fn_name}\n"
            f"Calls Detected: {', '.join(calls) if calls else 'None'}\n\n"
            f"Source Code Evidence:\n```python\n{source_snippet}\n```\n\n"
            f"Documentation to Verify:\n"
            f"- Description: {parsed_doc.description}\n"
            f"- Return Description: {parsed_doc.return_description or 'None'}\n"
            f"- Usage Example: {parsed_doc.usage_example or 'None'}\n"
        )

        try:
            response = await self.llm_client.generate(
                system_prompt=critic_system_prompt,
                user_prompt=user_prompt,
                temperature=0.0,
            )
            # Parse response
            from app.services.doc_generator import extract_json_object
            cleaned_json = extract_json_object(response.content)
            data = json.loads(cleaned_json)
            claims = data.get("claims", [])

            unsupported: List[ClaimFinding] = []
            supported_count = 0
            for c in claims:
                is_sup = c.get("is_supported", False)
                if not is_sup:
                    unsupported.append(
                        ClaimFinding(
                            claim=c.get("claim", "Behavior claim"),
                            is_supported=False,
                            explanation=c.get("explanation", "Unsupported behavioral assertion."),
                        )
                    )
                else:
                    supported_count += 1
            return unsupported, supported_count
        except Exception as exc:
            logger.warning(f"LLM Critic call failed for '{fn_name}' ({exc}). Using heuristic fallback.")
            return self._heuristic_semantic_checks(fact_dict, parsed_doc)

    def _heuristic_semantic_checks(
        self, fact_dict: Dict[str, Any], parsed_doc: ParsedMarkdownDoc
    ) -> Tuple[List[ClaimFinding], int]:
        """
        Heuristic semantic verification for suspicious claims (e.g. payment processing,
        remote HTTP requests, database transactions) when source snippet has zero such calls.
        """
        unsupported: List[ClaimFinding] = []
        supported_count = 0

        source_code = fact_dict.get("source_snippet", "").lower()
        calls = [c.lower() for c in fact_dict.get("calls", [])]
        desc = parsed_doc.description.lower()
        ret_desc = (parsed_doc.return_description or "").lower()
        combined_doc = f"{desc}\n{ret_desc}"

        # 1. Check description supportedness
        if parsed_doc.description.strip():
            # Suspicious claims: e.g. "payment", "stripe", "credit card", "charge"
            payment_keywords = ["payment", "credit card", "stripe", "paypal", "charge card"]
            if any(k in combined_doc for k in payment_keywords) and not any(k in source_code for k in payment_keywords):
                unsupported.append(
                    ClaimFinding(
                        claim="Payment processing behavior",
                        is_supported=False,
                        explanation="Documentation claims payment processing, but source code contains no payment logic.",
                    )
                )
            else:
                supported_count += 1

            # Database write claims
            db_keywords = ["saves to database", "persists to sql", "database insert", "db.commit"]
            if any(k in combined_doc for k in db_keywords) and not any(k in source_code for k in ["db", "session", "commit", "insert", "save"]):
                unsupported.append(
                    ClaimFinding(
                        claim="Database persistence behavior",
                        is_supported=False,
                        explanation="Documentation claims database persistence, but source code has no database operations.",
                    )
                )
            else:
                supported_count += 1

        # 2. Return description supportedness
        if parsed_doc.return_description:
            supported_count += 1

        # 3. Check internal logic steps supportedness
        for step in parsed_doc.internal_logic:
            step_lower = step.lower()
            if any(k in step_lower for k in payment_keywords) and not any(k in source_code for k in payment_keywords):
                unsupported.append(
                    ClaimFinding(
                        claim=f"Internal logic: {step}",
                        is_supported=False,
                        explanation=f"Internal logic step claims payment processing ('{step}'), but source code contains no payment logic.",
                    )
                )
            elif any(k in step_lower for k in db_keywords) and not any(k in source_code for k in ["db", "session", "commit", "insert", "save"]):
                unsupported.append(
                    ClaimFinding(
                        claim=f"Internal logic: {step}",
                        is_supported=False,
                        explanation=f"Internal logic step claims database persistence ('{step}'), but source code contains no database operations.",
                    )
                )
            else:
                supported_count += 1

        return unsupported, supported_count

    async def verify(
        self,
        fact: Union[FunctionFact, Dict[str, Any]],
        markdown_text: str,
    ) -> CriticVerificationResult:
        """
        Full verification workflow:
        1. Deterministic AST and code evidence checks.
        2. Semantic claim verification (independent LLM critic call or heuristics).
        3. Confidence classification according to PRD:
           - HIGH: No unsupported claims (0%).
           - MEDIUM: Unsupported claims below 15% of total claims.
           - LOW: Unsupported claims at or above 15%.
        """
        fact_dict = _normalize_fact(fact)
        fn_name = fact_dict.get("name", "function")
        parsed_doc = parse_markdown_documentation(markdown_text)

        start_time = time.perf_counter()

        # 1. Deterministic checks
        det_unsupported, det_supported, det_passed = self.verify_deterministic(
            fact_dict, markdown_text
        )

        # 2. Semantic claims evaluation
        sem_unsupported, sem_supported = await self.verify_semantic_claims(
            fact_dict, parsed_doc
        )

        duration = time.perf_counter() - start_time
        try:
            from app.core.observability import metrics_tracker
            metrics_tracker.record_critic(duration)
        except Exception:
            pass

        # Aggregate claims
        all_unsupported = det_unsupported + sem_unsupported
        total_supported = det_supported + sem_supported
        total_claims = total_supported + len(all_unsupported)

        # 3. Calculate Confidence Level
        # PRD CONFIDENCE RULES:
        # HIGH: No unsupported claims.
        # MEDIUM: Unsupported claims below 15% of total claims.
        # LOW: Unsupported claims at or above 15%.
        if len(all_unsupported) == 0:
            confidence = ConfidenceLevel.HIGH
        elif total_claims > 0:
            unsupported_ratio = len(all_unsupported) / float(total_claims)
            if unsupported_ratio < 0.15:
                confidence = ConfidenceLevel.MEDIUM
            else:
                confidence = ConfidenceLevel.LOW
        else:
            confidence = ConfidenceLevel.LOW

        unsupported_count = len(all_unsupported)
        summary = (
            f"Verification complete for '{fn_name}': Confidence={confidence.value}. "
            f"Total claims: {total_claims}, Supported: {total_supported}, Unsupported: {unsupported_count}."
        )

        logger.info(summary)

        return CriticVerificationResult(
            unsupported_claims=all_unsupported,
            supported_claims_count=total_supported,
            total_claims=total_claims,
            confidence=confidence,
            deterministic_checks_passed=det_passed and (len(det_unsupported) == 0),
            summary=summary,
        )

    async def verify_and_save(
        self,
        generated_doc: GeneratedDoc,
        fact: Union[FunctionFact, Dict[str, Any]],
        db: AsyncSession,
    ) -> Tuple[CriticFinding, CriticVerificationResult]:
        """
        Executes verification, stores finding in PostgreSQL, and enforces workflow gates:
        - HIGH / MEDIUM: sets DocStatus.VERIFIED and FunctionStatus.REVIEW (ready for engineer approval).
        - LOW: sets DocStatus.REJECTED and FunctionStatus.FLAGGED (flagged for manual review; never auto-published).
        """
        doc_repo = DocRepository(db)
        fn_repo = FunctionRepository(db)

        # 1. Run verification
        result = await self.verify(fact, generated_doc.content_markdown)

        # 2. Persist CriticFinding in PostgreSQL
        raw_claims = [c.model_dump() for c in result.unsupported_claims]
        finding = await doc_repo.create_critic_finding(
            generated_doc_id=str(generated_doc.id),
            unsupported_claims=raw_claims,
            confidence=result.confidence.value,
            deterministic_checks_passed=result.deterministic_checks_passed,
            total_claims=result.total_claims,
            supported_claims_count=result.supported_claims_count,
        )

        # 3. Enforce Confidence Workflow Gates
        fn = await fn_repo.get_by_id(str(generated_doc.function_id))

        if result.confidence in (ConfidenceLevel.HIGH, ConfidenceLevel.MEDIUM):
            # Safe to proceed to review/publishing workflow
            generated_doc.status = DocStatus.VERIFIED
            if fn:
                fn.status = FunctionStatus.REVIEW
        else:
            # LOW confidence: Flag for manual review. Never silently publish.
            generated_doc.status = DocStatus.REJECTED
            if fn:
                fn.status = FunctionStatus.FLAGGED
                logger.warning(
                    f"Function '{fn.name}' FLAGGED: LOW confidence ({len(result.unsupported_claims)} unsupported claims)."
                )

        await doc_repo.update(generated_doc)
        if fn:
            await fn_repo.update(fn)

        return finding, result
