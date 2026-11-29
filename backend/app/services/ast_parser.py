"""
AST Parser — Uses Tree-Sitter (with standard AST fallback) to extract Python function facts.
Deterministic code intelligence for API Documentation Copilot.
"""
from __future__ import annotations

import ast
import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class ParameterFact:
    """Represents a single function parameter fact."""
    name: str
    type_annotation: Optional[str] = None
    default_value: Optional[str] = None
    is_positional_only: bool = False
    is_keyword_only: bool = False

    def to_dict(self) -> Dict[str, Any]:
        """Structured JSON representation matching PRD specifications."""
        return {
            "name": self.name,
            "type": self.type_annotation,
            "default": self.default_value,
            "type_annotation": self.type_annotation,
            "default_value": self.default_value,
            "is_positional_only": self.is_positional_only,
            "is_keyword_only": self.is_keyword_only,
        }


@dataclass
class FunctionFact:
    """Represents an extracted Python function or method fact."""
    name: str
    file_path: str
    class_name: Optional[str]
    parameters: List[ParameterFact]
    return_type: Optional[str]
    existing_docstring: Optional[str]
    decorators: List[str]
    line_start: int
    line_end: int
    is_async: bool
    is_method: bool
    source_snippet: str
    signature_hash: str = field(default="")
    calls: List[str] = field(default_factory=list)

    @property
    def docstring(self) -> Optional[str]:
        return self.existing_docstring

    def to_dict(self) -> Dict[str, Any]:
        """Structured JSON representation matching PRD specifications."""
        return {
            "name": self.name,
            "file_path": self.file_path,
            "class_name": self.class_name,
            "parameters": [p.to_dict() for p in self.parameters],
            "return_type": self.return_type,
            "docstring": self.existing_docstring,
            "existing_docstring": self.existing_docstring,
            "decorators": self.decorators,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "is_async": self.is_async,
            "is_method": self.is_method,
            "source_snippet": self.source_snippet,
            "signature_hash": self.signature_hash,
            "calls": self.calls,
        }


# ---------------------------------------------------------------------------
# Tree-Sitter Initialization
# ---------------------------------------------------------------------------

_parser = None
_PY_LANGUAGE = None
_tree_sitter_available = None


def _get_tree_sitter_parser():
    """Initializes Tree-Sitter parser with Python grammar."""
    global _parser, _PY_LANGUAGE, _tree_sitter_available
    if _parser is not None:
        return _parser, _PY_LANGUAGE

    if _tree_sitter_available is False:
        return None, None

    try:
        from tree_sitter import Language, Parser
        import tree_sitter_python as tspython

        try:
            PY_LANGUAGE = Language(tspython.language(), "python")
        except TypeError:
            PY_LANGUAGE = Language(tspython.language())

        parser = Parser()
        if hasattr(parser, "set_language"):
            parser.set_language(PY_LANGUAGE)
        else:
            parser.language = PY_LANGUAGE
        _parser = parser
        _PY_LANGUAGE = PY_LANGUAGE
        _tree_sitter_available = True
        logger.info("Tree-Sitter Python parser successfully initialized")
        return _parser, _PY_LANGUAGE
    except Exception as exc:
        _tree_sitter_available = False
        logger.warning(f"Tree-Sitter initialization failed ({exc}). Using standard AST engine as fallback.")
        return None, None


# ---------------------------------------------------------------------------
# Tree-Sitter Extraction Logic
# ---------------------------------------------------------------------------

