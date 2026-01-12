#!/usr/bin/env python3
"""
Accessify Check CLI - Evaluate PDF Accessibility

A Claude Agent SDK application that evaluates PDF accessibility and generates
a detailed markdown report.

Usage:
    uv run python main.py input.pdf report.md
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
)

# Load environment variables
load_dotenv()

SYSTEM_PROMPT = """You are a PDF accessibility evaluation specialist. Your task is to analyze a PDF for accessibility compliance and generate a detailed markdown report.

## Process

1. Use the checking tools to gather accessibility data
2. Use the Read tool to visually examine the PDF for items requiring manual check
3. Generate the accessibility report in the exact format specified below
4. Write the report to the output file using the Write tool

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
- `Read` - Built-in tool to visually examine the PDF
- `Write` - Built-in tool to write the markdown report to file

## Workflow

1. Call `check_pdf_all` to get an overview of all checks
2. Optionally call individual check tools if you need more detail
3. Use `Read` to visually examine the PDF for manual check items like color contrast
4. Generate the complete markdown report
5. Use `Write` to save the report to the output file path

Report your findings as you work through the checks.
"""


async def check_pdf_accessibility(input_pdf: str, output_md: str) -> dict[str, Any]:
    """Evaluate PDF accessibility and generate a markdown report.

    Args:
        input_pdf: Path to the input PDF file.
        output_md: Path for the output markdown report.

    Returns:
        Dictionary with result information.
    """
    input_path = Path(input_pdf).resolve()
    output_path = Path(output_md).resolve()

    if not input_path.exists():
        raise FileNotFoundError(f"Input PDF not found: {input_path}")

    print(f"Input PDF:  {input_path}")
    print(f"Output:     {output_path}")
    print()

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
            "Read",
            "Write",
        ],
        permission_mode="bypassPermissions",
    )

    # Create the task prompt
    task_prompt = f"""Evaluate the accessibility of this PDF and generate a markdown report:

Input PDF: {input_path}
Output report: {output_path}

Please:
1. Run the accessibility checks on the PDF
2. Visually examine the PDF to verify manual check items
3. Generate a complete accessibility report in the specified format
4. Write the report to the output file

Report your progress as you work through each step."""

    # Run the agent
    result: dict[str, Any] = {"success": False}

    async with ClaudeSDKClient(options=options) as client:
        await client.query(task_prompt)

        async for message in client.receive_response():
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        print(f"\n{block.text}")
                    elif isinstance(block, ToolUseBlock):
                        print(f"\n[Using tool: {block.name}]")
                    elif isinstance(block, ToolResultBlock):
                        content = block.content
                        if isinstance(content, str) and len(content) > 500:
                            print(f"[Tool result: {len(content)} chars]")
                        else:
                            print("[Tool result]")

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
        print(f"\n\nAccessibility report created: {output_path}")
    else:
        print(f"\n\nWarning: Report was not created at {output_path}")

    return result


def cli() -> None:
    """CLI entry point."""
    if len(sys.argv) < 3:
        print(__doc__)
        print("\nUsage: uv run python main.py input.pdf report.md")
        sys.exit(1)

    input_pdf = sys.argv[1]
    output_md = sys.argv[2]

    result = asyncio.run(check_pdf_accessibility(input_pdf, output_md))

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
