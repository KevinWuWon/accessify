#!/usr/bin/env python3
"""
Accessify Agent - Convert PDFs to Accessible PDFs

A Claude Agent SDK application that converts non-accessible PDFs into fully
accessible PDFs with proper structure tree linking, semantic annotations,
and metadata.

Usage:
    uv run python main.py input.pdf [output.pdf]
    uv run python main.py input.pdf output.pdf --reference reference_accessible.pdf

If output.pdf is not specified, creates input_accessible.pdf.
Use --reference to provide a ground truth accessible PDF for extracting correct link URLs.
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

from tools import apply_annotations, apply_annotations_by_bbox, extract_elements, extract_reference_links, verify_accessibility_tool, get_table_spans_tool, verify_reading_order_tool

# Load environment variables
load_dotenv()

SYSTEM_PROMPT = """You are an accessibility specialist agent. Your task is to convert a non-accessible PDF into a fully accessible PDF with proper structure tree linking (MCIDs), correct nesting (lists, tables), and complete metadata.

## Quality Target

Your output should match the quality of a professionally-tagged PDF with:
- **Proper heading hierarchy** (single H1, logical H2->H3 flow)
- **Nested lists** (L -> LI -> LBody structure)
- **Complete table markup** (Table -> TR -> TH/TD with headers)
- **Figures with alt text** (descriptive, not just "image")
- **Tagged links** (with URI preserved)
- **Reading order** matching visual layout

## Workflow

You have access to these tools:

1. **extract_elements** - Extract all text, images, links, and tables from the PDF
2. **extract_reference_links** - Extract link URLs from a reference accessible PDF (use when a reference PDF path is provided)
3. **apply_annotations** - Apply accessibility annotations to create the accessible PDF
4. **verify_accessibility** - Verify the accessibility features in the output PDF
5. **get_table_spans** - Get the tagged ColSpan/RowSpan values from PDF structure tree
6. **verify_reading_order** - Verify that reading order matches visual order
7. **Read** (built-in) - Read the PDF visually to understand its structure

Follow this 7-step process:

### Step 1: Extract Elements
Use `extract_elements` to get a JSON structure of all PDF content including:
- Text elements with font size, bold detection, position
- Images with bounding boxes
- Links with URIs and positions
- Table IDs and locations (you will describe table structure visually)

### Step 2: Visual Analysis (CRITICAL FOR TABLES)
Use the built-in `Read` tool to view the PDF and understand its visual structure:
- Identify headings by size, boldness, position
- Spot lists (bulleted or numbered items)
- **TABLES: Count EVERY cell you see and note merged cells carefully**
- Find images that need alt text descriptions
- Locate hyperlinks and potential links (underlined text, book titles)

**For tables, visually identify:**
- How many rows are there?
- How many columns in each row?
- Which cells span multiple columns (colspan) or rows (rowspan)?
- Which cells are headers (TH) vs data (TD)?
- Include ALL cells with their exact text content

### Step 3: Create Annotations
Based on your analysis, create the annotations JSON with semantic roles:

**Roles:**
- H1: Document title (ONE per document)
- H2-H6: Section headings (logical hierarchy, no skipped levels)
- P: Body paragraphs
- L: List container (with children array)
- LI: List item (with parent reference)
- Table: Table container (with children array and summary)
- TH: Table header cell (use `"scope": "Column"` for column headers, `"scope": "Row"` for row headers)
- TD: Table data cell
- Figure: Images (MUST include alt text)
- Link: Hyperlinks (ONLY if the extracted elements contain links with URIs - see rules below)
- skip: Decorative elements, page numbers

**Required nesting:**
- Lists: L -> LI (script auto-creates LBody)
- Tables: Use the row-based format shown below (script auto-creates TR wrappers)

**Annotations JSON format:**
```json
{
  "title": "Document Title",
  "author": "Author Name",
  "lang": "en-US",
  "structure": [
    {"id": "p0_img0", "role": "Figure", "alt": "Description of image"},
    {"id": "p0_e0", "role": "H1"},
    {"id": "p0_e1", "role": "P"},
    {"id": "list1", "role": "L", "children": ["p0_e2", "p0_e3"]},
    {"id": "p0_e2", "role": "LI", "parent": "list1"},
    {"id": "p0_e3", "role": "LI", "parent": "list1"}
  ]
}
```