def _node_text(node, source_code: bytes) -> str:
    """Extract string text for a given tree-sitter node."""
    if node is None:
        return ""
    return source_code[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def extract_parameters_tree_sitter(params_node, source_code: bytes) -> List[ParameterFact]:
    """Extract function parameters using Tree-Sitter syntax tree."""
    params: List[ParameterFact] = []
    if params_node is None:
        return params

    is_keyword_only = False
    saw_slash = False

    for child in params_node.children:
        t = child.type
        if t in ("(", ")", ",", "comment"):
            continue

        # Positional-only separator
        if t in ("/", "positional_separator") or _node_text(child, source_code).strip() == "/":
            saw_slash = True
            # Mark all preceding collected parameters as positional-only
            for p in params:
                p.is_positional_only = True
            continue

        # Keyword-only separator (bare *)
        if t in ("*", "keyword_separator") or _node_text(child, source_code).strip() == "*":
            is_keyword_only = True
            continue

        # *args parameter
        if t in ("list_splat_pattern", "list_splat"):
            is_keyword_only = True
            splat_name = _node_text(child, source_code).strip()
            if not splat_name.startswith("*"):
                splat_name = "*" + splat_name
            params.append(ParameterFact(
                name=splat_name,
                is_positional_only=False,
                is_keyword_only=False,
            ))
            continue

        # **kwargs parameter
        if t in ("dictionary_splat_pattern", "dictionary_splat"):
            dict_name = _node_text(child, source_code).strip()
            if not dict_name.startswith("**"):
                dict_name = "**" + dict_name
            params.append(ParameterFact(
                name=dict_name,
                is_positional_only=False,
                is_keyword_only=True,
            ))
            continue

        name = None
        type_annotation = None
        default_value = None
        param_is_kw_only = is_keyword_only

        if t == "identifier":
            name = _node_text(child, source_code).strip()
        elif t == "typed_parameter":
            type_node = child.child_by_field_name("type")
            type_annotation = _node_text(type_node, source_code).strip() if type_node else None
            name_node = child.child_by_field_name("name")
            if not name_node and child.children:
                name_node = child.children[0]
            if name_node:
                name = _node_text(name_node, source_code).strip()
                if name_node.type in ("list_splat_pattern", "list_splat") or (name.startswith("*") and not name.startswith("**")):
                    param_is_kw_only = False
                    is_keyword_only = True
                elif name_node.type in ("dictionary_splat_pattern", "dictionary_splat") or name.startswith("**"):
                    param_is_kw_only = True
        elif t == "default_parameter":
            name_node = child.child_by_field_name("name") or (child.children[0] if child.children else None)
            value_node = child.child_by_field_name("value") or (child.children[-1] if child.children else None)
            name = _node_text(name_node, source_code).strip() if name_node else None
            default_value = _node_text(value_node, source_code).strip() if value_node else None
        elif t == "typed_default_parameter":
            name_node = child.child_by_field_name("name") or (child.children[0] if child.children else None)
            type_node = child.child_by_field_name("type")
            value_node = child.child_by_field_name("value") or (child.children[-1] if child.children else None)
            name = _node_text(name_node, source_code).strip() if name_node else None
            type_annotation = _node_text(type_node, source_code).strip() if type_node else None
            default_value = _node_text(value_node, source_code).strip() if value_node else None

        if name:
            params.append(ParameterFact(
                name=name,
                type_annotation=type_annotation,
                default_value=default_value,
                is_positional_only=False,
                is_keyword_only=param_is_kw_only,
            ))

    return params


def extract_calls_tree_sitter(body_node, source_code: bytes) -> List[str]:
    """Extract call relationships (function calls) made within a body node."""
    calls: List[str] = []
    seen: Set[str] = set()

    def walk_calls(node):
        if node is None:
            return
        # Stop at nested function definitions to avoid attributing nested calls to parent
        if node.type in ("function_definition", "decorated_definition", "class_definition"):
            return

        if node.type == "call":
            fn_child = node.child_by_field_name("function")
            if fn_child:
                call_name = _node_text(fn_child, source_code).strip()
                if call_name and call_name not in seen:
                    seen.add(call_name)
                    calls.append(call_name)

        for child in node.children:
            walk_calls(child)

    if body_node:
        for child in body_node.children:
            walk_calls(child)

    return calls


def extract_functions_tree_sitter(
    node,
    source_code: bytes,
    file_path: str,
    class_name: Optional[str] = None,
    is_direct_method: bool = False,
) -> List[FunctionFact]:
    """Recursively extracts function and method facts from Tree-Sitter AST."""
    facts: List[FunctionFact] = []

    for child in node.children:
        if child.type in ("function_definition", "decorated_definition"):
            decorators: List[str] = []
            fn_node = child

            if child.type == "decorated_definition":
                for sub in child.children:
                    if sub.type == "decorator":
                        decorators.append(_node_text(sub, source_code).strip())
                    elif sub.type in ("function_definition", "async_function"):
                        fn_node = sub

            if fn_node.type not in ("function_definition", "async_function"):
                for sub in child.children:
                    if sub.type in ("function_definition", "async_function"):
                        fn_node = sub
                        break

            # Async detection
            is_async = (
                fn_node.type == "async_function"
                or any(
                    c.type == "async" or _node_text(c, source_code).strip() == "async"
                    for c in fn_node.children
                )
            )

            name_node = fn_node.child_by_field_name("name")
            if not name_node:
                continue
            fn_name = _node_text(name_node, source_code).strip()

            params_node = fn_node.child_by_field_name("parameters")
            parameters = extract_parameters_tree_sitter(params_node, source_code)

            return_type_node = fn_node.child_by_field_name("return_type")
            return_type = (
                _node_text(return_type_node, source_code).lstrip("->").strip()
                if return_type_node else None
            )

            body_node = fn_node.child_by_field_name("body")
            existing_docstring = None
            if body_node and body_node.children:
                first_stmt = body_node.children[0]
                if first_stmt.type == "expression_statement":
                    expr = first_stmt.children[0] if first_stmt.children else None
                    if expr and expr.type == "string":
                        raw_str = _node_text(expr, source_code).strip()
                        # Clean triple and single quotes
                        for quote in ('"""', "'''", '"', "'"):
                            if raw_str.startswith(quote) and raw_str.endswith(quote) and len(raw_str) >= len(quote) * 2:
                                raw_str = raw_str[len(quote):-len(quote)]
                                break
                        existing_docstring = raw_str.strip()

            # 1-indexed line numbers
            line_start = fn_node.start_point[0] + 1
            line_end = fn_node.end_point[0] + 1

            outer_node = child if child.type == "decorated_definition" else fn_node
            source_snippet = _node_text(outer_node, source_code)
            calls = extract_calls_tree_sitter(body_node, source_code)

            fact = FunctionFact(
                name=fn_name,
                file_path=file_path,
                class_name=class_name if is_direct_method else None,
                parameters=parameters,
                return_type=return_type,
                existing_docstring=existing_docstring,
                decorators=decorators,
                line_start=line_start,
                line_end=line_end,
                is_async=is_async,
                is_method=is_direct_method,
                source_snippet=source_snippet,
                calls=calls,
            )
            fact.signature_hash = compute_signature_hash(fact)
            facts.append(fact)

            # Recurse into body to extract nested functions
            if body_node:
                nested_facts = extract_functions_tree_sitter(
                    body_node,
                    source_code,
                    file_path,
                    class_name=None,
                    is_direct_method=False,
                )
                facts.extend(nested_facts)

        elif child.type == "class_definition":
            cls_name_node = child.child_by_field_name("name")
            cls_name = _node_text(cls_name_node, source_code).strip() if cls_name_node else "UnknownClass"
            body = child.child_by_field_name("body")
            if body:
                facts.extend(
                    extract_functions_tree_sitter(
                        body,
                        source_code,
                        file_path,
                        class_name=cls_name,
                        is_direct_method=True,
                    )
                )

        elif child.type in ("module", "block", "suite"):
            facts.extend(
                extract_functions_tree_sitter(
                    child,
                    source_code,
                    file_path,
                    class_name=class_name,
                    is_direct_method=is_direct_method,
                )
            )

    return facts


# ---------------------------------------------------------------------------
# Fallback Python AST Engine (Zero C-dependency fallback)
# ---------------------------------------------------------------------------

class FallbackASTVisitor(ast.NodeVisitor):
    """Extracts function facts using standard Python ast module."""

    def __init__(self, source_lines: List[str], file_path: str):
        self.source_lines = source_lines
        self.file_path = file_path
        self.facts: List[FunctionFact] = []
        self._class_stack: List[str] = []

    def visit_ClassDef(self, node: ast.ClassDef):
        self._class_stack.append(node.name)
        # Visit child nodes
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._extract_function(item, is_method=True)
            else:
                self.visit(item)
        self._class_stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef):
        self._extract_function(node, is_method=bool(self._class_stack))

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef):
        self._extract_function(node, is_method=bool(self._class_stack))

    def _extract_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, is_method: bool):
        is_async = isinstance(node, ast.AsyncFunctionDef)
        class_name = self._class_stack[-1] if self._class_stack and is_method else None

        # Extract parameters
        parameters: List[ParameterFact] = []
        args_node = node.args

        # 1. Positional-only args
        posonly_count = len(getattr(args_node, "posonlyargs", []))
        posonly_defaults_start = posonly_count - (len(args_node.defaults) - len(args_node.args))
        for idx, arg in enumerate(getattr(args_node, "posonlyargs", [])):
            type_ann = ast.unparse(arg.annotation) if arg.annotation else None
            default_val = None
            if idx >= posonly_defaults_start and 0 <= idx - posonly_defaults_start < len(args_node.defaults):
                default_val = ast.unparse(args_node.defaults[idx - posonly_defaults_start])
            parameters.append(ParameterFact(
                name=arg.arg,
                type_annotation=type_ann,
                default_value=default_val,
                is_positional_only=True,
                is_keyword_only=False,
            ))

        # 2. Standard positional / keyword args
        num_args = len(args_node.args)
        num_defaults = len(args_node.defaults)
        defaults_offset = num_args - num_defaults

        for idx, arg in enumerate(args_node.args):
            type_ann = ast.unparse(arg.annotation) if arg.annotation else None
            default_val = None
            if idx >= defaults_offset:
                def_idx = idx - defaults_offset
                if 0 <= def_idx < len(args_node.defaults):
                    default_val = ast.unparse(args_node.defaults[def_idx])

            parameters.append(ParameterFact(
                name=arg.arg,
                type_annotation=type_ann,
                default_value=default_val,
                is_positional_only=False,
                is_keyword_only=False,
            ))

        # 3. *vararg
        if args_node.vararg:
            parameters.append(ParameterFact(
                name="*" + args_node.vararg.arg,
                type_annotation=ast.unparse(args_node.vararg.annotation) if args_node.vararg.annotation else None,
                is_positional_only=False,
                is_keyword_only=False,
            ))

        # 4. Keyword-only args
        for idx, arg in enumerate(args_node.kwonlyargs):
            type_ann = ast.unparse(arg.annotation) if arg.annotation else None
            default_val = None
            if idx < len(args_node.kw_defaults) and args_node.kw_defaults[idx] is not None:
                default_val = ast.unparse(args_node.kw_defaults[idx])
            parameters.append(ParameterFact(
                name=arg.arg,
                type_annotation=type_ann,
                default_value=default_val,
                is_positional_only=False,
                is_keyword_only=True,
            ))

        # 5. **kwarg
        if args_node.kwarg:
            parameters.append(ParameterFact(
                name="**" + args_node.kwarg.arg,
                type_annotation=ast.unparse(args_node.kwarg.annotation) if args_node.kwarg.annotation else None,
                is_positional_only=False,
                is_keyword_only=True,
            ))

        # Return type
        return_type = ast.unparse(node.returns) if node.returns else None

        # Docstring
        existing_docstring = ast.get_docstring(node)

        # Decorators
        decorators = ["@" + ast.unparse(dec) for dec in node.decorator_list]

        # Line numbers
        line_start = node.lineno
        line_end = getattr(node, "end_lineno", node.lineno)

        # Source snippet
        if 1 <= line_start <= len(self.source_lines):
            end_bound = min(line_end, len(self.source_lines))
            source_snippet = "".join(self.source_lines[line_start - 1:end_bound])
        else:
            source_snippet = f"def {node.name}(...): ..."

        # Extract calls within body (excluding nested function bodies)
        calls: List[str] = []
        seen_calls: Set[str] = set()

        class CallVisitor(ast.NodeVisitor):
            def visit_FunctionDef(self, _):
                return  # Skip nested functions
            def visit_AsyncFunctionDef(self, _):
                return
            def visit_ClassDef(self, _):
                return
            def visit_Call(self, call_node: ast.Call):
                try:
                    cname = ast.unparse(call_node.func)
                    if cname and cname not in seen_calls:
                        seen_calls.add(cname)
                        calls.append(cname)
                except Exception:
                    pass
                self.generic_visit(call_node)

        for stmt in node.body:
            CallVisitor().visit(stmt)

        fact = FunctionFact(
            name=node.name,
            file_path=self.file_path,
            class_name=class_name,
            parameters=parameters,
            return_type=return_type,
            existing_docstring=existing_docstring,
            decorators=decorators,
            line_start=line_start,
            line_end=line_end,
            is_async=is_async,
            is_method=is_method,
            source_snippet=source_snippet,
            calls=calls,
        )
        fact.signature_hash = compute_signature_hash(fact)
        self.facts.append(fact)

        # Recurse for nested functions inside function body
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._extract_function(stmt, is_method=False)
            elif isinstance(stmt, ast.ClassDef):
                self.visit(stmt)


