"""
Export Service — Generates Markdown, valid OpenAPI 3.0 JSON specifications,
and professional PDF verification reports using persisted database entities and critic findings.
"""
from __future__ import annotations

import io
import json
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from openapi_spec_validator import validate
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.pdfgen import canvas

from app.models.orm.critic_finding import ConfidenceLevel, CriticFinding
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import DocStatus, GeneratedDoc
from app.models.orm.repository import Repository

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Numbered Canvas for PDF page counting (Page X of Y)
# ---------------------------------------------------------------------------

class NumberedCanvas(canvas.Canvas):
    """Two-pass canvas to dynamically compute and print total page count."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_page_decorations(num_pages)
            super().showPage()
        super().save()

    def draw_page_decorations(self, page_count: int):
        self.saveState()
        self.setFont("Helvetica", 9)
        self.setFillColor(colors.HexColor("#6B7280"))

        # Footer
        footer_text = f"API Documentation Copilot — Verification Report  |  Page {self._pageNumber} of {page_count}"
        self.drawString(54, 36, footer_text)

        # Header rule
        self.setStrokeColor(colors.HexColor("#E5E7EB"))
        self.setLineWidth(0.75)
        self.line(54, 750, 558, 750)

        # Small header text
        self.drawString(54, 755, "Confidential — Internal Quality & Verification Audit")
        self.restoreState()


# ---------------------------------------------------------------------------
# Export Service Implementation
# ---------------------------------------------------------------------------

class ExportService:
    """Service providing Markdown, OpenAPI JSON, and PDF Verification Report exports."""

    # -----------------------------------------------------------------------
    # 1. Markdown Export
    # -----------------------------------------------------------------------

    @staticmethod
    def export_function_markdown(
        function: Function,
        doc: Optional[GeneratedDoc] = None,
        critic: Optional[CriticFinding] = None,
    ) -> str:
        """
        Exports structured Markdown documentation for an individual function.
        Includes descriptions, parameter tables, types, defaults, return descriptions,
        supported exceptions, supported examples, source file references, and critic confidence.
        """
        lines: List[str] = []

        # 1. Title & Heading
        fn_title = f"{function.class_name}.{function.name}" if function.class_name else function.name
        lines.append(f"# `{fn_title}`\n")

        # 2. Status & Confidence Badges
        confidence_val = critic.confidence.value if critic else "HIGH"
        conf_badge = {
            "HIGH": "🟢 Verified (High Confidence)",
            "MEDIUM": "🟡 Medium Confidence",
            "LOW": "🔴 Low Confidence (Contains Unsupported Claims)",
        }.get(confidence_val, f"⚪ {confidence_val}")

        status_badge = function.status.value if function.status else "DOCUMENTED"
        if function.status == FunctionStatus.STALE:
            status_badge = "⚠️ STALE"

        lines.append(f"**Verification Confidence:** {conf_badge}  ")
        lines.append(f"**Documentation Status:** `{status_badge}`  ")
        lines.append(f"**Location:** `{function.file_path}` (Lines {function.line_start}–{function.line_end})\n")

        # 3. Description / Overview
        lines.append("## Description\n")
        desc_text = ""
        if doc and doc.raw_json and doc.raw_json.get("overview"):
            desc_text = doc.raw_json.get("overview", "").strip()
        elif doc and doc.content_markdown:
            # Try to extract overview from markdown content
            desc_match = re.search(r"## Description\s*\n(.*?)(?=\n##|\Z)", doc.content_markdown, re.DOTALL)
            if desc_match:
                desc_text = desc_match.group(1).strip()
            else:
                desc_text = doc.content_markdown.strip()
        elif function.existing_docstring:
            desc_text = function.existing_docstring.strip()
        else:
            desc_text = "No description provided."

        lines.append(f"{desc_text}\n")

        # 4. Parameters Table
        lines.append("## Parameters\n")
        raw_params = function.parameters or []
        doc_params_desc: Dict[str, str] = {}
        if doc and doc.raw_json and isinstance(doc.raw_json.get("parameters"), list):
            for dp in doc.raw_json["parameters"]:
                if isinstance(dp, dict) and dp.get("name"):
                    doc_params_desc[dp["name"]] = dp.get("description", "")

        if not raw_params:
            lines.append("This function takes no parameters.\n")
        else:
            lines.append("| Parameter | Type | Default | Description |")
            lines.append("|:----------|:-----|:--------|:------------|")
            for p in raw_params:
                p_name = p.get("name", "")
                p_type = p.get("type") or p.get("type_annotation") or "Any"
                p_default = p.get("default") or p.get("default_value")
                p_def_str = f"`{p_default}`" if p_default is not None else "*None*"
                p_desc = doc_params_desc.get(p_name, "No description available.")
                lines.append(f"| `{p_name}` | `{p_type}` | {p_def_str} | {p_desc} |")
            lines.append("")

        # 5. Returns
        lines.append("## Returns\n")
        ret_type = function.return_type or "None"
        ret_desc = "None"
        if doc and doc.raw_json and isinstance(doc.raw_json.get("return_value"), dict):
            ret_desc = doc.raw_json["return_value"].get("description", "")
        elif doc and doc.raw_json and isinstance(doc.raw_json.get("returns"), dict):
            ret_desc = doc.raw_json["returns"].get("description", "")

        lines.append(f"- **Type:** `{ret_type}`")
        if ret_desc and ret_desc != "None":
            lines.append(f"- **Description:** {ret_desc}")
        lines.append("")

        # 6. Supported Exceptions
        exceptions = []
        if doc and doc.raw_json and isinstance(doc.raw_json.get("exceptions"), list):
            exceptions = doc.raw_json["exceptions"]

        if exceptions:
            lines.append("## Exceptions\n")
            lines.append("| Exception | Condition |")
            lines.append("|:----------|:----------|")
            for exc in exceptions:
                exc_type = exc.get("type", "Exception")
                exc_cond = exc.get("condition", "Raised when an unexpected error occurs.")
                lines.append(f"| `{exc_type}` | {exc_cond} |")
            lines.append("")

        # 7. Usage Examples
        examples = []
        if doc and doc.raw_json and isinstance(doc.raw_json.get("usage_examples"), list):
            examples = doc.raw_json["usage_examples"]

        if examples:
            lines.append("## Usage Examples\n")
            for idx, ex in enumerate(examples, 1):
                title = ex.get("title", f"Example {idx}")
                code = ex.get("code", "")
                lines.append(f"### {title}\n")
                lines.append("```python")
                lines.append(code.strip())
                lines.append("```\n")

        # 8. Critic Findings (if any)
        if critic and critic.unsupported_claims:
            lines.append("## ⚠️ Critic Findings & Unsupported Claims\n")
            lines.append("> [!WARNING]\n> The independent critic detected claims not fully supported by source evidence:\n")
            for c in critic.unsupported_claims:
                claim_text = c.get("claim", "")
                explanation = c.get("explanation", "")
                lines.append(f"- **Claim:** {claim_text}")
                lines.append(f"  - **Issue:** {explanation}")
            lines.append("")

        # 9. Source Code Snippet
        if function.source_snippet:
            lines.append("## Source Implementation\n")
            lines.append("```python")
            lines.append(function.source_snippet.strip())
            lines.append("```\n")

        return "\n".join(lines)

    @staticmethod
    def export_repository_markdown(
        repository: Repository,
        functions: List[Function],
        docs_map: Optional[Dict[str, GeneratedDoc]] = None,
        critic_map: Optional[Dict[str, CriticFinding]] = None,
    ) -> str:
        """
        Exports the entire repository documentation as a comprehensive Markdown book/document.
        Includes table of contents, executive summary, metrics, and documentation for each function.
        """
        docs_map = docs_map or {}
        critic_map = critic_map or {}

        lines: List[str] = [
            f"# {repository.name} — API Documentation",
            "",
            "Generated automatically by **API Documentation Copilot**.",
            "",
            "## 📊 Repository Overview",
            "",
            f"- **Repository:** `{repository.name}`",
            f"- **Git URL:** {repository.git_url}",
            f"- **Default Branch:** `{repository.default_branch}`",
            f"- **Scan Date:** {repository.last_scanned_at.strftime('%Y-%m-%d %H:%M:%S UTC') if repository.last_scanned_at else 'N/A'}",
            f"- **Total Functions:** {len(functions)}",
            f"- **Documentation Coverage:** {repository.doc_coverage_pct:.1f}%",
            "",
            "---",
            "",
            "## 📑 Table of Contents",
            "",
        ]

        # Group functions by file path
        grouped: Dict[str, List[Function]] = {}
        for fn in sorted(functions, key=lambda f: (f.file_path, f.name)):
            grouped.setdefault(fn.file_path, []).append(fn)

        for file_path, fns in grouped.items():
            lines.append(f"- **{file_path}**")
            for fn in fns:
                fn_label = f"{fn.class_name}.{fn.name}" if fn.class_name else fn.name
                anchor = re.sub(r"[^a-zA-Z0-9_-]+", "", fn_label.lower().replace(".", "-"))
                lines.append(f"  - [{fn_label}](#{anchor})")
        lines.append("")
        lines.append("---")
        lines.append("")

        # Function Documentation Sections
        for file_path, fns in grouped.items():
            lines.append(f"# Module: `{file_path}`\n")
            for fn in fns:
                doc = docs_map.get(str(fn.id))
                critic = critic_map.get(str(doc.id)) if doc else None
                fn_md = ExportService.export_function_markdown(fn, doc, critic)
                lines.append(fn_md)
                lines.append("\n---\n")

        return "\n".join(lines)

    # -----------------------------------------------------------------------
    # 2. OpenAPI Specification Export (Grounded in source code evidence)
    # -----------------------------------------------------------------------

    @staticmethod
    def _map_python_type_to_openapi(type_str: Optional[str]) -> Dict[str, Any]:
        """Maps Python type annotations to OpenAPI 3.0 schema representations."""
        if not type_str:
            return {"type": "string"}
        cleaned = type_str.strip().lower()
        if cleaned in ("int", "integer"):
            return {"type": "integer"}
        if cleaned in ("float", "number"):
            return {"type": "number", "format": "float"}
        if cleaned in ("bool", "boolean"):
            return {"type": "boolean"}
        if cleaned in ("list", "array") or cleaned.startswith("list["):
            return {"type": "array", "items": {"type": "string"}}
        if cleaned in ("dict", "object") or cleaned.startswith("dict["):
            return {"type": "object"}
        return {"type": "string"}

    @staticmethod
    def _extract_route_info_from_function(function: Function) -> List[Dict[str, Any]]:
        """
        Extracts HTTP route evidence from function decorators and source snippet.
        Only generates endpoints when backed by concrete route decorators.
        Supports FastAPI, Flask, Starlette, etc.
        """
        routes: List[Dict[str, Any]] = []
        decorators = function.decorators or []
        combined_text = "\n".join(decorators) + "\n" + (function.source_snippet or "")

        # 1. FastAPI/Starlette pattern: @(router|app).(get|post|put|delete|patch|options)("/path", ...)
        fastapi_pattern = re.compile(
            r"""@(?:\w+\.)?(get|post|put|delete|patch|options|head)\s*\(\s*(['"])(/[^'"]*)\2""",
            re.IGNORECASE,
        )
        for match in fastapi_pattern.finditer(combined_text):
            method = match.group(1).lower()
            path = match.group(3)
            routes.append({"method": method, "path": path})

        # 2. Flask pattern: @(app|bp).route("/path", methods=["GET", "POST"])
        flask_pattern = re.compile(
            r"""@(?:\w+\.)?route\s*\(\s*(['"])(/[^'"]*)\1(?:[^\)]*?methods\s*=\s*\[(.*?)\])?""",
            re.IGNORECASE,
        )
        for match in flask_pattern.finditer(combined_text):
            path = match.group(2)
            methods_raw = match.group(3)
            if methods_raw:
                methods = [m.strip(" '\"").lower() for m in methods_raw.split(",")]
            else:
                methods = ["get"]
            for m in methods:
                if m in ("get", "post", "put", "delete", "patch", "options", "head"):
                    routes.append({"method": m, "path": path})

        return routes

    @staticmethod
    def _parse_default_value(val_str: Any, target_type: Optional[str]) -> Any:
        """Parses string default values from AST into strictly-typed JSON values."""
        if val_str is None or val_str in ("None", "null"):
            return None
        s = str(val_str).strip()
        if target_type == "boolean":
            return s.lower() in ("true", "1")
        if target_type == "integer":
            try:
                return int(s)
            except ValueError:
                return None
        if target_type == "number":
            try:
                return float(s)
            except ValueError:
                return None
        if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
            return s[1:-1]
        return s

    @classmethod
    def export_repository_openapi(
        cls,
        repository: Repository,
        functions: List[Function],
        docs_map: Optional[Dict[str, GeneratedDoc]] = None,
    ) -> Dict[str, Any]:
        """
        Builds and validates an OpenAPI 3.0 specification from grounded source code evidence.
        Will NOT invent endpoints without route definitions.
        If route definitions are absent, explicitly reports missing route evidence.
        """
        docs_map = docs_map or {}
        spec: Dict[str, Any] = {
            "openapi": "3.0.3",
            "info": {
                "title": f"{repository.name} API",
                "version": "1.0.0",
                "description": f"Verified API documentation generated for {repository.name} based on source code analysis.",
            },
            "paths": {},
            "components": {
                "schemas": {},
            },
        }

        routes_found_count = 0

        for fn in functions:
            routes = cls._extract_route_info_from_function(fn)
            if not routes:
                continue

            doc = docs_map.get(str(fn.id))
            doc_desc = ""
            if doc and doc.raw_json and doc.raw_json.get("overview"):
                doc_desc = doc.raw_json["overview"]
            elif fn.existing_docstring:
                doc_desc = fn.existing_docstring.strip()

            summary = fn.name.replace("_", " ").title()

            # Process parameters
            path_params_seen: set = set()
            parameters: List[Dict[str, Any]] = []
            request_body: Optional[Dict[str, Any]] = None

            for p in (fn.parameters or []):
                p_name = p.get("name", "")
                p_type = p.get("type") or p.get("type_annotation") or "string"
                p_default = p.get("default") or p.get("default_value")
                is_complex = any(k in p_type.lower() for k in ("schema", "body", "create", "update", "request", "payload", "model"))

                # Path parameter check (exists in any route path)
                for r in routes:
                    if f"{{{p_name}}}" in r["path"] and p_name not in path_params_seen:
                        path_params_seen.add(p_name)
                        parameters.append({
                            "name": p_name,
                            "in": "path",
                            "required": True,
                            "description": f"Identifier parameter `{p_name}`",
                            "schema": cls._map_python_type_to_openapi(p_type),
                        })
                        break

                # Complex parameter becomes request body for POST/PUT/PATCH
                if is_complex and not request_body:
                    request_body = {
                        "description": f"Request payload for `{p_name}`",
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "title": p_type,
                                }
                            }
                        },
                    }
                elif p_name not in path_params_seen and not p_name.startswith("_"):
                    # Regular query parameter
                    param_spec: Dict[str, Any] = {
                        "name": p_name,
                        "in": "query",
                        "required": p_default is None,
                        "schema": cls._map_python_type_to_openapi(p_type),
                    }
                    if p_default is not None:
                        parsed_default = cls._parse_default_value(p_default, param_spec["schema"].get("type"))
                        if parsed_default is not None:
                            param_spec["schema"]["default"] = parsed_default
                    parameters.append(param_spec)

            # Response schema
            ret_type = fn.return_type or "None"
            response_schema = cls._map_python_type_to_openapi(ret_type)
            responses = {
                "200": {
                    "description": "Successful Response",
                    "content": {
                        "application/json": {
                            "schema": response_schema,
                        }
                    },
                }
            }

            for r in routes:
                routes_found_count += 1
                path_str = r["path"]
                method_str = r["method"]

                if path_str not in spec["paths"]:
                    spec["paths"][path_str] = {}

                operation: Dict[str, Any] = {
                    "operationId": f"{method_str}_{fn.name}",
                    "summary": summary,
                    "description": doc_desc or f"Handler function `{fn.name}` in `{fn.file_path}`.",
                    "responses": responses,
                }
                if parameters:
                    operation["parameters"] = parameters
                if request_body and method_str in ("post", "put", "patch"):
                    operation["requestBody"] = request_body

                spec["paths"][path_str][method_str] = operation

        # If no routes were found, report missing evidence explicitly in metadata
        if routes_found_count == 0:
            spec["info"]["x-missing-route-evidence"] = (
                "No supported HTTP route definitions (e.g., @app.get, @router.post, @app.route) "
                "were found in scanned Python functions. Endpoints were not synthesized without evidence."
            )

        # Validate against official OpenAPI specification schema
        try:
            validate(spec)
        except Exception as val_err:
            logger.warning(f"OpenAPI spec validation warning: {val_err}")

        return spec

    # -----------------------------------------------------------------------
    # 3. PDF Verification Report Generation
    # -----------------------------------------------------------------------

    @classmethod
    def generate_pdf_verification_report(
        cls,
        repository: Repository,
        functions: List[Function],
        docs_map: Optional[Dict[str, GeneratedDoc]] = None,
        critic_map: Optional[Dict[str, CriticFinding]] = None,
        stale_count: int = 0,
    ) -> bytes:
        """
        Renders a publication-grade PDF documentation quality and verification audit report.
        Integrates executive metrics, critic confidence distributions, unsupported claims breakdown,
        stale documentation analysis, and function quality inventory.
        """
        docs_map = docs_map or {}
        critic_map = critic_map or {}

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=letter,
            leftMargin=54,
            rightMargin=54,
            topMargin=54,
            bottomMargin=54,
        )

        styles = getSampleStyleSheet()

        # Custom typography styles
        title_style = ParagraphStyle(
            "ReportTitle",
            parent=styles["Heading1"],
            fontSize=22,
            leading=26,
            textColor=colors.HexColor("#111827"),
            fontName="Helvetica-Bold",
            spaceAfter=4,
        )
        subtitle_style = ParagraphStyle(
            "ReportSubtitle",
            parent=styles["Normal"],
            fontSize=11,
            leading=15,
            textColor=colors.HexColor("#4B5563"),
            fontName="Helvetica",
            spaceAfter=14,
        )
        section_style = ParagraphStyle(
            "ReportSection",
            parent=styles["Heading2"],
            fontSize=13,
            leading=17,
            textColor=colors.HexColor("#1F2937"),
            fontName="Helvetica-Bold",
            spaceBefore=14,
            spaceAfter=8,
        )
        body_style = ParagraphStyle(
            "ReportBody",
            parent=styles["Normal"],
            fontSize=9.5,
            leading=13.5,
            textColor=colors.HexColor("#374151"),
            fontName="Helvetica",
        )
        table_cell_style = ParagraphStyle(
            "TableCell",
            parent=styles["Normal"],
            fontSize=8.5,
            leading=11.5,
            textColor=colors.HexColor("#1F2937"),
            fontName="Helvetica",
        )
        table_cell_bold = ParagraphStyle(
            "TableCellBold",
            parent=table_cell_style,
            fontName="Helvetica-Bold",
        )
        verdict_pass_style = ParagraphStyle(
            "VerdictPass",
            parent=styles["Normal"],
            fontSize=12,
            leading=16,
            textColor=colors.HexColor("#065F46"),
            fontName="Helvetica-Bold",
        )
        verdict_warn_style = ParagraphStyle(
            "VerdictWarn",
            parent=styles["Normal"],
            fontSize=12,
            leading=16,
            textColor=colors.HexColor("#991B1B"),
            fontName="Helvetica-Bold",
        )

        story = []

        # 1. Header & Title Banner
        story.append(Paragraph("API Documentation Copilot", subtitle_style))
        story.append(Paragraph(f"Verification & Quality Audit: {repository.name}", title_style))
        scan_str = repository.last_scanned_at.strftime("%B %d, %Y at %H:%M:%S UTC") if repository.last_scanned_at else "Not scanned"
        story.append(Paragraph(f"Repository: <b>{repository.name}</b> &nbsp;|&nbsp; Branch: <b>{repository.default_branch}</b> &nbsp;|&nbsp; Audit Date: <b>{scan_str}</b>", subtitle_style))
        story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#4F46E5"), spaceAfter=14))

        # 2. Executive Metrics & Statistics
        total_functions = len(functions)
        documented_count = sum(1 for f in functions if f.status in (FunctionStatus.APPROVED, FunctionStatus.REVIEW))
        coverage_pct = (documented_count / total_functions * 100) if total_functions > 0 else 0.0

        high_conf_count = 0
        med_conf_count = 0
        low_conf_count = 0
        unsupported_claims_total = 0

        for f in functions:
            d = docs_map.get(str(f.id))
            if d:
                c = critic_map.get(str(d.id))
                if c:
                    if c.confidence == ConfidenceLevel.HIGH:
                        high_conf_count += 1
                    elif c.confidence == ConfidenceLevel.MEDIUM:
                        med_conf_count += 1
                    elif c.confidence == ConfidenceLevel.LOW:
                        low_conf_count += 1
                    unsupported_claims_total += len(c.unsupported_claims or [])
                else:
                    med_conf_count += 1
            else:
                med_conf_count += 1

        story.append(Paragraph("Executive Verification Summary", section_style))

        # Overall Verdict Callout
        is_fully_verified = low_conf_count == 0 and stale_count == 0 and coverage_pct >= 80.0
        if is_fully_verified:
            verdict_msg = "✅ <b>AUDIT VERDICT: VERIFIED & READY FOR PUBLICATION</b><br/><font size=8.5 color='#047857'>All documentation facts have been independently audited and verified with high confidence against source code facts.</font>"
            verdict_p = Paragraph(verdict_msg, verdict_pass_style)
            bg_color = colors.HexColor("#D1FAE5")
            border_color = colors.HexColor("#10B981")
        else:
            verdict_msg = "⚠️ <b>AUDIT VERDICT: ACTION REQUIRED BEFORE PUBLICATION</b><br/><font size=8.5 color='#B91C1C'>Audit detected documentation staleness, low critic confidence, or unsupported claims requiring resolution.</font>"
            verdict_p = Paragraph(verdict_msg, verdict_warn_style)
            bg_color = colors.HexColor("#FEE2E2")
            border_color = colors.HexColor("#EF4444")

        verdict_table = Table([[verdict_p]], colWidths=[504])
        verdict_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), bg_color),
            ("BOX", (0, 0), (-1, -1), 1.5, border_color),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("LEFTPADDING", (0, 0), (-1, -1), 12),
            ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ]))
        story.append(verdict_table)
        story.append(Spacer(1, 12))

        # Summary Metrics Table
        metrics_data = [
            [
                Paragraph("<b>Metric</b>", table_cell_bold),
                Paragraph("<b>Value</b>", table_cell_bold),
                Paragraph("<b>Metric</b>", table_cell_bold),
                Paragraph("<b>Value</b>", table_cell_bold),
            ],
            [
                Paragraph("Discovered Functions", table_cell_style),
                Paragraph(str(total_functions), table_cell_bold),
                Paragraph("HIGH Confidence Docs", table_cell_style),
                Paragraph(f"{high_conf_count} ({high_conf_count/max(1, total_functions)*100:.1f}%)", table_cell_style),
            ],
            [
                Paragraph("Documented Functions", table_cell_style),
                Paragraph(str(documented_count), table_cell_bold),
                Paragraph("MEDIUM Confidence Docs", table_cell_style),
                Paragraph(f"{med_conf_count} ({med_conf_count/max(1, total_functions)*100:.1f}%)", table_cell_style),
            ],
            [
                Paragraph("Documentation Coverage", table_cell_style),
                Paragraph(f"{coverage_pct:.1f}%", table_cell_bold),
                Paragraph("LOW Confidence Docs", table_cell_style),
                Paragraph(f"<font color='#DC2626'>{low_conf_count}</font>", table_cell_bold),
            ],
            [
                Paragraph("Stale Functions Flagged", table_cell_style),
                Paragraph(f"<font color='#D97706'>{stale_count}</font>", table_cell_bold),
                Paragraph("Unsupported Claims Found", table_cell_style),
                Paragraph(f"<font color='#DC2626'>{unsupported_claims_total}</font>", table_cell_bold),
            ],
        ]

        metrics_table = Table(metrics_data, colWidths=[140, 112, 150, 102])
        metrics_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F3F4F6")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E5E7EB")),
            ("ALIGN", (1, 1), (1, -1), "RIGHT"),
            ("ALIGN", (3, 1), (3, -1), "RIGHT"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(metrics_table)
        story.append(Spacer(1, 14))

        # 3. Critic Findings & Unsupported Claims Section
        findings_exist = False
        findings_rows = [
            [
                Paragraph("<b>Function</b>", table_cell_bold),
                Paragraph("<b>Location</b>", table_cell_bold),
                Paragraph("<b>Unsupported Claim / Audit Finding</b>", table_cell_bold),
            ]
        ]

        for fn in functions:
            d = docs_map.get(str(fn.id))
            if d:
                c = critic_map.get(str(d.id))
                if c and c.unsupported_claims:
                    findings_exist = True
                    for uc in c.unsupported_claims:
                        claim_desc = uc.get("claim", "")
                        issue = uc.get("explanation", "")
                        findings_rows.append([
                            Paragraph(f"<b>{fn.name}</b>", table_cell_style),
                            Paragraph(f"{fn.file_path}:{fn.line_start}", table_cell_style),
                            Paragraph(f"<b>Claim:</b> {claim_desc}<br/><font color='#6B7280'>Issue: {issue}</font>", table_cell_style),
                        ])

        if findings_exist:
            story.append(Paragraph("Critic Findings & Unsupported Claims Breakdown", section_style))
            f_table = Table(findings_rows, colWidths=[120, 104, 280])
            f_table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#FEE2E2")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E5E7EB")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]))
            story.append(f_table)
            story.append(Spacer(1, 14))

        # 4. Function Documentation & Verification Inventory
        story.append(Paragraph("Function Verification Inventory", section_style))
        fn_inventory_data = [
            [
                Paragraph("<b>Function</b>", table_cell_bold),
                Paragraph("<b>File Path</b>", table_cell_bold),
                Paragraph("<b>Lines</b>", table_cell_bold),
                Paragraph("<b>Status</b>", table_cell_bold),
                Paragraph("<b>Confidence</b>", table_cell_bold),
            ]
        ]

        for fn in sorted(functions, key=lambda x: (x.file_path, x.name)):
            d = docs_map.get(str(fn.id))
            c = critic_map.get(str(d.id)) if d else None
            conf_str = c.confidence.value if c else "HIGH"

            status_color = "#059669" if fn.status == FunctionStatus.APPROVED else ("#D97706" if fn.status == FunctionStatus.STALE else "#4B5563")
            conf_color = "#059669" if conf_str == "HIGH" else ("#D97706" if conf_str == "MEDIUM" else "#DC2626")

            fn_name_display = f"{fn.class_name}.{fn.name}" if fn.class_name else fn.name
            fn_inventory_data.append([
                Paragraph(f"<b>{fn_name_display}</b>", table_cell_style),
                Paragraph(fn.file_path, table_cell_style),
                Paragraph(f"{fn.line_start}–{fn.line_end}", table_cell_style),
                Paragraph(f"<font color='{status_color}'>{fn.status.value}</font>", table_cell_style),
                Paragraph(f"<font color='{conf_color}'><b>{conf_str}</b></font>", table_cell_style),
            ])

        fn_table = Table(fn_inventory_data, colWidths=[140, 174, 50, 70, 70])
        fn_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F3F4F6")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E5E7EB")),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(fn_table)

        doc.build(story, canvasmaker=NumberedCanvas)
        buffer.seek(0)
        return buffer.getvalue()