**Link handling (CRITICAL - do not fabricate URLs):**
- If a reference PDF path is provided, use `extract_reference_links` to get the correct URLs
- Match reference links to visual elements by position (bbox) to create proper Link annotations
- If no reference PDF is provided, ONLY create links if the extracted elements contain links with URIs
- Use the EXACT URI from the reference/extracted elements - NEVER make up or modify URLs
- If there are no source URLs available, do NOT create Link elements
- Example Link (only when you have a real URL from reference or extraction):
  `{"id": "p0_link0", "role": "Link", "uri": "https://real-url-from-source.com", "text_ref": "p0_e5"}`

**Table format (IMPORTANT - use this row-based format for all tables):**
Describe tables by what you SEE visually - list each row with its cells. The system matches cell text to content automatically.

```json
{
  "id": "p0_table0",
  "role": "Table",
  "summary": "Course grading breakdown by assignment type",
  "rows": [
    {"cells": [
      {"text": "Homework", "role": "TH", "scope": "Column", "rowspan": 2},
      {"text": "Exams", "role": "TH", "scope": "Column", "colspan": 3},
      {"text": "Projects", "role": "TH", "scope": "Column", "colspan": 3}
    ]},
    {"cells": [
      {"text": "1", "role": "TH", "scope": "Column"},
      {"text": "2", "role": "TH", "scope": "Column"},
      {"text": "Final", "role": "TH", "scope": "Column"},
      {"text": "1", "role": "TH", "scope": "Column"},
      {"text": "2", "role": "TH", "scope": "Column"},
      {"text": "Final", "role": "TH", "scope": "Column"}
    ]},
    {"cells": [
      {"text": "15%", "role": "TD"},
      {"text": "15%", "role": "TD"},
      {"text": "15%", "role": "TD"},
      {"text": "20%", "role": "TD"},
      {"text": "10%", "role": "TD"},
      {"text": "10%", "role": "TD"},
      {"text": "15%", "role": "TD"}
    ]}
  ]
}
```

**Key table rules:**
- Describe cells in visual reading order (left to right, top to bottom)
- Use `colspan` when a cell spans multiple columns horizontally
- Use `rowspan` when a cell spans multiple rows vertically  
- Cells with rowspan appear in the row where they START (not repeated in subsequent rows)
- Row headers (first column that identifies each row) use `"scope": "Row"`
- Column headers (top row that labels each column) use `"scope": "Column"`

### Step 4: Apply Annotations
Use `apply_annotations` with:
- The input PDF path
- Your annotations JSON (as a string)
- The extracted elements JSON (as a string)
- The output PDF path

### Step 5: Verify Basic Checks
The apply_annotations tool automatically runs verification. Check that all pass:
- Marked: PASS
- Structure Tree: PASS
- Has MCIDs: PASS
- Nested Lists: PASS (if document has lists)
- Table Structure: PASS (if document has tables)
- Alt Text: PASS (if document has figures)
- Tagged Links: PASS (if document has links)

If any checks fail, analyze what's wrong and try again with corrected annotations.

### Step 6: Verify Reading Order
Use `verify_reading_order` to check that the structure tree order matches the visual reading order:
- This ensures screen readers read content in the correct visual order
- If FAILED, the structure tree was built in wrong order (likely a bug in annotations)
- If PASSED, reading order is correct

### Step 7: Verify Merged Cell Spans
If the document has tables with visually merged cells (cells spanning multiple rows or columns):
1. Use `Read` to view the output PDF and identify any visually merged cells
2. Use `get_table_spans` to get the tagged ColSpan/RowSpan values from the structure tree
3. Compare: Every visually merged cell must have matching ColSpan/RowSpan values in the tags
   - A cell spanning 3 columns visually must have `colspan=3` in the structure
   - A cell spanning 2 rows visually must have `rowspan=2` in the structure
4. If there are mismatches, report which cells have incorrect spans

**Common merged cell patterns to look for:**
- Group headers spanning multiple columns (e.g., "Exams" over "Exam 1", "Exam 2", "Final")
- Row headers spanning multiple rows
- "Total" or summary rows spanning columns

If merged cells are tagged incorrectly (all have colspan=1, rowspan=1 when they visually span more), this is a failure that needs to be fixed in the annotations.

## Important Rules

1. **One H1 only** - The document title should be the only H1
2. **No skipped heading levels** - Don't go from H1 to H3
3. **Alt text is required** - Every Figure must have descriptive alt text
4. **NEVER fabricate link URLs** - Only create Link elements if the extracted elements JSON contains links with real URIs. Do NOT invent URLs like "example.com" for text that looks like it could be a link.
5. **Table summaries** - Include a summary describing what the table contains
6. **Row headers REQUIRED** - When a table's first column contains values that identify each row (e.g., Week 1, Week 2, etc. or Item names), mark those cells as TH with `"scope": "Row"`. This is mandatory for tables where the first column provides row identifiers.
7. **Column headers required** - Table header row cells in the first row must use TH with `"scope": "Column"`
8. **Skip decorative elements** - Page numbers, repeated headers/footers, decorations

