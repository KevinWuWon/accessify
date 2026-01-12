"""Tool for applying accessibility annotations to PDFs."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from .apply_accessibility_annotations import apply_accessibility, verify_accessibility


@tool(
    "apply_annotations",
    "Apply accessibility annotations to a PDF to create a fully accessible PDF with structure tree, "
    "MCIDs, bookmarks, and metadata. Takes the original PDF, annotations JSON, and elements JSON. "
    "Returns the path to the accessible PDF and verification results.",
    {
        "pdf_path": str,
        "annotations_json": str,
        "elements_json": str,
        "output_path": str,
    },
)
async def apply_annotations(args: dict[str, Any]) -> dict[str, Any]:
    """Apply accessibility annotations to create an accessible PDF.

    Args:
        args: Dictionary with:
            - pdf_path: Path to the input PDF
            - annotations_json: JSON string with accessibility annotations
            - elements_json: JSON string with extracted elements
            - output_path: Path for the output accessible PDF

    Returns:
        MCP tool response with result summary and verification status.
    """
    pdf_path = args["pdf_path"]
    annotations_json = args["annotations_json"]
    elements_json = args["elements_json"]
    output_path = args["output_path"]

    if not Path(pdf_path).exists():
        return {
            "content": [{"type": "text", "text": f"Error: PDF file not found: {pdf_path}"}],
            "is_error": True,
        }

    try:
        # Parse JSON strings
        annotations = json.loads(annotations_json)
        elements = json.loads(elements_json)

        # Write temporary files for the core function
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False
        ) as ann_file:
            json.dump(annotations, ann_file)
            ann_path = ann_file.name

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False
        ) as elem_file:
            json.dump(elements, elem_file)
            elem_path = elem_file.name

        # Apply accessibility
        result = apply_accessibility(
            input_path=pdf_path,
            annotations_path=ann_path,
            output_path=output_path,
            elements_path=elem_path,
        )

        # Verify the output
        verification = verify_accessibility(output_path)

        # Clean up temp files
        Path(ann_path).unlink(missing_ok=True)
        Path(elem_path).unlink(missing_ok=True)

        # Build response
        response_text = f"""Accessibility Applied Successfully!

Output: {output_path}

Results:
- Title: {result['title']}
- Author: {result.get('author', '(not set)')}
- Language: {result['lang']}
- Elements processed: {result['elements_processed']}
- MCIDs created: {result['mcids_created']}
- Links created: {result['links_created']}
- Bookmarks added: {result['bookmarks_added']}
- Role counts: {json.dumps(result['role_counts'])}

Verification:
- Marked: {'PASS' if verification['marked'] else 'FAIL'}
- Structure Tree: {'PASS' if verification['struct_tree'] else 'FAIL'}
- Has MCIDs: {'PASS' if verification['has_mcids'] else 'FAIL'}
- Nested Lists: {'PASS' if verification['has_nested_lists'] else 'FAIL'}
- Table Structure: {'PASS' if verification['has_table_structure'] else 'FAIL'}
- Alt Text: {'PASS' if verification['has_alt_text'] else 'FAIL'}
- Tagged Links: {'PASS' if verification['has_tagged_links'] else 'FAIL'}
- Outlines: {'PASS' if verification['outlines'] else 'FAIL'}
- Language: {verification['lang'] or 'Missing'}
- Title: {verification['title'] or 'Missing'}
- Tag counts: {json.dumps(verification['tag_counts'])}
"""

        return {"content": [{"type": "text", "text": response_text}]}

    except json.JSONDecodeError as e:
        return {
            "content": [{"type": "text", "text": f"Error parsing JSON: {e}"}],
            "is_error": True,
        }
    except Exception as e:
        return {
            "content": [{"type": "text", "text": f"Error applying accessibility: {e}"}],
            "is_error": True,
        }
