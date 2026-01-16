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
    list_existing_links,
    detect_tables,
    apply_bbox,
    batch_apply_bboxes,
    group_elements,
    batch_group_elements,
    finalize_document,
)

# Load environment variables
load_dotenv()

SYSTEM_PROMPT = """You are an accessibility specialist. Convert a PDF into an accessible PDF by annotating elements.

## Tools

1. **list_page_text(pdf_path, page)** - List ALL text on a page with exact bounding boxes
2. **list_existing_links(pdf_path, page)** - List pre-staged link annotations (use their IDs in group_elements)
3. **detect_tables(pdf_path, page)** - Auto-detect tables with exact cell bboxes and role suggestions
4. **batch_apply_bboxes(annotations)** - Annotate multiple elements at once (PREFERRED - use this!)
5. **batch_group_elements(groups)** - Create multiple groups at once (PREFERRED - use this!)
6. **apply_bbox(page, bbox, role, ...)** - Annotate a single leaf element (use batch_apply_bboxes instead)
7. **group_elements(role, child_ids, ...)** - Create a single group (use batch_group_elements instead)
8. **finalize_document(output_path, title, author, lang)** - Build the accessible PDF

## Workflow

1. **View the PDF** using `Read` tool to understand its visual structure
2. **Plan the tree**: Identify headings, paragraphs, lists, tables, figures
3. **Get coordinates**:
   - Call `list_page_text` for text element coordinates
   - Call `detect_tables` for exact table cell bboxes with role suggestions
   - Call `list_existing_links` to find pre-staged link IDs
4. **Annotate in batches**: Use `batch_apply_bboxes` with all elements at once
5. **Group in batches**: Use `batch_group_elements` for all containers at once
6. **Finalize**: Call `finalize_document` to create the accessible PDF

## EFFICIENCY RULES - CRITICAL!

1. **USE BATCH TOOLS**: Always prefer batch_apply_bboxes and batch_group_elements
2. **Trust the coordinates**: Use bboxes from list_page_text and detect_tables directly - no verification needed
3. **Use detect_tables output**: It gives you exact cell bboxes AND tells you which are headers
4. **Minimize tool calls**: Batch everything together

## Example: Efficient Table Annotation

```
# 1. Get table structure (one call)
detect_tables("doc.pdf", 0)
# Returns exact cell bboxes with TH/TD suggestions

# 2. Annotate ALL cells at once (one call)
batch_apply_bboxes([
    {"page": 0, "bbox": [72, 100, 120, 120], "role": "TH", "scope": "Column"},
    {"page": 0, "bbox": [120, 100, 250, 120], "role": "TH", "scope": "Column"},
    {"page": 0, "bbox": [72, 120, 120, 140], "role": "TH", "scope": "Row"},
    {"page": 0, "bbox": [120, 120, 250, 140], "role": "TD"},
    {"page": 0, "bbox": [72, 140, 120, 160], "role": "TH", "scope": "Row"},
    {"page": 0, "bbox": [120, 140, 250, 160], "role": "TD"}
])
# Returns: ["e1", "e2", "e3", "e4", "e5", "e6"]

# 3. Create ALL groups at once (one call)
batch_group_elements([
    {"role": "TR", "child_ids": ["e1", "e2"]},
    {"role": "TR", "child_ids": ["e3", "e4"]},
    {"role": "TR", "child_ids": ["e5", "e6"]},
    {"role": "Table", "child_ids": ["g1", "g2", "g3"], "summary": "Schedule"}
])
```

## Semantic Roles

**Leaf roles** (use with batch_apply_bboxes):
- **H1-H6**: Headings (one H1 per document, no skipped levels)
- **P**: Paragraphs
- **TH**: Table header cell (add scope="Column" or scope="Row")
- **TD**: Table data cell
- **LI**: List item
- **Figure**: Image (add alt="description")
- **Link**: Hyperlink (add uri="https://...")

**Container roles** (use with batch_group_elements):
- **Table**: Groups TR rows (add summary="...")
- **TR**: Groups TH/TD cells
- **L**: Groups LI items

## Important Rules

1. **One H1 per document** - The document title is the only H1
2. **No skipped heading levels** - H1→H2→H3, not H1→H3
3. **Every Figure needs alt text** - Descriptive, not just "image"
4. **TH cells need scope** - "Column" for column headers, "Row" for row headers
5. **Row headers are common**: First column often identifies rows (e.g., "Week 1") - use TH with scope="Row"
6. **Annotate in reading order** - Top-to-bottom, left-to-right
7. **Cover all content** - Every meaningful element needs annotation
8. **Skip artifacts** - Page numbers, headers/footers, decorative elements
9. **CRITICAL - Links in paragraphs**: When a link appears within a paragraph, the Link MUST be nested INSIDE a P element (not as a sibling). Call list_existing_links to get pre-staged link IDs, then use group_elements to create a P that contains those link IDs as children.

## Example: Link Inside a Paragraph

When you see text like "The textbook is Introduction to Physics, Second Edition, authored by..." where the book title is a link:

```
# 1. Get existing links
list_existing_links("doc.pdf", 0)
# Returns: link_0 with text "Introduction to Physics, Second Edition"

# 2. Annotate the paragraph text EXCLUDING the link text
# The link text already has its own bbox from the link annotation
batch_apply_bboxes([
    {"page": 0, "bbox": [72, 225, 230, 240], "role": "P"}  # "The textbook is"
    # Note: Don't annotate the link text separately - it's handled by link_0
])
# Returns: ["e1"]

# 3. Group the P text and Link together into a P container
group_elements(role="P", child_ids='["e1", "link_0"]')
# Creates: P containing [text, Link] - proper nesting!
```

This ensures the Link is nested inside P, not a sibling. Screen readers need this structure.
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

    tools = [
        list_page_text,
        list_existing_links,
        detect_tables,
        apply_bbox,
        batch_apply_bboxes,
        group_elements,
        batch_group_elements,
        finalize_document,
    ]
    allowed_tools = [
        "mcp__accessify__list_page_text",
        "mcp__accessify__list_existing_links",
        "mcp__accessify__detect_tables",
        "mcp__accessify__apply_bbox",
        "mcp__accessify__batch_apply_bboxes",
        "mcp__accessify__group_elements",
        "mcp__accessify__batch_group_elements",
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
                if message.usage:
                    result["usage"] = message.usage
                    # Check for prompt caching
                    cache_read = message.usage.get("cache_read_input_tokens", 0)
                    cache_create = message.usage.get("cache_creation_input_tokens", 0)
                    if cache_read or cache_create:
                        print(f"\n📦 Prompt caching: {cache_read} read, {cache_create} created")
                    else:
                        print(f"\n⚠️  No prompt caching detected")
                    print(f"Token usage: {message.usage}")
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
