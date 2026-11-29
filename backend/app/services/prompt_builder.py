"""
Prompt Builder Service — Constructs strictly grounded prompts for documentation generation.
Enforces that Tree-Sitter AST extracted facts are the immutable source of truth for signatures.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple, Union

from app.services.ast_parser import FunctionFact, ParameterFact


SYSTEM_PROMPT = """You are an expert AI documentation engineer for high-assurance Python software.
Your job is to generate accurate, professional, and strictly grounded technical documentation for Python functions and methods.

CRITICAL GROUNDING RULES (NON-NEGOTIABLE):
1. THE AST-EXTRACTED FACTS ARE THE ABSOLUTE SOURCE OF TRUTH FOR FUNCTION SIGNATURES.
   - You MUST NOT infer, extrapolate, or alter function signatures from raw source code.
   - Never invent parameter names. Use only the exact parameter names provided in the AST facts.
   - Never invent parameter types. If the AST fact states the type is "Unknown" or None, you MUST document the type as "Unknown".
   - Never invent default values. If the AST fact has no default value, you MUST document the default value as null / None.
   - Never invent return types. If the AST fact states the return type is "Unknown" or None, you MUST document the return type as "Unknown".

2. EVIDENCE-BASED DOCUMENTATION & QUALITY:
   - Produce detailed, structured, genuinely useful technical documentation covering all applicable sections.
   - Adapt documentation depth to function complexity:
     * Simple functions: concise but complete overview, signature, parameters, return.
     * Medium functions: detailed explanation with realistic usage examples and logic.
     * Complex functions: comprehensive technical documentation with step-by-step internal logic, edge cases, error handling, dependencies, and side effects.
   - Do not claim behavioral capabilities or side effects without supporting evidence from the source code.
   - Exceptions: Document ONLY exceptions that are explicitly raised in the source code (e.g. `raise ValueError(...)`), documented in the existing docstring, or caught/reraised. If no exceptions are raised, provide an empty list. NEVER invent exceptions.
   - Usage Examples: Provide practical, syntax-valid usage examples strictly adhering to the verified AST parameters. Include async await examples for async functions. If arguments cannot be inferred with high confidence, use explicit placeholders.
   - Return Description: Provide a return description only when supported by source code evidence.
   - Internal Logic: Describe the function's execution step by step, conditional branches, transformations, and calls without inventing unperformed operations.
   - Dependencies & Side Effects: Document imported modules, internal function calls, database writes, file operations, or network calls ONLY when evidence exists in code.
   - If a section cannot be supported by the source, state that information is not available or omit the section. Never use repetitive filler.

3. EXPLICITLY IDENTIFY UNKNOWN INFORMATION:
   - If parameter types, return types, or edge case behaviors are unannotated or ambiguous, explicitly list them in the "unknown_fields" list.

4. OUTPUT FORMAT:
   - You MUST respond with a single valid JSON object strictly conforming to the requested schema.
   - Do NOT wrap the JSON in conversational text or commentary.