def _parse_file_fallback_ast(file_path: str, source_code: str) -> List[FunctionFact]:
    """Fallback parser using standard library ast module."""
    if not source_code.strip():
        return []
    try:
        tree = ast.parse(source_code, filename=file_path)
        source_lines = source_code.splitlines(keepends=True)
        visitor = FallbackASTVisitor(source_lines, file_path)
        visitor.visit(tree)
        return visitor.facts
    except SyntaxError as e:
        logger.warning(f"Syntax error in {file_path}: {e}")
        return []
    except Exception as e:
        logger.warning(f"Fallback AST parsing error in {file_path}: {e}")
        return []


# ---------------------------------------------------------------------------
# Public API & Canonical Normalization
# ---------------------------------------------------------------------------

def _normalize_type_str(type_str: Optional[str]) -> Optional[str]:
    """Normalizes type annotation string by stripping irrelevant whitespace and formatting."""
    if not type_str:
        return None
    s = re.sub(r"\s+", " ", str(type_str).strip())
    # Remove whitespace around delimiters like |, [, ], ,, *, ->, :
    s = re.sub(r"\s*([|\[\],*>\-:])\s*", r"\1", s)
    s = s.replace("- >", "->")
    return s.strip()


def _normalize_val_str(val_str: Optional[str]) -> Optional[str]:
    """Normalizes default value string by removing non-semantic whitespace."""
    if val_str is None:
        return None
    s = re.sub(r"\s+", " ", str(val_str).strip())
    # Remove whitespace around operators/delimiters like commas, colons, brackets, equals
    s = re.sub(r"\s*([,:=+\-*/\[\](){}])\s*", r"\1", s)
    return s.strip()


