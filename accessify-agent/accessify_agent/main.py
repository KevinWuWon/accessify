#!/usr/bin/env python3
"""
Accessify Agent - Convert PDFs to Accessible PDFs

A Claude Agent SDK application that converts non-accessible PDFs into fully
accessible PDFs with proper structure tree linking, semantic annotations,
and metadata.

Usage:
    uv run accessify input.pdf [output.pdf]

If output.pdf is not specified, creates input_accessible.pdf.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    create_sdk_mcp_server,
)
from dotenv import load_dotenv
import pdfplumber

from .tools import (
    list_page_text,
    detect_tables,
    preview_bbox,
    snap_bbox,
    apply_bbox,
    group_elements,
    finalize_document,
)

# Load environment variables
load_dotenv()

SYSTEM_PROMPT = """You are an accessibility specialist. Convert a PDF into an accessible PDF by annotating elements.

## Tools

1. **list_page_text(pdf_path, page)** - List ALL text on a page with exact bounding boxes
2. **detect_tables(pdf_path, page)** - Auto-detect tables and get exact cell bboxes. USE THIS FOR TABLES!
3. **preview_bbox(pdf_path, page, bbox)** - Verify what text is in a specific bounding box
4. **snap_bbox(page, bbox)** - Get tight coordinates that exactly fit the content
5. **apply_bbox(page, bbox, role, ...)** - Annotate a leaf element, returns an ID
6. **group_elements(role, child_ids, ...)** - Group IDs into containers (Table, TR, L)
7. **finalize_document(output_path, title, author, lang)** - Build the accessible PDF

## Workflow

1. **View the PDF** using `Read` tool to understand its visual structure
2. **Plan the tree**: Identify what elements exist (headings, paragraphs, lists, tables, figures) and their hierarchy
3. **Get coordinates**:
   - Call `list_page_text` for regular text elements
   - Call `detect_tables` to get exact table cell bboxes - this is much easier than finding cell bboxes manually!
4. **Annotate leaves**: Use `apply_bbox` with the exact coordinates - save returned IDs
5. **Build containers**: Group elements bottom-up with `group_elements`:
   - TH/TD cells → TR rows → Table
   - LI items → L list
6. **Finalize**: Call `finalize_document` to create the accessible PDF

## Bounding Box Format

Bbox is `[x0, y0, x1, y1]` in points (72 points = 1 inch):
- x0, y0 = top-left corner
- x1, y1 = bottom-right corner

## Example: Annotating a Table

```
# Use detect_tables to get exact cell bboxes - IT TELLS YOU WHICH CELLS ARE ROW HEADERS!
detect_tables("doc.pdf", 0) → Shows exact bboxes with TH/TD suggestions

# Example output for a schedule table:
# Row 0:
#   [0] TH scope="Column": [72, 100, 120, 120] "Week"
#   [1] TH scope="Column": [120, 100, 250, 120] "Topic"
# Row 1:
#   [0] TH scope="Row": [72, 120, 120, 140] "1"      ← Row header!
#   [1] TD: [120, 120, 250, 140] "Introduction"
# Row 2:
#   [0] TH scope="Row": [72, 140, 120, 160] "2"      ← Row header!
#   [1] TD: [120, 140, 250, 160] "Kinematics"
# Note: First column appears to be row headers (use TH with scope="Row")

# Follow the tool's suggestions exactly:
apply_bbox(0, [72, 100, 120, 120], "TH", scope="Column") → "e1"
apply_bbox(0, [120, 100, 250, 120], "TH", scope="Column") → "e2"
apply_bbox(0, [72, 120, 120, 140], "TH", scope="Row") → "e3"   # Row header!
apply_bbox(0, [120, 120, 250, 140], "TD") → "e4"
apply_bbox(0, [72, 140, 120, 160], "TH", scope="Row") → "e5"   # Row header!
apply_bbox(0, [120, 140, 250, 160], "TD") → "e6"

# Group cells into rows
group_elements("TR", ["e1", "e2"]) → "g1"
group_elements("TR", ["e3", "e4"]) → "g2"
group_elements("TR", ["e5", "e6"]) → "g3"

# Group rows into table
group_elements("Table", ["g1", "g2", "g3"], summary="Weekly schedule") → "g4"
```

## Semantic Roles

**Leaf roles** (use with apply_bbox):
- **H1-H6**: Headings (one H1 per document, no skipped levels)
- **P**: Paragraphs
- **TH**: Table header cell (add scope="Column" or scope="Row")
- **TD**: Table data cell
- **LI**: List item
- **Figure**: Image (add alt="description")
- **Link**: Hyperlink (add uri="https://...")

**Container roles** (use with group_elements):
- **Table**: Groups TR rows (add summary="...")
- **TR**: Groups TH/TD cells
- **L**: Groups LI items

## Important Rules

