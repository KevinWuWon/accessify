#!/usr/bin/env python3
"""CLI entry point for PDF accessibility visualization."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pikepdf

from viz_extraction import (
    extract_annotations,
    extract_artifacts,
    extract_article_threads,
    extract_bookmarks,
    extract_for_visualization,
    extract_metadata,
    extract_struct_tree_root_metadata,
    extract_structure_tree,
)
from viz_template import render_viz_html
from viz_text_output import format_structure_tree_text


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Visualize PDF accessibility structure",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Generate HTML visualization
  uv run python main.py input.pdf output.html

  # Generate text output of structure tree
  uv run python main.py --text input.pdf output.txt

  # Print structure tree to stdout
  uv run python main.py --text input.pdf -
""",
    )
    parser.add_argument(
        "--text",
        action="store_true",
        help="Output structure tree as text instead of HTML visualization",
    )
    parser.add_argument(
        "input_pdf",
        help="Input PDF file",
    )
    parser.add_argument(
        "output",
        help="Output file (use '-' for stdout with --text)",
    )

    args = parser.parse_args()

    # Validate input
    if not Path(args.input_pdf).exists():
        print(f"Error: Input file not found: {args.input_pdf}", file=sys.stderr)
        sys.exit(1)

    if not args.input_pdf.lower().endswith(".pdf"):
        print(f"Error: Input must be a PDF file: {args.input_pdf}", file=sys.stderr)
        sys.exit(1)

    if args.text:
        # Text output mode
        print(f"Extracting structure tree from {args.input_pdf}...", file=sys.stderr)

        with pikepdf.Pdf.open(args.input_pdf) as pdf:
            structure_tree = extract_structure_tree(pdf)
            struct_root_metadata = extract_struct_tree_root_metadata(pdf)
            doc_metadata = extract_metadata(pdf)
            bookmarks = extract_bookmarks(pdf)
            annotations = extract_annotations(pdf)
            article_threads = extract_article_threads(pdf)

        artifacts = extract_artifacts(args.input_pdf)

        text_output = format_structure_tree_text(
            structure_tree,
            struct_root_metadata,
            doc_metadata,
            Path(args.input_pdf).name,
            bookmarks=bookmarks,
            annotations=annotations,
            article_threads=article_threads,
            artifacts=artifacts,
        )

        if args.output == "-":
            print(text_output)
        else:
            Path(args.output).write_text(text_output, encoding="utf-8")
            print(f"Written to {args.output}", file=sys.stderr)
    else:
        # HTML visualization mode
        print(f"Extracting accessibility data from {args.input_pdf}...")
        viz_data = extract_for_visualization(args.input_pdf)

        print("Generating visualization...")
        html = render_viz_html(viz_data, args.input_pdf)

        print(f"Writing to {args.output}...")
        Path(args.output).write_text(html, encoding="utf-8")

        print(f"Done! Open {args.output} in a browser to view.")


if __name__ == "__main__":
    main()
