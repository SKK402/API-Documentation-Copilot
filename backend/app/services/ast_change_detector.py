"""
AST Change Detector — Advanced Python code and AST structural comparison,
function signature diffing, parameter analysis, and formatting detection.
"""
from __future__ import annotations

import ast
import difflib
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Set

from app.services.ast_parser import FunctionFact, parse_file, describe_signature_diff

logger = logging.getLogger(__name__)


@dataclass
class FunctionChangeDetail:
    """Detailed structural difference record for a single Python function."""
    function_name: str
    file_path: str
    change_type: str  # ADDED, REMOVED, MODIFIED, PARAMETER_CHANGE, RETURN_TYPE_CHANGE, DECORATOR_CHANGE, ASYNC_CHANGE, FORMATTING_ONLY
    previous_signature: Optional[str] = None
    new_signature: Optional[str] = None
    previous_line_start: Optional[int] = None
    previous_line_end: Optional[int] = None
    new_line_start: Optional[int] = None
    new_line_end: Optional[int] = None
    changed_parameters: List[Dict[str, Any]] = field(default_factory=list)
    is_formatting_only: bool = False
    diff_snippet: Optional[str] = None
    change_summary: str = ""
    old_fact: Optional[FunctionFact] = None
    new_fact: Optional[FunctionFact] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "function_name": self.function_name,
            "file_path": self.file_path,
            "change_type": self.change_type,
            "previous_signature": self.previous_signature,
            "new_signature": self.new_signature,
            "previous_line_start": self.previous_line_start,
            "previous_line_end": self.previous_line_end,
            "new_line_start": self.new_line_start,
            "new_line_end": self.new_line_end,
            "changed_parameters": self.changed_parameters,
            "is_formatting_only": self.is_formatting_only,
            "diff_snippet": self.diff_snippet,
            "change_summary": self.change_summary,
        }


@dataclass
class FileChangeDetail:
    """Detailed change outcome for a single file."""
    file_path: str
    previous_file_path: Optional[str] = None
    change_type: str = "MODIFIED"  # ADDED, MODIFIED, DELETED, RENAMED
    is_formatting_only: bool = False
    diff_content: Optional[str] = None
    lines_added: int = 0
    lines_deleted: int = 0
    function_changes: List[FunctionChangeDetail] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_path": self.file_path,
            "previous_file_path": self.previous_file_path,
            "change_type": self.change_type,
            "is_formatting_only": self.is_formatting_only,
            "diff_content": self.diff_content,
            "lines_added": self.lines_added,
            "lines_deleted": self.lines_deleted,
            "function_changes": [fc.to_dict() for fc in self.function_changes],
        }


def format_signature(fact: FunctionFact) -> str:
    """Renders a clean Python function signature string."""
    params_str = []
    for p in fact.parameters:
        s = p.name
        if p.type_annotation:
            s += f": {p.type_annotation}"
        if p.default_value is not None:
            s += f" = {p.default_value}"
        params_str.append(s)
    async_prefix = "async " if fact.is_async else ""
    class_prefix = f"{fact.class_name}." if fact.class_name else ""
    ret_str = f" -> {fact.return_type}" if fact.return_type else ""
    return f"{async_prefix}def {class_prefix}{fact.name}({', '.join(params_str)}){ret_str}"


def normalize_code_ast(source: str) -> Optional[str]:
    """
    Parses Python code and returns normalized AST dump stripped of
    line numbers, column offsets, comments, and whitespace differences.
    """
    if not source or not source.strip():
        return ""
    try:
        tree = ast.parse(source.strip())
        for node in ast.walk(tree):
            for attr in ("lineno", "col_offset", "end_lineno", "end_col_offset"):
                if hasattr(node, attr):
                    delattr(node, attr)
        return ast.dump(tree)
    except Exception:
        # Fallback normalize whitespace
        return re.sub(r"\s+", " ", source.strip())