1. **One H1 per document** - The document title is the only H1
2. **No skipped heading levels** - H1→H2→H3, not H1→H3
3. **Every Figure needs alt text** - Descriptive, not just "image"
4. **TH cells need scope** - "Column" for column headers, "Row" for row headers
5. **Row headers are common**: Tables often have BOTH column headers (first row, Scope="Column") AND row headers (first column of data rows, Scope="Row"). If the first column identifies what each row is about (e.g., "Week 1", "Monday", "Product A"), use TH with Scope="Row"
6. **Annotate in reading order** - Top-to-bottom, left-to-right
7. **Cover all content** - Every meaningful element needs annotation
8. **Skip artifacts** - Page numbers, headers/footers, decorative elements

Report progress as you work through the document.
"""


async def make_pdf_accessible(input_pdf: str, output_pdf: str | None = None) -> dict[str, Any]:
    """Convert a PDF to an accessible PDF.

    Args:
        input_pdf: Path to the input PDF file.
        output_pdf: Path for the output accessible PDF. If None, appends '_accessible'.

    Returns:
        Dictionary with result information.
    """
    input_path = Path(input_pdf).resolve()

    if not input_path.exists():
        raise FileNotFoundError(f"Input PDF not found: {input_path}")

    if output_pdf is None:
        output_path = input_path.parent / f"{input_path.stem}_accessible.pdf"
    else:
        output_path = Path(output_pdf).resolve()

    print(f"Input:  {input_path}")
    print(f"Output: {output_path}")
    print()

    tools = [list_page_text, detect_tables, preview_bbox, snap_bbox, apply_bbox, group_elements, finalize_document]
    allowed_tools = [
        "mcp__accessify__list_page_text",
        "mcp__accessify__detect_tables",
        "mcp__accessify__preview_bbox",
        "mcp__accessify__snap_bbox",
        "mcp__accessify__apply_bbox",
        "mcp__accessify__group_elements",
        "mcp__accessify__finalize_document",
        "Read",  # Built-in tool for PDF visual analysis
    ]

    # Create MCP server with our tools
    accessify_server = create_sdk_mcp_server(
        name="accessify",
        version="1.0.0",
        tools=tools,
    )

    # Configure the agent
    options = ClaudeAgentOptions(
        system_prompt=SYSTEM_PROMPT,
        mcp_servers={"accessify": accessify_server},
        allowed_tools=allowed_tools,
        permission_mode="bypassPermissions",
    )

    # Get page dimensions from the PDF
    with pdfplumber.open(str(input_path)) as pdf:
        page_dims = [(round(p.width, 1), round(p.height, 1)) for p in pdf.pages]

    dims_info = "\n".join([f"- Page {i}: {w} × {h} points" for i, (w, h) in enumerate(page_dims)])

    task_prompt = f"""Make this PDF accessible:

Input PDF: {input_path}
Output PDF: {output_path}

Page dimensions:
{dims_info}

Start by reading the PDF visually to understand its structure, then plan your annotation tree."""

    # Run the agent
    result: dict[str, Any] = {"success": False}

    async with ClaudeSDKClient(options=options) as client:
        await client.query(task_prompt)

        # Use receive_response() which naturally stops at ResultMessage
        async for message in client.receive_response():
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        print(f"\n{block.text}")
                    elif isinstance(block, ToolUseBlock):
                        print(f"\n[Tool: {block.name}]")
                        if hasattr(block, "input") and block.input:
                            import json
                            params = json.dumps(block.input, indent=2, default=str)
                            print(f"Params: {params}")
                    elif isinstance(block, ToolResultBlock):
                        content = block.content
                        if isinstance(content, str):
                            print(f"Result:\n{content[:2000]}")
                            if len(content) > 2000:
                                print(f"... ({len(content) - 2000} more chars)")
                        elif isinstance(content, list):
                            for item in content:
                                if isinstance(item, dict) and item.get("type") == "text":
                                    text = item.get("text", "")
                                    print(f"Result:\n{text[:2000]}")
                                    if len(text) > 2000:
                                        print(f"... ({len(text) - 2000} more chars)")
                        else:
                            print(f"Result: {content}")

            elif isinstance(message, ResultMessage):
                result["success"] = not message.is_error
                result["duration_ms"] = message.duration_ms
                result["num_turns"] = message.num_turns
                result["total_cost_usd"] = message.total_cost_usd
                if message.result:
                    result["final_result"] = message.result

    # Check if output was created
    if output_path.exists():
        result["output_path"] = str(output_path)
        print(f"\n\nAccessible PDF created: {output_path}")
    else:
        print(f"\n\nWarning: Output PDF was not created at {output_path}")

    return result


def cli() -> None:
    """CLI entry point."""
    if len(sys.argv) < 2:
        print(__doc__)
        print("\nUsage: uv run accessify input.pdf [output.pdf]")
        sys.exit(1)

    input_pdf = sys.argv[1]
    output_pdf = sys.argv[2] if len(sys.argv) > 2 else None

    result = asyncio.run(make_pdf_accessible(input_pdf, output_pdf))

    if result.get("success"):
        print(f"\nCompleted successfully in {result.get('duration_ms', 0) / 1000:.1f}s")
        print(f"Turns: {result.get('num_turns', 0)}")
        if result.get("total_cost_usd"):
            print(f"Cost: ${result['total_cost_usd']:.4f}")
    else:
        print("\nAgent did not complete successfully")
        sys.exit(1)


if __name__ == "__main__":
    cli()
