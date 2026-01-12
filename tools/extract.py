"""Tool for extracting PDF elements for annotation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from .extract_for_annotation import extract_for_annotation


@tool(
    "extract_elements",
    "Extract text elements, images, links, and tables from a PDF for accessibility annotation. "
    "Returns a JSON structure with all extractable content including font sizes, positions, and table cells.",
    {"pdf_path": str},
)
async def extract_elements(args: dict[str, Any]) -> dict[str, Any]:
    """Extract elements from PDF for accessibility annotation.

    Args:
        args: Dictionary with 'pdf_path' key containing the path to the PDF file.

    Returns:
        MCP tool response with extracted elements as JSON.
    """
    pdf_path = args["pdf_path"]

    if not Path(pdf_path).exists():
        return {
            "content": [{"type": "text", "text": f"Error: PDF file not found: {pdf_path}"}],
            "is_error": True,
        }

    try:
        result = extract_for_annotation(pdf_path)
        return {
            "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
        }
    except Exception as e:
        return {
            "content": [{"type": "text", "text": f"Error extracting PDF: {e}"}],
            "is_error": True,
        }