"""


def _normalize_fact(fact: Union[FunctionFact, Dict[str, Any]]) -> Dict[str, Any]:
    """Normalizes FunctionFact object or dict into a standard dictionary format."""
    if isinstance(fact, FunctionFact):
        return fact.to_dict()
    elif isinstance(fact, dict):
        return fact
    elif hasattr(fact, "__dict__"):
        d = dict(fact.__dict__)
        # Ensure parameters are serialized
        if "parameters" in d and isinstance(d["parameters"], list):
            d["parameters"] = [
                p.to_dict() if hasattr(p, "to_dict") else dict(p) if hasattr(p, "__dict__") else p
                for p in d["parameters"]
            ]
        return d
    else:
        raise ValueError(f"Unsupported fact type: {type(fact)}")


def estimate_complexity(fact_dict: Dict[str, Any]) -> str:
    """
    Evaluates function complexity adaptively based on AST metrics:
    - simple: concise helper, minimal logic (<= 8 lines, <= 2 params, <= 1 call)
    - complex: substantial logic (> 25 lines, or >= 5 params, or >= 4 calls/branches)
    - medium: standard business logic
    """
    line_start = fact_dict.get("line_start", 0) or 0
    line_end = fact_dict.get("line_end", 0) or 0
    line_count = max(0, line_end - line_start)
    raw_params = fact_dict.get("parameters", [])
    param_count = len(raw_params)
    calls = fact_dict.get("calls", [])
    call_count = len(calls)
    snippet = fact_dict.get("source_snippet", "")
    has_branching = any(kw in snippet for kw in ("if ", "elif ", "try:", "for ", "while ", "match "))

    if line_count <= 8 and param_count <= 2 and call_count <= 1 and not has_branching:
        return "simple"
    elif line_count > 25 or param_count >= 5 or call_count >= 4:
        return "complex"
    return "medium"


def build_signature_string(fact_dict: Dict[str, Any]) -> str:
    """Builds authoritative Python signature string deterministically from AST facts."""
    fn_name = fact_dict.get("name", "function")
    is_async = fact_dict.get("is_async", False)
    raw_params = fact_dict.get("parameters", [])
    return_type = fact_dict.get("return_type") or "Unknown"

    param_strs: List[str] = []
    for p in raw_params:
        if isinstance(p, dict):
            p_name = p.get("name", "")
            p_type = p.get("type") or p.get("type_annotation")
            p_default = p.get("default") or p.get("default_value")
        elif hasattr(p, "name"):
            p_name = p.name
            p_type = getattr(p, "type_annotation", None)
            p_default = getattr(p, "default_value", None)
        else:
            p_name = str(p)
            p_type = None
            p_default = None

        part = p_name
        if p_type and p_type not in ("Unknown", "None", ""):
            part += f": {p_type}"
        if p_default is not None and str(p_default).strip() not in ("None", ""):
            part += f" = {p_default}"
        param_strs.append(part)

    prefix = "async def " if is_async else "def "
    sig = f"{prefix}{fn_name}({', '.join(param_strs)})"
    if return_type and return_type not in ("Unknown", "None", ""):
        sig += f" -> {return_type}"
    return sig


class PromptBuilder:
    """Builds grounded prompts combining AST-extracted facts and source code context."""

    @staticmethod
    def get_system_prompt() -> str:
        """Returns the grounding system prompt."""
        return SYSTEM_PROMPT.strip()

    @staticmethod
    def build_user_prompt(fact: Union[FunctionFact, Dict[str, Any]]) -> str:
        """
        Builds the user prompt presenting AST facts as the authoritative signature
        and source code as contextual evidence for behavior.
        """
        fact_dict = _normalize_fact(fact)

        fn_name = fact_dict.get("name", "unknown_function")
        class_name = fact_dict.get("class_name")
        file_path = fact_dict.get("file_path", "unknown_file.py")
        is_async = fact_dict.get("is_async", False)
        is_method = fact_dict.get("is_method", False)
        decorators = fact_dict.get("decorators", [])
        calls = fact_dict.get("calls", [])
        return_type = fact_dict.get("return_type") or "Unknown"
        raw_params = fact_dict.get("parameters", [])
        existing_doc = fact_dict.get("existing_docstring") or fact_dict.get("docstring")
        source_snippet = fact_dict.get("source_snippet", "").strip()

        # Format parameters table
        formatted_params: List[Dict[str, Any]] = []
        for p in raw_params:
            if isinstance(p, dict):
                p_name = p.get("name", "")
                p_type = p.get("type") or p.get("type_annotation") or "Unknown"
                p_default = p.get("default") or p.get("default_value")
                is_pos = p.get("is_positional_only", False)
                is_kw = p.get("is_keyword_only", False)
            elif hasattr(p, "name"):
                p_name = p.name
                p_type = getattr(p, "type_annotation", None) or "Unknown"
                p_default = getattr(p, "default_value", None)
                is_pos = getattr(p, "is_positional_only", False)
                is_kw = getattr(p, "is_keyword_only", False)
            else:
                p_name = str(p)
                p_type = "Unknown"
                p_default = None
                is_pos = False
                is_kw = False

            formatted_params.append({
                "name": p_name,
                "type": p_type,
                "default": p_default,
                "is_positional_only": is_pos,
                "is_keyword_only": is_kw,
            })

        complexity = estimate_complexity(fact_dict)
        signature = build_signature_string(fact_dict)

        # Build prompt sections
        prompt_parts: List[str] = [
            "### TASK: GENERATE GROUNDED TECHNICAL DOCUMENTATION",
            f"Assessed Complexity: {complexity.upper()} (Depth requirement: {'concise but complete' if complexity == 'simple' else 'detailed explanation with examples' if complexity == 'medium' else 'comprehensive technical documentation'})",
            "",
            "### [IMMUTABLE AST-EXTRACTED FACTS - SOURCE OF TRUTH]",
            "The following facts are extracted deterministically by Tree-Sitter AST parser.",
            "You MUST use these exact facts for signature, names, types, and defaults.",
            f"- Function Name: {fn_name}",
            f"- Class Name: {class_name if class_name else 'None (Top-level function)'}",
            f"- File Path: {file_path}",
            f"- Complete Verified Signature: {signature}",
            f"- Is Async: {is_async}",
            f"- Is Method: {is_method}",
            f"- Decorators: {', '.join(decorators) if decorators else 'None'}",
            f"- Return Type: {return_type}",
            f"- Calls Detected in Body: {', '.join(calls) if calls else 'None'}",
            "",
            "Parameters Specification (Strict Ground Truth):",
            json.dumps(formatted_params, indent=2),
            "",
        ]

        if existing_doc:
            prompt_parts.extend([
                "### [EXISTING DOCSTRING IN CODE (IF ANY)]",
                existing_doc.strip(),
                "",
            ])

        prompt_parts.extend([
            "### [SOURCE CODE SNIPPET (FOR BEHAVIORAL EVIDENCE ONLY)]",
            "Use this source code ONLY to understand function behavior, logic, exceptions raised,",
            "and usage patterns. DO NOT use this to alter or guess the function signature.",
            "```python",
            source_snippet if source_snippet else f"def {fn_name}(...): ...",
            "```",
            "",
            "### [REQUIRED DOCUMENTATION SECTIONS]",
            "1. Function Overview: Explain what the function does, purpose in the application, and role in module.",
            "2. Function Signature: Complete verified signature, parameters, return type, and async status.",
            "3. Parameters: Detailed description, data types, required/optional status, constraints.",
            "4. Return Value: Return type, meaning, and possible return conditions.",
            "5. Internal Logic: Execution step by step, conditional branches, calculations, and function calls.",
            "6. Usage Examples: Valid Python example with realistic arguments (and async await if async).",
            "7. Edge Cases: Boundary conditions, empty/null inputs, or state 'None documented'.",
            "8. Exceptions and Error Handling: Exceptions explicitly raised or handled.",
            "9. Dependencies and Related Functions: Imported modules, internal function calls, related classes.",
            "10. Side Effects and Limitations: Database writes, file ops, network calls, state mutations only when supported by code.",
            "",
            "### [REQUIRED JSON OUTPUT SCHEMA]",
            "Respond ONLY with a JSON object conforming to the following structure:",
            """{
  "function_name": "<exact function name>",
  "description": "<comprehensive explanation of what the function does based strictly on code evidence>",
  "overview": "<detailed function overview: what it does, its purpose, its role in module, and important behavior>",
  "signature": "<complete function signature>",
  "parameters": [
    {
      "name": "<exact parameter name from AST facts>",
      "type": "<exact type from AST facts or 'Unknown'>",
      "default": "<exact default value from AST facts or null if none>",
      "required": <true if no default value, false otherwise>,
      "constraints": "<constraints, accepted values, or null if none established by source>",
      "description": "<functional description of parameter role and purpose based on code evidence>"
    }
  ],
  "return_type": "<exact return type from AST facts or 'Unknown'>",
  "return_description": "<description of returned value, or null if void/unsupported>",
  "internal_logic": [
    "<step 1 in execution, describing conditional branches, transformations, or calls>",
    "<step 2 ...>"
  ],
  "usage_example": "<clean, executable Python code snippet demonstrating invocation using only verified facts>",
  "edge_cases": [
    "<boundary condition, null input behavior, or edge case handled by code>"
  ],
  "exceptions": [
    {
      "exception_type": "<exact Exception class name raised in code, e.g. ValueError>",
      "condition": "<exact conditions under which this exception is raised>"
    }
  ],
  "dependencies": [
    "<relevant imported module or internal function call verified in code>"
  ],
  "side_effects": [
    "<database writes, file ops, network calls, or state mutations supported by code, or 'None'>"
  ],
  "unknown_fields": [
    "<list of unannotated parameters, unannotated return types, or unknown behaviors>"
  ],
  "complexity_level": "<simple | medium | complex>"
}""",
        ])

        return "\n".join(prompt_parts)

    @classmethod
    def build_prompt(
        cls, fact: Union[FunctionFact, Dict[str, Any]]
    ) -> Tuple[str, str]:
        """Returns tuple of (system_prompt, user_prompt)."""
        return cls.get_system_prompt(), cls.build_user_prompt(fact)
