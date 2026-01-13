#!/usr/bin/env python3
"""
Accessify Check CLI - Evaluate PDF Accessibility

A Claude Agent SDK application that evaluates PDF accessibility and generates
a detailed markdown report.

Usage:
    uv run python main.py input.pdf > report.md
    uv run python main.py input.pdf --original original.pdf > report.md

When --original is provided, also checks that link URLs are preserved from
the original file (detects fabricated links).

Agent progress is written to stderr, report to stdout.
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

from tools import (
    check_pdf_document,
    check_pdf_page_content,
    check_pdf_forms,
    check_pdf_alt_text,
    check_pdf_tables,
    check_pdf_lists,
    check_pdf_headings,
    check_pdf_reading_order,
    check_pdf_all,
    check_pdf_link_urls,
    get_table_spans_tool,
    verify_visual_reading_order,
)

# Load environment variables
load_dotenv()

SYSTEM_PROMPT = """You are a PDF accessibility evaluation specialist. Your task is to analyze a PDF for accessibility compliance and generate a detailed markdown report.

## Process

1. Use the checking tools to gather accessibility data
2. Use the Read tool to visually examine the PDF for items requiring manual check
3. Generate the accessibility report in the exact format specified below
4. Return the complete report as your final message (do NOT use Write tool)

## Report Format

Generate a markdown report with this EXACT structure:

```markdown
# Accessibility Report

**Filename:** [filename.pdf]
**Report created by:** Claude Code
**Date:** [current date]

## Summary

The checker found problems which may prevent the document from being fully accessible.

- Needs manual check: [count]
- Passed: [count]
- Failed: [count]

## Detailed Report

### Document

| Rule Name | Status | Description |
|-----------|--------|-------------|
| Accessibility permission flag | [status] | Accessibility permission flag must be set |
| Image-only PDF | [status] | Document is not image-only PDF |
| Tagged PDF | [status] | Document is tagged PDF |
| Logical Reading Order | [status] | Document structure provides a logical reading order |
| Primary language | [status] | Text language is specified |
| Title | [status] | Document title is showing in title bar |
| Bookmarks | [status] | Bookmarks are present in large documents |
| Color contrast | [status] | Document has appropriate color contrast |

### Page Content

| Rule Name | Status | Description |
|-----------|--------|-------------|
| Tagged content | [status] | All page content is tagged |
| Tagged annotations | [status] | All annotations are tagged |
| Link structure elements | [status] | Link annotations have corresponding Link structure elements |
| Content reference coverage | [status] | Leaf structure elements have content references (MCIDs) |
| Tab order | [status] | Tab order is consistent with structure order |
| Character encoding | [status] | Reliable character encoding is provided |
| Tagged multimedia | [status] | All multimedia objects are tagged |
| Screen flicker | [status] | Page will not cause screen flicker |
| Scripts | [status] | No inaccessible scripts |
| Timed responses | [status] | Page does not require timed responses |
| Navigation links | [status] | Navigation links are not repetitive |

### Forms

| Rule Name | Status | Description |
|-----------|--------|-------------|
| Tagged form fields | [status] | All form fields are tagged |
| Field descriptions | [status] | All form fields have description |

### Alternate Text

| Rule Name | Status | Description |
|-----------|--------|-------------|
| Figures alternate text | [status] | Figures require alternate text |
| Nested alternate text | [status] | Alternate text that will never be read |
| Associated with content | [status] | Alternate text must be associated with some content |
| Hides annotation | [status] | Alternate text should not hide annotation |
| Other elements alternate text | [status] | Other elements that require alternate text |

### Tables

| Rule Name | Status | Description |
|-----------|--------|-------------|
| Rows | [status] | TR must be a child of Table, THead, TBody, or TFoot |
| TH and TD | [status] | TH and TD must be children of TR |
| Headers | [status] | Tables should have headers |
| Regularity | [status] | Tables must contain the same number of columns in each row and rows in each column |
| Summary | [status] | Tables must have a summary |
| Row headers | [status] | Tables use TH with Scope:Row for row headers |
| Merged cell spans | [status] | Visually merged cells have correct ColSpan/RowSpan tags |

### Lists

| Rule Name | Status | Description |
|-----------|--------|-------------|
| List items | [status] | LI must be a child of L |
| Lbl and LBody | [status] | Lbl and LBody must be children of LI |

### Headings

| Rule Name | Status | Description |
|-----------|--------|-------------|
| Appropriate nesting | [status] | Headings are properly nested (H1, H2, H3, etc.) |
```