def format_canonical_signature(
    name: Union[str, FunctionFact, Dict[str, Any], Any],
    parameters: Optional[List[Any]] = None,
    return_type: Optional[str] = None,
) -> str:
    """
    Renders human-readable canonical signature preserving parameter order,
    names, types, defaults, and return annotations.
    Accepts (name, parameters, return_type) or directly a FunctionFact / dict.
    """
    if isinstance(name, (FunctionFact, dict)) or (parameters is None and hasattr(name, "parameters")):
        fact = name
        if isinstance(fact, dict):
            fn_name = fact.get("name", "")
            parameters = fact.get("parameters", [])
            return_type = fact.get("return_type") or fact.get("return_annotation")
        else:
            fn_name = getattr(fact, "name", "")
            parameters = getattr(fact, "parameters", [])
            return_type = getattr(fact, "return_type", None) or getattr(fact, "return_annotation", None)
    else:
        fn_name = str(name)
        if parameters is None:
            parameters = []

    param_strs = []
    for p in parameters:
        p_name = getattr(p, "name", None) or (p.get("name") if isinstance(p, dict) else str(p))
        p_type = getattr(p, "type_annotation", None) or (
            p.get("type_annotation") if isinstance(p, dict) else (p.get("type") if isinstance(p, dict) else None)
        )
        p_default = getattr(p, "default_value", None) or (
            p.get("default_value") if isinstance(p, dict) else (p.get("default") if isinstance(p, dict) else None)
        )
        norm_type = _normalize_type_str(p_type)
        norm_default = _normalize_val_str(p_default)

        part = p_name
        if norm_type:
            part += f": {norm_type}"
        if norm_default is not None:
            part += f" = {norm_default}"
        param_strs.append(part)

    ret_str = f" -> {_normalize_type_str(return_type)}" if return_type else ""
    return f"{fn_name}({', '.join(param_strs)}){ret_str}"


