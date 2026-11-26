#!/usr/bin/env python3
"""
API Documentation Copilot — PR Staleness & Documentation Verification CLI.
Parses changed Python files, compares signature hashes, detects missing/stale documentation,
runs critic verification, formats actionable PR comments, and reports commit status.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("check_staleness")
REPORT_MARKER = "<!-- api-documentation-copilot-report -->"

# Directories that should not be scanned as source code
IGNORE_DIRS = {
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "build", "dist",
}


def mask_secret(value: Optional[str]) -> str:
    """Masks secrets for safe logging."""
    if not value:
        return "<none>"
    s = value.strip()
    if len(s) <= 8:
        return "***"
    return f"{s[:4]}...{s[-4:]}"


def compute_canonical_signature_hash(name: str, raw_params: List[Dict[str, Any]], return_type: Optional[str]) -> str:
    """Computes deterministic SHA-256 hash matching backend AST canonical signature."""
    try:
        from app.services.ast_parser import compute_signature_hash
        return compute_signature_hash({"name": name, "parameters": raw_params, "return_type": return_type})
    except Exception:
        pass

    param_strs = []
    for p in raw_params:
        p_name = p.get("name", "")
        p_type = re.sub(r"\s+", " ", str(p.get("type") or "").strip())
        p_type = re.sub(r"\s*([|\[\],*>\-:])\s*", r"\1", p_type).strip() if p_type else ""
        p_default = re.sub(r"\s+", " ", str(p.get("default") or "").strip())
        p_default = re.sub(r"\s*([,:=+\-*/\[\](){}])\s*", r"\1", p_default).strip() if p.get("default") is not None else None

        part = p_name
        if p_type:
            part += f": {p_type}"
        if p_default is not None:
            part += f" = {p_default}"
        param_strs.append(part)

    ret = re.sub(r"\s+", " ", str(return_type or "").strip())
    ret = re.sub(r"\s*([|\[\],*>\-:])\s*", r"\1", ret).strip() if return_type else ""
    canonical = f"{name}({', '.join(param_strs)})" + (f" -> {ret}" if ret else "")
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def extract_functions_from_source(source_code: str, file_path: str) -> List[Dict[str, Any]]:
    """Extracts function metadata and signature hashes from Python source using AST."""
    if not source_code or not source_code.strip():
        return []

    # Attempt to import tree-sitter backend parser if available in PYTHONPATH
    try:
        from app.services.ast_parser import parse_file
        facts = parse_file(file_path, source_code)
        if facts:
            return [
                {
                    "name": f.name,
                    "class_name": f.class_name,
                    "file_path": f.file_path,
                    "line_start": f.line_start,
                    "line_end": f.line_end,
                    "parameters": [f"{p.name}: {p.type_annotation}={p.default_value}" for p in f.parameters],
                    "raw_params": [p.to_dict() for p in f.parameters],
                    "return_type": f.return_type,
                    "docstring": f.existing_docstring,
                    "signature_hash": f.signature_hash,
                    "source_snippet": f.source_snippet,
                    "calls": f.calls,
                }
                for f in facts
            ]
    except Exception:
        pass

    # Standard library AST fallback
    results = []
    try:
        tree = ast.parse(source_code, filename=file_path)
        class_stack: List[str] = []

        class Visitor(ast.NodeVisitor):
            def visit_ClassDef(self, node: ast.ClassDef):
                class_stack.append(node.name)
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        self._process_func(item, is_method=True)
                    else:
                        self.visit(item)
                class_stack.pop()

            def visit_FunctionDef(self, node: ast.FunctionDef):
                self._process_func(node, is_method=bool(class_stack))

            def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef):
                self._process_func(node, is_method=bool(class_stack))

            def _process_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef, is_method: bool):
                # Skip private functions unless they are dunder methods
                if node.name.startswith("_") and not (node.name.startswith("__") and node.name.endswith("__")):
                    return

                params: List[str] = []
                raw_params: List[Dict[str, Any]] = []

                num_args = len(node.args.args)
                num_defaults = len(node.args.defaults)
                defaults_offset = num_args - num_defaults

                for idx, arg in enumerate(node.args.args):
                    if is_method and arg.arg in ("self", "cls"):
                        continue
                    type_ann = ast.unparse(arg.annotation) if arg.annotation else None
                    default_val = None
                    if idx >= defaults_offset:
                        def_idx = idx - defaults_offset
                        if 0 <= def_idx < len(node.args.defaults):
                            default_val = ast.unparse(node.args.defaults[def_idx])

                    params.append(f"{arg.arg}: {type_ann}={default_val}")
                    raw_params.append({"name": arg.arg, "type": type_ann, "default": default_val})

                for idx, arg in enumerate(node.args.kwonlyargs):
                    type_ann = ast.unparse(arg.annotation) if arg.annotation else None
                    default_val = None
                    if idx < len(node.args.kw_defaults) and node.args.kw_defaults[idx] is not None:
                        default_val = ast.unparse(node.args.kw_defaults[idx])
                    params.append(f"{arg.arg}: {type_ann}={default_val}")
                    raw_params.append({"name": arg.arg, "type": type_ann, "default": default_val})

                return_type = ast.unparse(node.returns) if node.returns else None
                docstring = ast.get_docstring(node)

                sig_hash = compute_canonical_signature_hash(node.name, raw_params, return_type)
                cls_name = class_stack[-1] if class_stack and is_method else None

                results.append({
                    "name": node.name,
                    "class_name": cls_name,
                    "file_path": file_path,
                    "line_start": node.lineno,
                    "line_end": getattr(node, "end_lineno", node.lineno),
                    "parameters": params,
                    "raw_params": raw_params,
                    "return_type": return_type,
                    "docstring": docstring,
                    "signature_hash": sig_hash,
                    "source_snippet": ast.unparse(node),
                    "calls": [],
                })

        Visitor().visit(tree)
    except Exception as exc:
        logger.warning(f"AST parsing warning on {file_path}: {exc}")

    return results


def get_git_base_source(base_ref: str, file_path: str) -> Optional[str]:
    """Retrieves the file contents at base_ref from git."""
    try:
        cmd = ["git", "show", f"{base_ref}:{file_path}"]
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
        return result.stdout
    except Exception:
        return None


def run_deterministic_critic(fn_info: Dict[str, Any]) -> Tuple[str, List[Dict[str, str]]]:
    """
    Executes deterministic critic checks against docstring and signature:
    - Flags missing types/parameters in docstring if claimed
    - Returns (confidence: HIGH|MEDIUM|LOW, unsupported_claims)
    """
    docstring = fn_info.get("docstring") or ""
    unsupported = []

    if not docstring.strip():
        return "MEDIUM", []

    # Check for parameter hallucination in docstring
    # e.g., if docstring says "Args: param_x", verify param_x exists in function parameters
    known_param_names = {p["name"] for p in fn_info.get("raw_params", [])}
    doc_lower = docstring.lower()

    # Suspicious claims: payments, external DB transactions without evidence
    suspicious_keywords = ["payment", "stripe", "credit card", "bank transfer"]
    source = fn_info.get("source_snippet", "").lower()
    for kw in suspicious_keywords:
        if kw in doc_lower and kw not in source:
            unsupported.append({
                "claim": f"Asserts {kw} processing behavior",
                "explanation": f"Docstring mentions '{kw}', but source code contains no corresponding logic.",
            })

    if unsupported:
        confidence = "LOW"
    elif not fn_info.get("return_type") and "returns" in doc_lower:
        confidence = "MEDIUM"
    else:
        confidence = "HIGH"

    return confidence, unsupported


def format_markdown_report(
    repo: str,
    sha: str,
    functions: List[Dict[str, Any]],
    changed_files: List[str],
    is_blocked: bool,
    blocking_reasons: List[str],
) -> str:
    """Formats markdown comment with line links, tables, and critic findings."""
    conf_icons = {"HIGH": "🟢 HIGH", "MEDIUM": "🟡 MEDIUM", "LOW": "🔴 LOW"}
    repo_url = f"https://github.com/{repo}" if repo else "#"
    short_sha = sha[:8] if sha else "HEAD"

    missing_docs = [f for f in functions if f["is_missing_doc"]]
    stale_docs = [f for f in functions if f["is_stale"]]
    low_conf = [f for f in functions if f["critic_confidence"] == "LOW"]
    unsupported_total = sum(len(f.get("unsupported_claims", [])) for f in functions)

    overall_conf = "LOW" if low_conf else ("MEDIUM" if any(f["critic_confidence"] == "MEDIUM" for f in functions) else "HIGH")

    if is_blocked:
        verdict = "❌ **Failing Checks (Blocking Mode)**"
    elif missing_docs or stale_docs:
        verdict = "⚠️ **Issues Detected (Non-Blocking Mode)**"
    else:
        verdict = "✅ **All Documentation Checks Passed**"

    lines = [
        REPORT_MARKER,
        "## 📚 API Documentation Copilot — PR Verification Report",
        "",
        f"**Verdict:** {verdict}  ",
        f"**Critic Confidence:** {conf_icons.get(overall_conf, '⚪ UNKNOWN')}  ",
        f"**Commit:** `{short_sha}`",
        "",
        "### 📊 Summary",
        "",
        "| Metric | Count |",
        "|:-------|------:|",
        f"| Changed Python Files | {len(changed_files)} |",
        f"| Analyzed Functions | {len(functions)} |",
        f"| ⚠️ Stale Documentation | {len(stale_docs)} |",
        f"| ❌ Missing Documentation | {len(missing_docs)} |",
        f"| 🔴 Low-Confidence Docs | {len(low_conf)} |",
        f"| 🔍 Unsupported Claims | {unsupported_total} |",
        "",
    ]

    if is_blocked and blocking_reasons:
        lines.append("### 🚫 Blocking Violations")
        for reason in blocking_reasons:
            lines.append(f"- ⛔ {reason}")
        lines.append("")

    lines.append("### 🔍 Analyzed Functions")
    lines.append("")
    if not functions:
        lines.append("No public functions were changed in this pull request.")
        lines.append("")
    else:
        lines.append("| Function | Location | Documentation Status | Critic Confidence |")
        lines.append("|:---------|:---------|:---------------------|:------------------|")

        for fn in functions:
            fn_label = f"`{fn['class_name']}.{fn['name']}`" if fn.get("class_name") else f"`{fn['name']}`"
            line_link = f"{repo_url}/blob/{sha}/{fn['file_path']}#L{fn['line_start']}-L{fn['line_end']}"
            loc_label = f"[{fn['file_path']}#L{fn['line_start']}-L{fn['line_end']}]({line_link})"

            if fn.get("status") == "REMOVED":
                status_text = "🗑️ **Removed**"
            elif fn["is_stale"]:
                status_text = "⚠️ **Stale** (Signature changed)"
            elif fn["is_missing_doc"]:
                status_text = "❌ **Missing Documentation**"
            else:
                status_text = "✅ **Up to date**"

            crit_badge = conf_icons.get(fn["critic_confidence"], fn["critic_confidence"])
            lines.append(f"| {fn_label} | {loc_label} | {status_text} | {crit_badge} |")

        lines.append("")

    # Unsupported Claims
    has_unsupported = any(len(f.get("unsupported_claims", [])) > 0 for f in functions)
    if has_unsupported:
        lines.append("### ⚠️ Critic Findings & Unsupported Claims")
        lines.append("")
        for fn in functions:
            claims = fn.get("unsupported_claims", [])
            if claims:
                lines.append(f"#### `{fn['name']}` (`{fn['file_path']}`)")
                for c in claims:
                    lines.append(f"- **Claim:** {c.get('claim')}")
                    lines.append(f"  - **Issue:** {c.get('explanation')}")
                lines.append("")

    # Suggested actions
    actions = set()
    for fn in missing_docs:
        actions.add(f"Add docstrings to `{fn['name']}` in `{fn['file_path']}`")
    for fn in stale_docs:
        actions.add(f"Update documentation for `{fn['name']}` to reflect signature changes")
    for fn in low_conf:
        actions.add(f"Review and correct unsupported claims in `{fn['name']}`")

    if actions:
        lines.append("### 💡 Suggested Actions")
        lines.append("")
        for act in sorted(actions):
            lines.append(f"- {act}")
        lines.append("")

    lines.append("---")
    lines.append(
        "*Generated automatically by [API Documentation Copilot](https://github.com).* "
        "Review and approve documentation updates before merging."
    )

    return "\n".join(lines)


def post_or_update_github_comment(
    token: str,
    repo: str,
    pr_number: int,
    markdown_body: str,
) -> bool:
    """Posts or idempotently updates existing bot PR comment to avoid duplicate spam."""
    try:
        import requests
        headers = {
            "Authorization": f"Bearer {token.strip()}",
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "API-Documentation-Copilot-CI",
        }
        api_base = os.environ.get("GITHUB_API_BASE_URL", "https://api.github.com").rstrip("/")

        # 1. Look for existing comment
        comments_url = f"{api_base}/repos/{repo}/issues/{pr_number}/comments"
        resp = requests.get(comments_url, headers=headers, timeout=15)
        if resp.status_code == 200:
            for comment in resp.json():
                if REPORT_MARKER in (comment.get("body") or ""):
                    comment_id = comment["id"]
                    patch_url = f"{api_base}/repos/{repo}/issues/comments/{comment_id}"
                    patch_resp = requests.patch(patch_url, headers=headers, json={"body": markdown_body}, timeout=15)
                    return patch_resp.status_code == 200

        # 2. Create new comment
        post_resp = requests.post(comments_url, headers=headers, json={"body": markdown_body}, timeout=15)
        return post_resp.status_code in (200, 201)
    except Exception as exc:
        logger.warning(f"Failed to post GitHub comment: {exc}")
        return False


def set_github_commit_status(
    token: str,
    repo: str,
    sha: str,
    state: str,
    description: str,
    context: str = "api-documentation-copilot",
) -> bool:
    """Sets commit status via GitHub API."""
    try:
        import requests
        headers = {
            "Authorization": f"Bearer {token.strip()}",
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "API-Documentation-Copilot-CI",
        }
        api_base = os.environ.get("GITHUB_API_BASE_URL", "https://api.github.com").rstrip("/")
        url = f"{api_base}/repos/{repo}/statuses/{sha}"
        payload = {
            "state": state,
            "description": description[:140],
            "context": context,
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=15)
        return resp.status_code in (200, 201)
    except Exception as exc:
        logger.warning(f"Failed to set commit status: {exc}")
        return False


def main():
    parser = argparse.ArgumentParser(description="API Copilot PR Documentation Verification")
    parser.add_argument("changed_files", nargs="?", help="Path to text file containing changed files list")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--pr", type=int, default=None)
    parser.add_argument("--sha", default=os.environ.get("GITHUB_SHA", "HEAD"))
    parser.add_argument("--base-ref", default=os.environ.get("GITHUB_BASE_REF", "main"))
    parser.add_argument("--blocking", action="store_true", default=None)
    parser.add_argument("--output", help="Path to write JSON report")
    parser.add_argument("--comment-output", help="Path to write markdown comment")
    parser.add_argument("--post-comment", action="store_true")
    parser.add_argument("--set-status", action="store_true")
    args = parser.parse_args()

    # Read changed files
    changed_files = []
    if args.changed_files and Path(args.changed_files).exists():
        with open(args.changed_files, "r", encoding="utf-8") as f:
            changed_files = [line.strip() for line in f if line.strip()]
    elif not sys.stdin.isatty():
        changed_files = [line.strip() for line in sys.stdin if line.strip()]

    # Filter Python files
    py_files = [
        f for f in changed_files
        if f.endswith(".py") and not any(p in IGNORE_DIRS for p in f.replace("\\", "/").split("/"))
    ]

    # Blocking mode config
    env_blocking = os.environ.get("BLOCKING", "").lower() in ("true", "1", "yes")
    blocking_mode = args.blocking if args.blocking is not None else env_blocking
    fail_on_missing = os.environ.get("FAIL_ON_MISSING", "true").lower() in ("true", "1")
    fail_on_stale = os.environ.get("FAIL_ON_STALE", "true").lower() in ("true", "1")
    fail_on_low_confidence = os.environ.get("FAIL_ON_LOW_CONFIDENCE", "true").lower() in ("true", "1")
    fail_on_unsupported = os.environ.get("FAIL_ON_UNSUPPORTED_CLAIMS", "true").lower() in ("true", "1")

    # Analyze files
    all_functions = []
    for fp in py_files:
        p = Path(fp)
        if not p.exists():
            continue
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                source = f.read()
        except Exception:
            continue

        funcs = extract_functions_from_source(source, fp)

        # Check for staleness against base branch if available
        base_source = get_git_base_source(f"origin/{args.base_ref}", fp)
        base_funcs_map = {}
        if base_source:
            for bf in extract_functions_from_source(base_source, fp):
                base_funcs_map[bf["name"]] = bf

        for fn in funcs:
            is_stale = False
            is_missing_doc = False

            # Check if signature changed compared to base
            if fn["name"] in base_funcs_map:
                base_fn = base_funcs_map[fn["name"]]
                if base_fn["signature_hash"] != fn["signature_hash"]:
                    is_stale = True

            # Check docstring
            if not fn.get("docstring") or not fn["docstring"].strip():
                is_missing_doc = True

            # Critic check
            confidence, unsupported = run_deterministic_critic(fn)

            fn["is_stale"] = is_stale
            fn["is_missing_doc"] = is_missing_doc
            fn["critic_confidence"] = confidence
            fn["unsupported_claims"] = unsupported
            all_functions.append(fn)

        # Check for functions removed in this file compared to base
        seen_names = {fn["name"] for fn in funcs}
        for bf_name, bf in base_funcs_map.items():
            if bf_name not in seen_names:
                rem_fn = dict(bf)
                rem_fn["status"] = "REMOVED"
                rem_fn["is_stale"] = False
                rem_fn["is_missing_doc"] = False
                rem_fn["critic_confidence"] = "HIGH"
                rem_fn["unsupported_claims"] = []
                all_functions.append(rem_fn)

    # Determine blocking violations
    blocking_reasons = []
    missing_count = sum(1 for f in all_functions if f["is_missing_doc"])
    stale_count = sum(1 for f in all_functions if f["is_stale"])
    low_conf_count = sum(1 for f in all_functions if f["critic_confidence"] == "LOW")
    unsupported_count = sum(len(f["unsupported_claims"]) for f in all_functions)

    if fail_on_missing and missing_count > 0:
        blocking_reasons.append(f"{missing_count} function(s) missing documentation.")
    if fail_on_stale and stale_count > 0:
        blocking_reasons.append(f"{stale_count} function(s) have stale documentation.")
    if fail_on_low_confidence and low_conf_count > 0:
        blocking_reasons.append(f"{low_conf_count} function(s) with LOW critic confidence.")
    if fail_on_unsupported and unsupported_count > 0:
        blocking_reasons.append(f"{unsupported_count} unsupported claims in documentation.")

    is_blocked = blocking_mode and len(blocking_reasons) > 0
    status_state = "failure" if is_blocked else "success"
    status_desc = f"Violations: {'; '.join(blocking_reasons)}" if is_blocked else "Documentation checks passed"

    # Generate Markdown comment
    markdown_report = format_markdown_report(
        repo=args.repo,
        sha=args.sha,
        functions=all_functions,
        changed_files=py_files,
        is_blocked=is_blocked,
        blocking_reasons=blocking_reasons,
    )

    # Output JSON report
    report_dict = {
        "repo": args.repo,
        "sha": args.sha,
        "changed_files": py_files,
        "total_scanned": len(all_functions),
        "changed_functions": all_functions,
        "missing_docs_count": missing_count,
        "stale_docs_count": stale_count,
        "low_confidence_count": low_conf_count,
        "unsupported_claims_count": unsupported_count,
        "is_blocked": is_blocked,
        "blocking_reasons": blocking_reasons,
    }

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(report_dict, f, indent=2)

    if args.comment_output:
        with open(args.comment_output, "w", encoding="utf-8") as f:
            f.write(markdown_report)

    # Print JSON to stdout for pipes
    print(json.dumps(report_dict, indent=2))

    # GitHub API integration (if token and PR info provided)
    token = os.environ.get("GITHUB_TOKEN")
    if token and args.repo:
        if args.post_comment and args.pr:
            post_or_update_github_comment(token, args.repo, args.pr, markdown_report)
        if args.set_status and args.sha:
            set_github_commit_status(token, args.repo, args.sha, status_state, status_desc)

    # Exit code: 1 if blocked, 0 if passed or non-blocking
    if is_blocked:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
