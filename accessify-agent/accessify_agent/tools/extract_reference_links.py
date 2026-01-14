"""Tool for extracting link URLs from a reference/ground truth accessible PDF."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from accessify_core import extract_links


@tool(
    "extract_reference_links",
    "Extract link URLs from a reference accessible PDF. Use this when you have a ground truth "
    "accessible version of the PDF to get the correct URLs for creating link annotations. "
    "Returns a list of links with their page, position (bbox), and URI.",
    {"reference_pdf_path": str},
)
async def extract_reference_links(args: dict[str, Any]) -> dict[str, Any]:
    """Extract links from a reference PDF to get correct URLs.

    Args:
        args: Dictionary with 'reference_pdf_path' key containing the path to the reference PDF.

    Returns:
        MCP tool response with extracted links as JSON.
    """
    pdf_path = args["reference_pdf_path"]

    if not Path(pdf_path).exists():
        return {
            "content": [{"type": "text", "text": f"Error: Reference PDF not found: {pdf_path}"}],
            "is_error": True,
        }

    try:
        links_by_page = extract_links(pdf_path)

        # Flatten to a simple list
        all_links = []
        for page_num, links in links_by_page.items():
            for link in links:
                all_links.append({
                    "page": page_num,
                    "bbox": link.get("bbox"),
                    "uri": link.get("uri"),
                    "text": link.get("text"),
                })

        result = {
            "total_links": len(all_links),
            "links": all_links,
        }

        if not all_links:
            return {
                "content": [{"type": "text", "text": "No link annotations found in reference PDF."}],
            }

        return {
            "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
        }
    except Exception as e:
        return {
            "content": [{"type": "text", "text": f"Error extracting links from reference PDF: {e}"}],
            "is_error": True,
        }