def generate_diff(old_text: str, new_text: str, filename: str = "diff") -> str:
    """Generates unified diff between old and new text."""
    old_lines = old_text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    diff = difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile=f"a/{filename}",
        tofile=f"b/{filename}",
    )
    return "".join(diff)


class ASTChangeDetector:
    """
    Detects Python function-level additions, deletions, and modifications
    by parsing and comparing abstract syntax trees.
    """

    @staticmethod
    def compare_parameter_lists(
        old_fact: FunctionFact,
        new_fact: FunctionFact,
    ) -> List[Dict[str, Any]]:
        """Identifies specific changes in parameters: added, removed, type, default."""
        old_params = {p.name: p for p in old_fact.parameters}
        new_params = {p.name: p for p in new_fact.parameters}

        diffs: List[Dict[str, Any]] = []

        # Removed parameters
        for name, p in old_params.items():
            if name not in new_params:
                diffs.append({
                    "name": name,
                    "change": "REMOVED",
                    "old_type": p.type_annotation,
                    "old_default": p.default_value,
                })

        # Added parameters
        for name, p in new_params.items():
            if name not in old_params:
                diffs.append({
                    "name": name,
                    "change": "ADDED",
                    "new_type": p.type_annotation,
                    "new_default": p.default_value,
                })

        # Modified parameters
        for name, np in new_params.items():
            if name in old_params:
                op = old_params[name]
                p_changes = {}
                if (op.type_annotation or "").strip() != (np.type_annotation or "").strip():
                    p_changes["type_change"] = {
                        "old_type": op.type_annotation,
                        "new_type": np.type_annotation,
                    }
                if (op.default_value or "").strip() != (np.default_value or "").strip():
                    p_changes["default_change"] = {
                        "old_default": op.default_value,
                        "new_default": np.default_value,
                    }
                if p_changes:
                    diffs.append({
                        "name": name,
                        "change": "MODIFIED",
                        "details": p_changes,
                    })

        return diffs

    @classmethod
    def compare_function_facts(
        cls,
        old_fact: FunctionFact,
        new_fact: FunctionFact,
        file_path: str,
    ) -> Optional[FunctionChangeDetail]:
        """
        Compares old and new versions of the same function.
        Returns None if there is no code difference (or only line numbers shifted).
        """
        old_sig = format_signature(old_fact)
        new_sig = format_signature(new_fact)

        param_diffs = cls.compare_parameter_lists(old_fact, new_fact)
        decorators_changed = set(old_fact.decorators) != set(new_fact.decorators)
        async_changed = old_fact.is_async != new_fact.is_async
        return_changed = (old_fact.return_type or "").strip() != (new_fact.return_type or "").strip()

        old_ast = normalize_code_ast(old_fact.source_snippet)
        new_ast = normalize_code_ast(new_fact.source_snippet)
        ast_identical = (old_ast == new_ast)

        # Exact source text comparison
        source_identical = (old_fact.source_snippet.strip() == new_fact.source_snippet.strip())

        # If AST is identical and signatures match:
        if ast_identical and old_sig == new_sig and not decorators_changed and not async_changed:
            if source_identical:
                # Merely shifted line numbers, not modified
                return None
            else:
                # Formatting-only change (whitespace / comments)
                snippet_diff = generate_diff(old_fact.source_snippet, new_fact.source_snippet, file_path)
                return FunctionChangeDetail(
                    function_name=new_fact.name,
                    file_path=file_path,
                    change_type="FORMATTING_ONLY",
                    previous_signature=old_sig,
                    new_signature=new_sig,
                    previous_line_start=old_fact.line_start,
                    previous_line_end=old_fact.line_end,
                    new_line_start=new_fact.line_start,
                    new_line_end=new_fact.line_end,
                    changed_parameters=[],
                    is_formatting_only=True,
                    diff_snippet=snippet_diff,
                    change_summary="Formatting or comment changes only (AST structure unchanged)",
                    old_fact=old_fact,
                    new_fact=new_fact,
                )

        # Genuine code change detected
        summary_parts = []
        change_types = []

        if param_diffs:
            change_types.append("PARAMETER_CHANGE")
        if return_changed:
            change_types.append("RETURN_TYPE_CHANGE")
        if decorators_changed:
            change_types.append("DECORATOR_CHANGE")
            summary_parts.append(f"Decorators changed: {old_fact.decorators} -> {new_fact.decorators}")
        if async_changed:
            change_types.append("ASYNC_CHANGE")
            summary_parts.append(f"Async status changed from {old_fact.is_async} to {new_fact.is_async}")

        sig_diff = describe_signature_diff(old_fact, new_fact)
        if sig_diff and sig_diff != "No changes detected.":
            summary_parts.insert(0, sig_diff)

        if not change_types:
            change_types.append("MODIFIED")
            if not summary_parts:
                summary_parts.append("Function implementation modified")

        primary_change_type = change_types[0] if len(change_types) == 1 else "MODIFIED"

        snippet_diff = generate_diff(old_fact.source_snippet, new_fact.source_snippet, file_path)

        return FunctionChangeDetail(
            function_name=new_fact.name,
            file_path=file_path,
            change_type=primary_change_type,
            previous_signature=old_sig,
            new_signature=new_sig,
            previous_line_start=old_fact.line_start,
            previous_line_end=old_fact.line_end,
            new_line_start=new_fact.line_start,
            new_line_end=new_fact.line_end,
            changed_parameters=param_diffs,
            is_formatting_only=False,
            diff_snippet=snippet_diff,
            change_summary="; ".join(summary_parts),
            old_fact=old_fact,
            new_fact=new_fact,
        )

    @classmethod
    def analyze_file_changes(
        cls,
        file_path: str,
        old_content: Optional[str],
        new_content: Optional[str],
        previous_file_path: Optional[str] = None,
    ) -> FileChangeDetail:
        """
        Analyzes a single file's modifications between two versions:
        identifies added, deleted, modified functions, formatting status, and unified diff.
        """
        diff_text = ""
        lines_added = 0
        lines_deleted = 0

        # Handle added file
        if old_content is None and new_content is not None:
            diff_text = generate_diff("", new_content, file_path)
            lines_added = len(new_content.splitlines())
            new_facts = parse_file(file_path, new_content) if file_path.endswith(".py") else []
            func_changes = [
                FunctionChangeDetail(
                    function_name=f.name,
                    file_path=file_path,
                    change_type="ADDED",
                    previous_signature=None,
                    new_signature=format_signature(f),
                    previous_line_start=None,
                    previous_line_end=None,
                    new_line_start=f.line_start,
                    new_line_end=f.line_end,
                    changed_parameters=[p.to_dict() for p in f.parameters],
                    is_formatting_only=False,
                    diff_snippet=f.source_snippet,
                    change_summary=f"New function '{f.name}' added",
                    old_fact=None,
                    new_fact=f,
                )
                for f in new_facts
            ]
            return FileChangeDetail(
                file_path=file_path,
                previous_file_path=previous_file_path,
                change_type="ADDED",
                is_formatting_only=False,
                diff_content=diff_text,
                lines_added=lines_added,
                lines_deleted=0,
                function_changes=func_changes,
            )

        # Handle deleted file
        if old_content is not None and new_content is None:
            diff_text = generate_diff(old_content, "", file_path)
            lines_deleted = len(old_content.splitlines())
            old_facts = parse_file(file_path, old_content) if file_path.endswith(".py") else []
            func_changes = [
                FunctionChangeDetail(
                    function_name=f.name,
                    file_path=file_path,
                    change_type="REMOVED",
                    previous_signature=format_signature(f),
                    new_signature=None,
                    previous_line_start=f.line_start,
                    previous_line_end=f.line_end,
                    new_line_start=None,
                    new_line_end=None,
                    changed_parameters=[],
                    is_formatting_only=False,
                    diff_snippet=f.source_snippet,
                    change_summary=f"Function '{f.name}' removed",
                    old_fact=f,
                    new_fact=None,
                )
                for f in old_facts
            ]
            return FileChangeDetail(
                file_path=file_path,
                previous_file_path=previous_file_path,
                change_type="DELETED",
                is_formatting_only=False,
                diff_content=diff_text,
                lines_added=0,
                lines_deleted=lines_deleted,
                function_changes=func_changes,
            )

        # Modified file (or renamed)
        old_txt = old_content or ""
        new_txt = new_content or ""
        diff_text = generate_diff(old_txt, new_txt, file_path)

        for line in diff_text.splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                lines_added += 1
            elif line.startswith("-") and not line.startswith("---"):
                lines_deleted += 1

        change_type = "RENAMED" if previous_file_path and previous_file_path != file_path else "MODIFIED"

        if not file_path.endswith(".py"):
            return FileChangeDetail(
                file_path=file_path,
                previous_file_path=previous_file_path,
                change_type=change_type,
                is_formatting_only=False,
                diff_content=diff_text,
                lines_added=lines_added,
                lines_deleted=lines_deleted,
                function_changes=[],
            )

        old_facts = parse_file(file_path, old_txt)
        new_facts = parse_file(file_path, new_txt)

        old_by_key = {f"{(f.class_name + '.') if f.class_name else ''}{f.name}": f for f in old_facts}
        new_by_key = {f"{(f.class_name + '.') if f.class_name else ''}{f.name}": f for f in new_facts}

        func_changes: List[FunctionChangeDetail] = []

        # Removed functions
        for key, of in old_by_key.items():
            if key not in new_by_key:
                func_changes.append(
                    FunctionChangeDetail(
                        function_name=of.name,
                        file_path=file_path,
                        change_type="REMOVED",
                        previous_signature=format_signature(of),
                        new_signature=None,
                        previous_line_start=of.line_start,
                        previous_line_end=of.line_end,
                        new_line_start=None,
                        new_line_end=None,
                        changed_parameters=[],
                        is_formatting_only=False,
                        diff_snippet=of.source_snippet,
                        change_summary=f"Function '{of.name}' removed",
                        old_fact=of,
                        new_fact=None,
                    )
                )

        # Added functions
        for key, nf in new_by_key.items():
            if key not in old_by_key:
                func_changes.append(
                    FunctionChangeDetail(
                        function_name=nf.name,
                        file_path=file_path,
                        change_type="ADDED",
                        previous_signature=None,
                        new_signature=format_signature(nf),
                        previous_line_start=None,
                        previous_line_end=None,
                        new_line_start=nf.line_start,
                        new_line_end=nf.line_end,
                        changed_parameters=[p.to_dict() for p in nf.parameters],
                        is_formatting_only=False,
                        diff_snippet=nf.source_snippet,
                        change_summary=f"New function '{nf.name}' added",
                        old_fact=None,
                        new_fact=nf,
                    )
                )

        # Modified functions
        for key, nf in new_by_key.items():
            if key in old_by_key:
                of = old_by_key[key]
                diff_res = cls.compare_function_facts(of, nf, file_path)
                if diff_res is not None:
                    func_changes.append(diff_res)

        # File-level formatting check
        file_ast_identical = (normalize_code_ast(old_txt) == normalize_code_ast(new_txt))
        is_file_formatting_only = file_ast_identical and (old_txt.strip() != new_txt.strip())

        return FileChangeDetail(
            file_path=file_path,
            previous_file_path=previous_file_path,
            change_type=change_type,
            is_formatting_only=is_file_formatting_only,
            diff_content=diff_text,
            lines_added=lines_added,
            lines_deleted=lines_deleted,
            function_changes=func_changes,
        )