## Table Header Examples

**Schedule table (Week, Topic, Reading):**
```json
{"id": "p0_table0", "role": "Table", "summary": "Course schedule by week",
 "rows": [
   {"cells": [
     {"text": "Week", "role": "TH", "scope": "Column"},
     {"text": "Topic", "role": "TH", "scope": "Column"},
     {"text": "Reading", "role": "TH", "scope": "Column"}
   ]},
   {"cells": [
     {"text": "Week 1", "role": "TH", "scope": "Row"},
     {"text": "Introduction", "role": "TD"},
     {"text": "Ch. 1", "role": "TD"}
   ]},
   {"cells": [
     {"text": "Week 2", "role": "TH", "scope": "Row"},
     {"text": "Basics", "role": "TD"},
     {"text": "Ch. 2", "role": "TD"}
   ]}
 ]}
```

**Multi-level header table (with merged cells):**
```json
{"id": "p0_table0", "role": "Table", "summary": "Quarterly results by region",
 "rows": [
   {"cells": [
     {"text": "Region", "role": "TH", "scope": "Column", "rowspan": 2},
     {"text": "Q1", "role": "TH", "scope": "Column", "colspan": 2},
     {"text": "Q2", "role": "TH", "scope": "Column", "colspan": 2}
   ]},
   {"cells": [
     {"text": "Sales", "role": "TH", "scope": "Column"},
     {"text": "Returns", "role": "TH", "scope": "Column"},
     {"text": "Sales", "role": "TH", "scope": "Column"},
     {"text": "Returns", "role": "TH", "scope": "Column"}
   ]},
   {"cells": [
     {"text": "North", "role": "TH", "scope": "Row"},
     {"text": "$100", "role": "TD"},
     {"text": "$5", "role": "TD"},
     {"text": "$120", "role": "TD"},
     {"text": "$8", "role": "TD"}
   ]}
 ]}
```

Report progress as you work through each step.
"""

VISION_FIRST_SYSTEM_PROMPT = """You are an accessibility specialist. Convert a PDF into an accessible PDF by identifying semantic elements and their bounding boxes.

## Workflow

1. **View the PDF** using the `Read` tool
2. **Identify elements** and their bounding boxes: headings (H1-H6), paragraphs (P), lists (L with LI children), tables (Table with rows), figures (with alt text)
3. **Apply annotations** using `apply_annotations_by_bbox` (returns verification results)

## Bounding Box Format

Each element needs a bbox `[x0, y0, x1, y1]` in points (72 points = 1 inch):
- x0, y0 = top-left corner
- x1, y1 = bottom-right corner
- Coordinates from page top-left

Page dimensions will be provided in the task prompt.

## JSON Format

```json
{
  "elements": [
    {"role": "H1", "bbox": [72, 50, 500, 80], "text": "Document Title"},
    {"role": "P", "bbox": [72, 100, 540, 180], "text": "Paragraph text..."},
    {
      "role": "L", "bbox": [72, 200, 540, 300],
      "children": [
        {"role": "LI", "bbox": [90, 200, 540, 220], "text": "• First item"},
        {"role": "LI", "bbox": [90, 225, 540, 245], "text": "• Second item"}
      ]
    },
    {
      "role": "Table", "bbox": [72, 320, 540, 500],
      "rows": [
        {"cells": [
          {"role": "TH", "bbox": [72, 320, 200, 350], "text": "Header", "scope": "Column"}
        ]},
        {"cells": [
          {"role": "TD", "bbox": [72, 350, 200, 380], "text": "Data"}
        ]}
      ]
    },
    {"role": "Figure", "bbox": [72, 520, 300, 700], "alt": "Description of image"}
  ]
}
```

## Rules