def compute_signature_hash(fact: Union[FunctionFact, Dict[str, Any], Any]) -> str:
    """
    Computes deterministic SHA-256 hash of canonical function signature.
    Considers:
      - Function name
      - Parameter names
      - Parameter order (exact sequence)
      - Parameter types (whitespace normalized)
      - Default values (whitespace normalized)
      - Return type annotation (whitespace normalized)

    Irrelevant whitespace and code formatting do not change the hash.
    Accepts FunctionFact instances, ORM models, or dictionaries.
    """
    if isinstance(fact, dict):
        fn_name = fact.get("name", "")
        raw_params = fact.get("parameters", [])
        return_type = fact.get("return_type")
    else:
        fn_name = getattr(fact, "name", "")
        raw_params = getattr(fact, "parameters", [])
        return_type = getattr(fact, "return_type", None)

    params_parts = []
    for p in raw_params:
        if isinstance(p, dict):
            p_name = str(p.get("name", "")).strip()
            p_type = _normalize_type_str(p.get("type_annotation") or p.get("type"))
            p_default = _normalize_val_str(p.get("default_value") or p.get("default"))
            is_pos = p.get("is_positional_only", False)
            is_kw = p.get("is_keyword_only", False)
        else:
            p_name = getattr(p, "name", "").strip()
            p_type = _normalize_type_str(getattr(p, "type_annotation", None))
            p_default = _normalize_val_str(getattr(p, "default_value", None))
            is_pos = getattr(p, "is_positional_only", False)
            is_kw = getattr(p, "is_keyword_only", False)

        flags = ""
        if is_pos:
            flags += "/pos"
        if is_kw:
            flags += "/kw"
        params_parts.append(f"{p_name}:{p_type}={p_default}{flags}")

    params_canonical = ", ".join(params_parts)
    ret_type_canonical = _normalize_type_str(return_type)
    canonical = f"{fn_name.strip()}({params_canonical}) -> {ret_type_canonical}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def describe_signature_diff(
    old_name: Any,
    old_parameters: Any = None,
    old_return: Optional[str] = None,
    new_name: Optional[str] = None,
    new_parameters: Optional[List[Any]] = None,
    new_return: Optional[str] = None,
) -> str:
    """
    Produces a detailed, human-readable description of differences between
    old and new function signatures.
    Supports either:
      1. describe_signature_diff(old_name, old_params, old_ret, new_name, new_params, new_ret)
      2. describe_signature_diff(old_sig_or_fact, new_sig_or_fact)
    """
    if new_parameters is None and new_name is None:
        # Two-argument form: describe_signature_diff(old_obj, new_obj)
        old_obj = old_name
        new_obj = old_parameters

        # Check if both are FunctionFact / dict objects
        def _unpack(obj: Any):
            if isinstance(obj, dict):
                return obj.get("name", ""), obj.get("parameters", []), obj.get("return_type")
            elif hasattr(obj, "name") and hasattr(obj, "parameters"):
                return getattr(obj, "name", ""), getattr(obj, "parameters", []), getattr(obj, "return_type", None)
            return None

        old_unpacked = _unpack(old_obj)
        new_unpacked = _unpack(new_obj)
        if old_unpacked and new_unpacked:
            old_name, old_parameters, old_return = old_unpacked
            new_name, new_parameters, new_return = new_unpacked
        else:
            # They are formatted signature strings
            old_str = str(old_obj).strip()
            new_str = str(new_obj).strip()
            if old_str == new_str:
                return "No changes detected."
            return f"Signature changed from `{old_str}` to `{new_str}`."

    changes: List[str] = []

    if old_name != new_name:
        changes.append(f"Function renamed from '{old_name}' to '{new_name}'")

    # Normalize parameters to dicts
    def to_p_dict(p: Any) -> Dict[str, Any]:
        if isinstance(p, dict):
            return {
                "name": str(p.get("name", "")).strip(),
                "type": _normalize_type_str(p.get("type_annotation") or p.get("type")),
                "default": _normalize_val_str(p.get("default_value") or p.get("default")),
            }
        return {
            "name": getattr(p, "name", "").strip(),
            "type": _normalize_type_str(getattr(p, "type_annotation", None)),
            "default": _normalize_val_str(getattr(p, "default_value", None)),
        }

    old_p_list = [to_p_dict(p) for p in (old_parameters or [])]
    new_p_list = [to_p_dict(p) for p in (new_parameters or [])]

    old_names = [p["name"] for p in old_p_list]
    new_names = [p["name"] for p in new_p_list]

    old_map = {p["name"]: p for p in old_p_list}
    new_map = {p["name"]: p for p in new_p_list}

    # Added and removed parameters
    added = [n for n in new_names if n not in old_map]
    removed = [n for n in old_names if n not in new_map]

    # Detect parameter rename (e.g. 1 removed, 1 added at same position or with matching type)
    if len(removed) == 1 and len(added) == 1:
        rem_name = removed[0]
        add_name = added[0]
        rem_p = old_map[rem_name]
        add_p = new_map[add_name]
        if rem_p["type"] == add_p["type"]:
            changes.append(f"Parameter '{rem_name}' renamed to '{add_name}'")
            removed = []
            added = []

    if added:
        changes.append(f"Added parameter(s): {', '.join(added)}")

    if removed:
        changes.append(f"Removed parameter(s): {', '.join(removed)}")

    # Parameter reordering (when names are same set but different order)
    common_old_order = [n for n in old_names if n in new_map]
    common_new_order = [n for n in new_names if n in old_map]
    if common_old_order != common_new_order and not added and not removed:
        changes.append(f"Parameter order changed: ({', '.join(old_names)}) -> ({', '.join(new_names)})")

    # Changed types or defaults for common parameters
    for n in common_old_order:
        op = old_map[n]
        np = new_map[n]
        if op["type"] != np["type"]:
            changes.append(f"Parameter '{n}' type changed: '{op['type']}' -> '{np['type']}'")
        if op["default"] != np["default"]:
            changes.append(f"Parameter '{n}' default changed: '{op['default']}' -> '{np['default']}'")

    # Return type changes
    old_ret_norm = _normalize_type_str(old_return)
    new_ret_norm = _normalize_type_str(new_return)
    if old_ret_norm != new_ret_norm:
        changes.append(f"Return type changed: '{old_ret_norm}' -> '{new_ret_norm}'")

    return "; ".join(changes) if changes else "Signature changed"


