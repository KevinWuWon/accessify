#!/usr/bin/env python3
"""CLI entry point for PDF accessibility visualization."""

from __future__ import annotations

import sys
from pathlib import Path

from viz_extraction import extract_for_visualization
from viz_template import render_viz_html


def main() -> None:
    if len(sys.argv) != 3:
        print("Usage: uv run python main.py <input.pdf> <output.html>")
        print()
        print("Example:")
        print("  uv run python main.py ../samples/syllabus.pdf ../outputs/syllabus_viz.html")
        sys.exit(1)

    input_pdf = sys.argv[1]
    output_html = sys.argv[2]

    # Validate input
    if not Path(input_pdf).exists():
        print(f"Error: Input file not found: {input_pdf}")
        sys.exit(1)

    if not input_pdf.lower().endswith(".pdf"):
        print(f"Error: Input must be a PDF file: {input_pdf}")
        sys.exit(1)

    print(f"Extracting accessibility data from {input_pdf}...")
    viz_data = extract_for_visualization(input_pdf)

    print(f"Generating visualization...")
    html = render_viz_html(viz_data, input_pdf)

    print(f"Writing to {output_html}...")
    Path(output_html).write_text(html, encoding="utf-8")

    print(f"Done! Open {output_html} in a browser to view.")


if __name__ == "__main__":
    main()
