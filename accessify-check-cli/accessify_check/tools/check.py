"""MCP tool wrappers for PDF accessibility checking."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from accessify_core import (
    check_document,
    check_page_content,
    check_forms,
    check_alternate_text,
    check_tables,
    check_lists,
    check_headings,
    check_reading_order,
    check_link_urls,
    run_all_checks,
)


def _format_results(results: dict[str, Any]) -> str:
    """Format check results as readable text."""
    lines = []
    if "results" in results:
        for rule, status in results["results"].items():
            lines.append(f"  {rule}: {status}")
    if "details" in results:
        lines.append("")
        lines.append("Details:")
        lines.append(json.dumps(results["details"], indent=2))
    return "\n".join(lines)


def _error_response(msg: str) -> dict[str, Any]:
    """Create an error response."""
    return {
        "content": [{"type": "text", "text": msg}],
        "is_error": True,
    }


def _success_response(text: str) -> dict[str, Any]:
    """Create a success response."""
    return {
        "content": [{"type": "text", "text": text}],
    }


@tool(
    "check_pdf_document",
    "Check document-level accessibility: permission flag, image-only, tagged PDF, "
    "language, title, bookmarks, color contrast.",
    {"pdf_path": str},
)
async def check_pdf_document(args: dict[str, Any]) -> dict[str, Any]:
    """Check document-level accessibility properties."""
    pdf_path = args["pdf_path"]
    if not Path(pdf_path).exists():
        return _error_response(f"PDF not found: {pdf_path}")

    try:
        results = check_document(pdf_path)
        return _success_response(f"Document Checks:\n{_format_results(results)}")
    except Exception as e:
        return _error_response(f"Error checking document: {e}")


@tool(
    "check_pdf_page_content",
    "Check page content accessibility: tagged content, annotations, link structure elements, "
    "untagged structure elements, tab order, encoding, multimedia, scripts, timed responses, navigation.",
    {"pdf_path": str},
)
async def check_pdf_page_content(args: dict[str, Any]) -> dict[str, Any]:
    """Check page content accessibility."""
    pdf_path = args["pdf_path"]
    if not Path(pdf_path).exists():
        return _error_response(f"PDF not found: {pdf_path}")

    try:
        results = check_page_content(pdf_path)
        return _success_response(f"Page Content Checks:\n{_format_results(results)}")
    except Exception as e:
        return _error_response(f"Error checking page content: {e}")


@tool(
    "check_pdf_forms",
    "Check form accessibility: tagged form fields, field descriptions (TU tooltips).",
    {"pdf_path": str},
)
async def check_pdf_forms(args: dict[str, Any]) -> dict[str, Any]:
    """Check form accessibility."""
    pdf_path = args["pdf_path"]
    if not Path(pdf_path).exists():
        return _error_response(f"PDF not found: {pdf_path}")

    try:
        results = check_forms(pdf_path)
        return _success_response(f"Forms Checks:\n{_format_results(results)}")
    except Exception as e:
        return _error_response(f"Error checking forms: {e}")


@tool(
    "check_pdf_alt_text",
    "Check alternate text: figures, nested alt, association, annotation hiding, "
    "links/formulas/forms alt text.",
    {"pdf_path": str},
)
async def check_pdf_alt_text(args: dict[str, Any]) -> dict[str, Any]:
    """Check alternate text accessibility."""
    pdf_path = args["pdf_path"]
    if not Path(pdf_path).exists():
        return _error_response(f"PDF not found: {pdf_path}")

    try:
        results = check_alternate_text(pdf_path)
        return _success_response(f"Alternate Text Checks:\n{_format_results(results)}")
    except Exception as e:
        return _error_response(f"Error checking alt text: {e}")


@tool(
    "check_pdf_tables",
    "Check table structure: rows (TR), cells (TH/TD), headers, regularity, summary, "
    "header scope, header cell spans, and row headers (TH with Scope:Row).",
    {"pdf_path": str},
)
async def check_pdf_tables(args: dict[str, Any]) -> dict[str, Any]:
    """Check table structure accessibility."""
    pdf_path = args["pdf_path"]
    if not Path(pdf_path).exists():
        return _error_response(f"PDF not found: {pdf_path}")

    try:
        results = check_tables(pdf_path)
        return _success_response(f"Tables Checks:\n{_format_results(results)}")
    except Exception as e:
        return _error_response(f"Error checking tables: {e}")


@tool(
    "check_pdf_lists",
    "Check list structure: LI under L, Lbl/LBody under LI.",
    {"pdf_path": str},
)
async def check_pdf_lists(args: dict[str, Any]) -> dict[str, Any]:
    """Check list structure accessibility."""
    pdf_path = args["pdf_path"]
    if not Path(pdf_path).exists():
        return _error_response(f"PDF not found: {pdf_path}")

    try:
        results = check_lists(pdf_path)
        return _success_response(f"Lists Checks:\n{_format_results(results)}")
    except Exception as e:
        return _error_response(f"Error checking lists: {e}")


@tool(
    "check_pdf_headings",
    "Check heading structure: H1-H6 proper nesting without skipped levels.",
    {"pdf_path": str},
)
async def check_pdf_headings(args: dict[str, Any]) -> dict[str, Any]:
    """Check heading structure accessibility."""
    pdf_path = args["pdf_path"]
    if not Path(pdf_path).exists():
        return _error_response(f"PDF not found: {pdf_path}")

    try:
        results = check_headings(pdf_path)
        return _success_response(f"Headings Checks:\n{_format_results(results)}")
    except Exception as e:
        return _error_response(f"Error checking headings: {e}")


@tool(
    "check_pdf_reading_order",
    "Check logical reading order: structure tree order vs visual layout.",
    {"pdf_path": str},
)
async def check_pdf_reading_order(args: dict[str, Any]) -> dict[str, Any]:
    """Check reading order accessibility."""
    pdf_path = args["pdf_path"]
    if not Path(pdf_path).exists():
        return _error_response(f"PDF not found: {pdf_path}")

    try:
        results = check_reading_order(pdf_path)
        return _success_response(f"Reading Order Checks:\n{_format_results(results)}")
    except Exception as e:
        return _error_response(f"Error checking reading order: {e}")


@tool(
    "check_pdf_all",
    "Run all accessibility checks on a PDF at once. Returns combined results.",
    {"pdf_path": str},
)
async def check_pdf_all(args: dict[str, Any]) -> dict[str, Any]:
    """Run all accessibility checks."""
    pdf_path = args["pdf_path"]
    if not Path(pdf_path).exists():
        return _error_response(f"PDF not found: {pdf_path}")

    try:
        all_results = run_all_checks(pdf_path)
        lines = ["All Accessibility Checks:", ""]

        for category, results in all_results.items():
            lines.append(f"## {category.replace('_', ' ').title()}")
            if "results" in results:
                for rule, status in results["results"].items():
                    lines.append(f"  {rule}: {status}")
            lines.append("")

        return _success_response("\n".join(lines))
    except Exception as e:
        return _error_response(f"Error running all checks: {e}")


@tool(
    "check_pdf_link_urls",
    "Compare link URLs between original and output PDFs. Detects fabricated links "
    "(links added with made-up URLs), mismatched URLs (original URL changed), and "
    "missing links (original links not preserved).",
    {"original_pdf_path": str, "output_pdf_path": str},
)
async def check_pdf_link_urls(args: dict[str, Any]) -> dict[str, Any]:
    """Check that link URLs are preserved from original to output PDF."""
    original_pdf_path = args["original_pdf_path"]
    output_pdf_path = args["output_pdf_path"]

    if not Path(original_pdf_path).exists():
        return _error_response(f"Original PDF not found: {original_pdf_path}")
    if not Path(output_pdf_path).exists():
        return _error_response(f"Output PDF not found: {output_pdf_path}")

    try:
        results = check_link_urls(original_pdf_path, output_pdf_path)
        return _success_response(f"Link URL Checks:\n{_format_results(results)}")
    except Exception as e:
        return _error_response(f"Error checking link URLs: {e}")