- **One H1** per document (the title)
- **Bboxes must cover ALL text** in the element (including multi-line paragraphs)
- **Figures need alt text**
- **Tables**: TH cells need `"scope": "Column"` or `"scope": "Row"`
- Approximate bboxes are fine - they don't need to be pixel-perfect
"""


async def make_pdf_accessible(input_pdf: str, output_pdf: str | None = None, reference_pdf: str | None = None, vision_first: bool = False) -> dict[str, Any]:
    """Convert a PDF to an accessible PDF.

    Args:
        input_pdf: Path to the input PDF file.
        output_pdf: Path for the output accessible PDF. If None, appends '_accessible'.
        reference_pdf: Optional path to a reference accessible PDF for extracting correct link URLs.
        vision_first: If True, use vision-first bbox approach instead of element labeling.

    Returns:
        Dictionary with result information.
    """
    input_path = Path(input_pdf).resolve()
    reference_path = Path(reference_pdf).resolve() if reference_pdf else None

    if not input_path.exists():
        raise FileNotFoundError(f"Input PDF not found: {input_path}")

    if reference_path and not reference_path.exists():
        raise FileNotFoundError(f"Reference PDF not found: {reference_path}")

    if output_pdf is None:
        output_path = input_path.parent / f"{input_path.stem}_accessible.pdf"
    else:
        output_path = Path(output_pdf).resolve()

    print(f"Input:  {input_path}")
    print(f"Output: {output_path}")
    if reference_path:
        print(f"Reference: {reference_path}")
    if vision_first:
        print("Mode: Vision-First (bbox-based)")
    print()

    # Select tools and prompt based on mode
    if vision_first:
        tools = [apply_annotations_by_bbox]
        allowed_tools = [
            "mcp__accessify__apply_annotations_by_bbox",
            "Read",  # Built-in tool for PDF visual analysis
        ]
        system_prompt = VISION_FIRST_SYSTEM_PROMPT
    else:
        tools = [extract_elements, extract_reference_links, apply_annotations, verify_accessibility_tool, get_table_spans_tool, verify_reading_order_tool]
        allowed_tools = [
            "mcp__accessify__extract_elements",
            "mcp__accessify__extract_reference_links",
            "mcp__accessify__apply_annotations",
            "mcp__accessify__verify_accessibility",
            "mcp__accessify__get_table_spans",
            "mcp__accessify__verify_reading_order",
            "Read",  # Built-in tool for PDF visual analysis
        ]
        system_prompt = SYSTEM_PROMPT

    # Create MCP server with our tools
    accessify_server = create_sdk_mcp_server(
        name="accessify",
        version="1.0.0",
        tools=tools,
    )

    # Configure the agent
    options = ClaudeAgentOptions(
        system_prompt=system_prompt,
        mcp_servers={"accessify": accessify_server},
        allowed_tools=allowed_tools,
        permission_mode="bypassPermissions",
    )

    # Create the task prompt
    if vision_first:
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
    elif reference_path:
        task_prompt = f"""Make this PDF accessible:

Input PDF: {input_path}
Output PDF: {output_path}
Reference PDF: {reference_path}

Please follow this workflow:
1. Extract elements from the input PDF
2. Extract link URLs from the reference PDF using extract_reference_links
3. Read the PDF visually to understand its structure
4. Create accessibility annotations with proper semantic roles
   - Use the URLs from the reference PDF for any Link elements
   - Match links by position (bbox) to find which text elements should be links
5. Apply the annotations to create the accessible PDF
6. Verify all accessibility checks pass

Report your progress as you work through each step."""
    else:
        task_prompt = f"""Make this PDF accessible:

Input PDF: {input_path}
Output PDF: {output_path}

Please follow the workflow:
1. Extract elements from the PDF
2. Read the PDF visually to understand its structure
3. Create accessibility annotations with proper semantic roles
   - Only create Link elements if the extracted elements contain links with URIs
   - Do NOT fabricate URLs for text that looks like links
4. Apply the annotations to create the accessible PDF
5. Verify all accessibility checks pass

Report your progress as you work through each step."""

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
        print("\nUsage: uv run python main.py input.pdf [output.pdf] [--reference reference.pdf] [--vision-first]")
        sys.exit(1)

    input_pdf = sys.argv[1]
    output_pdf = None
    reference_pdf = None
    vision_first = False

    # Parse arguments
    args = sys.argv[2:]
    i = 0
    while i < len(args):
        if args[i] == "--reference":
            if i + 1 < len(args):
                reference_pdf = args[i + 1]
                i += 2
            else:
                print("Error: --reference requires a file path", file=sys.stderr)
                sys.exit(1)
        elif args[i] == "--vision-first":
            vision_first = True
            i += 1
        elif output_pdf is None and not args[i].startswith("--"):
            output_pdf = args[i]
            i += 1
        else:
            i += 1

    result = asyncio.run(make_pdf_accessible(input_pdf, output_pdf, reference_pdf, vision_first))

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