def parse_file(file_path: str, source_code: str) -> List[FunctionFact]:
    """
    Parses a Python source file and extracts all function/method facts.
    Tolerates syntax errors and handles empty files safely.
    """
    import time
    t0 = time.perf_counter()

    if not source_code or not source_code.strip():
        return []

    results = []
    parser, _ = _get_tree_sitter_parser()
    if parser is not None:
        try:
            source_bytes = source_code.encode("utf-8")
            tree = parser.parse(source_bytes)
            results = extract_functions_tree_sitter(tree.root_node, source_bytes, file_path)
        except Exception as exc:
            logger.warning(f"Tree-Sitter parse failed for {file_path} ({exc}). Using AST fallback.")
            results = _parse_file_fallback_ast(file_path, source_code)
    else:
        results = _parse_file_fallback_ast(file_path, source_code)

    try:
        from app.core.observability import metrics_tracker
        metrics_tracker.record_ast_parse(time.perf_counter() - t0)
    except Exception:
        pass

    return results


def parse_source(source_code: str, file_path: str = "<unknown>") -> List[FunctionFact]:
    """Parses a Python source string directly and returns extracted FunctionFacts."""
    return parse_file(file_path, source_code)


def parse_python_repository(repo_dir: str) -> List[FunctionFact]:
    """Walks and parses all Python source files in a repository directory."""
    from app.services.ingestion_service import walk_python_files

    all_facts: List[FunctionFact] = []
    for path in walk_python_files(repo_dir):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                source = f.read()
            rel_path = str(path.relative_to(repo_dir)).replace("\\", "/")
            facts = parse_file(rel_path, source)
            all_facts.extend(facts)
        except Exception as e:
            logger.warning(f"Error parsing file {path}: {e}")

    return all_facts
