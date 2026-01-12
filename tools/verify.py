"""Tool for verifying PDF accessibility."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from .apply_accessibility_annotations import verify_accessibility


@tool(
    "verify_accessibility",
    "Verify accessibility features in a PDF. Checks for structure tree, MCIDs, "
    "nested lists, table structure, alt text, tagged links, bookmarks, and metadata.",
    {"pdf_path": str},
)
async def verify_accessibility_tool(args: dict[str, Any]) -> dict[str, Any]:
    """Verify accessibility features in a PDF.

    Args:
        args: Dictionary with 'pdf_path' key containing the path to the PDF file.

    Returns:
        MCP tool response with verification results.
    """
    pdf_path = args["pdf_path"]

    if not Path(pdf_path).exists():
        return {
            "content": [{"type": "text", "text": f"Error: PDF file not found: {pdf_path}"}],
            "is_error": True,
        }

    try:
        results = verify_accessibility(pdf_path)

        # Format results
        checks = [
            ("Marked (MarkInfo/Marked)", results["marked"]),
            ("Structure Tree (StructTreeRoot)", results["struct_tree"]),
            ("Has MCIDs", results["has_mcids"]),
            ("Nested Lists (L->LI->LBody)", results["has_nested_lists"]),
            ("Table Structure (Table->TR->TH/TD)", results["has_table_structure"]),
            ("Alt Text on Figures", results["has_alt_text"]),
            ("Tagged Links (OBJR)", results["has_tagged_links"]),
            ("Bookmarks/Outlines", results["outlines"]),
        ]

        lines = ["Accessibility Verification Results:", ""]
        all_pass = True
        for name, passed in checks:
            status = "PASS" if passed else "FAIL"
            if not passed:
                all_pass = False
            lines.append(f"  {status}: {name}")

        lines.extend(
            [
                "",
                f"Language: {results['lang'] or 'Not set'}",
                f"Title: {results['title'] or 'Not set'}",
                f"Author: {results['author'] or 'Not set'}",
                f"Link count: {results.get('link_count', 0)}",
                "",
                f"Tag counts: {json.dumps(results['tag_counts'], indent=2)}",
                "",
                f"Overall: {'ALL CHECKS PASSED' if all_pass else 'SOME CHECKS FAILED'}",
            ]
        )

        return {"content": [{"type": "text", "text": "\n".join(lines)}]}

    except Exception as e:
        return {
            "content": [{"type": "text", "text": f"Error verifying PDF: {e}"}],
            "is_error": True,
        }
