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

from .tools import apply_annotations_by_bbox

# Load environment variables
load_dotenv()

SYSTEM_PROMPT = """You are an accessibility specialist. Convert a PDF into an accessible PDF by identifying semantic elements and their bounding boxes.

## Quality Target

Your output should match the quality of a professionally-tagged PDF with:
- **Proper heading hierarchy** (single H1, logical H2->H3 flow, no skipped levels)
- **Nested lists** (L -> LI structure with proper nesting)
- **Complete table markup** (Table with TH/TD, proper headers with scope)
- **Figures with alt text** (descriptive, not just "image")
- **Reading order** matching visual layout (top-to-bottom, left-to-right)

## Workflow

1. **View the PDF** using the `Read` tool to understand its visual structure
2. **Identify ALL elements** with their bounding boxes and semantic roles
3. **Apply annotations** using `apply_annotations_by_bbox` (returns verification results)
4. **Verify** all accessibility checks pass; if not, fix and retry

## Bounding Box Format

Each element needs a bbox `[x0, y0, x1, y1]` in points (72 points = 1 inch):
- x0, y0 = top-left corner
- x1, y1 = bottom-right corner
- Coordinates from page top-left

Page dimensions will be provided in the task prompt. Approximate bboxes are fine - they don't need to be pixel-perfect, but must cover ALL text in the element.

## Semantic Roles

- **H1**: Document title (ONE per document)
- **H2-H6**: Section headings (logical hierarchy, no skipped levels - don't go H1 to H3)
- **P**: Body paragraphs
- **L**: List container (with `children` array of LI elements)
- **LI**: List item (nested inside L)
- **Table**: Table container (with `rows` array)
- **TH**: Table header cell (use `"scope": "Column"` or `"scope": "Row"`)
- **TD**: Table data cell
- **Figure**: Images (MUST include `alt` text - be descriptive)
- **Link**: Hyperlinks (include `uri` and `text`)

**Skip these** (mark as Artifact or omit): page numbers, repeated headers/footers, decorative elements.

## JSON Format

```json
{
  "elements": [
    {"role": "H1", "bbox": [72, 50, 500, 80], "text": "Document Title"},
    {"role": "P", "bbox": [72, 100, 540, 180], "text": "Paragraph text..."},
    {
      "role": "L", "bbox": [72, 200, 540, 300],
      "children": [
        {"role": "LI", "bbox": [90, 200, 540, 220], "text": "First item"},
        {"role": "LI", "bbox": [90, 225, 540, 245], "text": "Second item"}
      ]
    },
    {"role": "Figure", "bbox": [72, 520, 300, 700], "alt": "Photo of campus building"}
  ]
}
```

## Table Format (CRITICAL)

For tables, visually identify and count EVERY cell. Use row-based format:

```json
{
  "role": "Table", "bbox": [72, 320, 540, 500],
  "summary": "Course grading breakdown",
  "rows": [
    {"cells": [
      {"role": "TH", "bbox": [72, 320, 150, 350], "text": "Assignment", "scope": "Column"},
      {"role": "TH", "bbox": [150, 320, 250, 350], "text": "Weight", "scope": "Column"}
    ]},
    {"cells": [
      {"role": "TH", "bbox": [72, 350, 150, 380], "text": "Homework", "scope": "Row"},
      {"role": "TD", "bbox": [150, 350, 250, 380], "text": "20%"}
    ]},
    {"cells": [
      {"role": "TH", "bbox": [72, 380, 150, 410], "text": "Exams", "scope": "Row"},
      {"role": "TD", "bbox": [150, 380, 250, 410], "text": "50%"}
    ]}
  ]
}
```

**Table rules:**
- **Column headers** (top row): TH with `"scope": "Column"`
- **Row headers** (first column that identifies rows): TH with `"scope": "Row"`
- **Merged cells**: Use `colspan` and/or `rowspan` attributes
- **Include ALL cells** - count carefully!
- **Table summary**: Brief description of what the table contains

**Multi-level header example (with merged cells):**
```json
{
  "role": "Table", "bbox": [72, 100, 540, 300],
  "summary": "Quarterly results by region",
  "rows": [
    {"cells": [
      {"role": "TH", "bbox": [72, 100, 150, 150], "text": "Region", "scope": "Column", "rowspan": 2},
      {"role": "TH", "bbox": [150, 100, 350, 130], "text": "Q1", "scope": "Column", "colspan": 2},
      {"role": "TH", "bbox": [350, 100, 540, 130], "text": "Q2", "scope": "Column", "colspan": 2}
    ]},
    {"cells": [
      {"role": "TH", "bbox": [150, 130, 250, 150], "text": "Sales", "scope": "Column"},
      {"role": "TH", "bbox": [250, 130, 350, 150], "text": "Returns", "scope": "Column"},
      {"role": "TH", "bbox": [350, 130, 450, 150], "text": "Sales", "scope": "Column"},
      {"role": "TH", "bbox": [450, 130, 540, 150], "text": "Returns", "scope": "Column"}
    ]},
    {"cells": [
      {"role": "TH", "bbox": [72, 150, 150, 180], "text": "North", "scope": "Row"},
      {"role": "TD", "bbox": [150, 150, 250, 180], "text": "$100"},
      {"role": "TD", "bbox": [250, 150, 350, 180], "text": "$5"},
      {"role": "TD", "bbox": [350, 150, 450, 180], "text": "$120"},
      {"role": "TD", "bbox": [450, 150, 540, 180], "text": "$8"}
    ]}
  ]
}
```

## Link Format

Only create Link elements for actual hyperlinks visible in the PDF:

```json
{"role": "Link", "bbox": [72, 400, 200, 420], "text": "Visit our website", "uri": "https://example.com"}
```

**Link rules:**
- Only include links that are visually indicated (underlined, colored, etc.)
- The `uri` must be the actual URL - do NOT fabricate URLs
- If you can't determine the URL, omit the link element

## Important Rules

1. **One H1 only** - The document title should be the only H1
2. **No skipped heading levels** - Don't go from H1 to H3 (use H2 first)
3. **Alt text is required** - Every Figure must have descriptive alt text
4. **Table summaries** - Include a summary describing what the table contains
5. **Row headers** - When a table's first column identifies rows (Week 1, Week 2, etc.), mark those as TH with `"scope": "Row"`
6. **Reading order** - List elements in visual reading order (top-to-bottom, left-to-right)
7. **Cover all content** - Every piece of meaningful content needs a bounding box
8. **Multi-line elements** - Bbox must cover ALL lines of multi-line paragraphs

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

    tools = [apply_annotations_by_bbox]
    allowed_tools = [
        "mcp__accessify__apply_annotations_by_bbox",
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
    import pdfplumber
    with pdfplumber.open(str(input_path)) as pdf:
        page_dims = [(round(p.width, 1), round(p.height, 1)) for p in pdf.pages]

    dims_info = "\n".join([f"- Page {i}: {w} × {h} points" for i, (w, h) in enumerate(page_dims)])

    task_prompt = f"""Make this PDF accessible:

Input PDF: {input_path}
Output PDF: {output_path}

Page dimensions:
{dims_info}

Workflow:
1. Read the PDF visually to identify all semantic elements and their bounding boxes
2. Create a JSON with semantic bboxes (role, bbox coordinates, text)
3. Use apply_annotations_by_bbox to create the accessible PDF
4. Verify all accessibility checks pass

Bboxes should cover ALL text in each element, including multi-line paragraphs."""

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
                        print(f"\n[Using tool: {block.name}]")
                    elif isinstance(block, ToolResultBlock):
                        # Tool results are often long, show a summary
                        content = block.content
                        if isinstance(content, str) and len(content) > 500:
                            print(f"[Tool result: {len(content)} chars]")
                        else:
                            print(f"[Tool result]")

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