## Status Values

Use one of these status values for each rule:

- **Passed** - The PDF meets this accessibility requirement
- **Failed** - The PDF does not meet this requirement
- **Needs manual check** - Cannot be determined automatically, requires human review

## Available Tools

- `check_pdf_document` - Document-level checks (permission, tagged, language, title, bookmarks)
- `check_pdf_page_content` - Page content checks (tagging, annotations, tab order, scripts)
- `check_pdf_forms` - Form accessibility checks
- `check_pdf_alt_text` - Alternate text checks for figures, links, formulas
- `check_pdf_tables` - Table structure checks
- `check_pdf_lists` - List structure checks
- `check_pdf_headings` - Heading hierarchy checks
- `check_pdf_reading_order` - Reading order check
- `check_pdf_all` - Run all checks at once (useful for quick overview)
- `get_table_spans` - Get tagged ColSpan/RowSpan values from PDF structure tree
- `Read` - Built-in tool to visually examine the PDF
- `verify_visual_reading_order` - Compares structure tree reading order against visual layout (returns PDF image + structure order for visual verification)

## Workflow

1. Call `check_pdf_all` to get an overview of all checks
2. Call `verify_visual_reading_order` to check the reading order - this is REQUIRED
   - This tool shows you the structure tree reading order and a rendered PDF image
   - Compare the structure order against the visual layout
   - Mark "Logical Reading Order" as:
     - **Failed** if the structure order does NOT match visual reading flow (e.g., table cells read before headings that visually appear first)
     - **Passed** if structure order matches visual top-to-bottom, left-to-right flow
3. Use `Read` to visually examine the PDF for other manual check items
4. For tables: Look for cells that visually span multiple columns or rows (merged cells). Common examples:
   - Group headers like "Exams" spanning over "Exam 1", "Exam 2", "Final"
   - Row headers spanning multiple rows
   - "Total" cells spanning columns
5. If you see ANY visually merged cells, you MUST call `get_table_spans` to verify the tagged ColSpan/RowSpan values match
6. Mark "Merged cell spans" as:
   - **Failed** if visual merged cells exist but tags show colspan=1/rowspan=1 for all cells
   - **Failed** if the tagged span values don't match the visual layout
   - **Passed** only if all visual merged cells have correct matching ColSpan/RowSpan tags, OR if there are no merged cells
7. Generate and return the complete markdown report as your final message

IMPORTANT: Do NOT use the Write tool. Return the report directly as text.
IMPORTANT: You MUST use the Read tool to view the PDF and MUST call get_table_spans if any tables have visually merged cells.
"""


async def check_pdf_accessibility(input_pdf: str, original_pdf: str | None = None) -> dict[str, Any]:
    """Evaluate PDF accessibility and generate a markdown report.

    Args:
        input_pdf: Path to the input PDF file.
        original_pdf: Optional path to the original PDF for comparison checks.

    Returns:
        Dictionary with result information including the report.
    """
    input_path = Path(input_pdf).resolve()
    original_path = Path(original_pdf).resolve() if original_pdf else None

    if not input_path.exists():
        raise FileNotFoundError(f"Input PDF not found: {input_path}")

    if original_path and not original_path.exists():
        raise FileNotFoundError(f"Original PDF not found: {original_path}")

    print(f"Input PDF:  {input_path}", file=sys.stderr)
    if original_path:
        print(f"Original:   {original_path}", file=sys.stderr)
    print(file=sys.stderr)

    # Create MCP server with our tools
    check_server = create_sdk_mcp_server(
        name="accessify-check",
        version="1.0.0",
        tools=[
            check_pdf_document,
            check_pdf_page_content,
            check_pdf_forms,
            check_pdf_alt_text,
            check_pdf_tables,
            check_pdf_lists,
            check_pdf_headings,
            check_pdf_reading_order,
            check_pdf_all,
            check_pdf_link_urls,
            get_table_spans_tool,
            verify_visual_reading_order,
        ],
    )

    # Configure the agent
    options = ClaudeAgentOptions(
        system_prompt=SYSTEM_PROMPT,
        mcp_servers={"accessify-check": check_server},
        allowed_tools=[
            "mcp__accessify-check__check_pdf_document",
            "mcp__accessify-check__check_pdf_page_content",
            "mcp__accessify-check__check_pdf_forms",
            "mcp__accessify-check__check_pdf_alt_text",
            "mcp__accessify-check__check_pdf_tables",
            "mcp__accessify-check__check_pdf_lists",
            "mcp__accessify-check__check_pdf_headings",
            "mcp__accessify-check__check_pdf_reading_order",
            "mcp__accessify-check__check_pdf_all",
            "mcp__accessify-check__check_pdf_link_urls",
            "mcp__accessify-check__get_table_spans",
            "mcp__accessify-check__verify_visual_reading_order",
            "Read",
        ],
        permission_mode="bypassPermissions",
    )

    # Create the task prompt
    if original_path:
        task_prompt = f"""Evaluate the accessibility of this PDF and generate a markdown report:

Input PDF: {input_path}
Original PDF: {original_path}

Please:
1. Run the accessibility checks on the PDF
2. Use check_pdf_link_urls to compare link URLs between original and input PDFs
3. Visually examine the PDF to verify manual check items
4. Generate and return the complete accessibility report in the specified format

Return only the markdown report as your final message, with no additional commentary."""
    else:
        task_prompt = f"""Evaluate the accessibility of this PDF and generate a markdown report:

Input PDF: {input_path}

Please:
1. Run the accessibility checks on the PDF
2. Visually examine the PDF to verify manual check items
3. Generate and return the complete accessibility report in the specified format

Return only the markdown report as your final message, with no additional commentary."""

    # Run the agent
    result: dict[str, Any] = {"success": False, "report": ""}
    last_text_block = ""

    async with ClaudeSDKClient(options=options) as client:
        await client.query(task_prompt)

        async for message in client.receive_response():
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        # Keep track of last text block for final report
                        last_text_block = block.text
                        print(f"\n{block.text}", file=sys.stderr)
                    elif isinstance(block, ToolUseBlock):
                        print(f"\n[Using tool: {block.name}]", file=sys.stderr)
                    elif isinstance(block, ToolResultBlock):
                        content = block.content
                        if isinstance(content, str) and len(content) > 500:
                            print(f"[Tool result: {len(content)} chars]", file=sys.stderr)
                        else:
                            print("[Tool result]", file=sys.stderr)

            elif isinstance(message, ResultMessage):
                result["success"] = not message.is_error
                result["duration_ms"] = message.duration_ms
                result["num_turns"] = message.num_turns
                result["total_cost_usd"] = message.total_cost_usd
                if message.result:
                    result["report"] = message.result
                elif last_text_block:
                    result["report"] = last_text_block

    return result


def cli() -> None:
    """CLI entry point."""
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        print("\nUsage: uv run python main.py input.pdf [--original original.pdf] > report.md", file=sys.stderr)
        sys.exit(1)

    input_pdf = sys.argv[1]
    original_pdf = None

    # Parse optional --original argument
    if "--original" in sys.argv:
        idx = sys.argv.index("--original")
        if idx + 1 < len(sys.argv):
            original_pdf = sys.argv[idx + 1]
        else:
            print("Error: --original requires a file path", file=sys.stderr)
            sys.exit(1)

    result = asyncio.run(check_pdf_accessibility(input_pdf, original_pdf))

    if result.get("success"):
        print(f"\nCompleted successfully in {result.get('duration_ms', 0) / 1000:.1f}s", file=sys.stderr)
        print(f"Turns: {result.get('num_turns', 0)}", file=sys.stderr)
        if result.get("total_cost_usd"):
            print(f"Cost: ${result['total_cost_usd']:.4f}", file=sys.stderr)
        
        # Output report to stdout
        if result.get("report"):
            print(result["report"])
    else:
        print("\nAgent did not complete successfully", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    cli()
