"""Tool for checking table cell spans in PDF structure tree."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pikepdf
from claude_agent_sdk import tool


def _extract_table_cell_spans(filepath: str) -> list[dict[str, Any]]:
    """Extract ColSpan/RowSpan from all table cells in the structure tree.
    
    Returns a list of tables, each with their cells and span attributes.
    """
    tables: list[dict[str, Any]] = []
    
    with pikepdf.Pdf.open(filepath) as pdf:
        root = pdf.Root
        struct_tree = root.get("/StructTreeRoot")
        
        if not struct_tree:
            return []
        
        def get_cell_text(obj: Any) -> str:
            """Try to extract text content hint from cell."""
            try:
                alt = obj.get("/Alt")
                if alt:
                    return str(alt)
                actual_text = obj.get("/ActualText")
                if actual_text:
                    return str(actual_text)
            except Exception:
                pass
            return ""
        
        def extract_cells_from_table(table_obj: Any) -> dict[str, Any]:
            """Extract all cells from a table with their span attributes."""
            cells: list[dict[str, Any]] = []
            
            def walk_table(obj: Any, row_idx: int = -1) -> None:
                if obj is None or isinstance(obj, int):
                    return
                    
                if isinstance(obj, (pikepdf.Array, list)):
                    for item in obj:
                        walk_table(item, row_idx)
                    return
                
                try:
                    s = obj.get("/S")
                    if not s:
                        k = obj.get("/K")
                        if k:
                            walk_table(k, row_idx)
                        return
                    
                    tag = str(s)
                    
                    if tag == "/TR":
                        # New row
                        nonlocal cells
                        new_row_idx = len([c for c in cells if "row" in c])
                        k = obj.get("/K")
                        if k:
                            # Track cell position within row
                            cell_idx = 0
                            if isinstance(k, (pikepdf.Array, list)):
                                for cell_obj in k:
                                    try:
                                        cell_s = cell_obj.get("/S")
                                        if cell_s and str(cell_s) in ["/TH", "/TD"]:
                                            # Get span attributes
                                            colspan = rowspan = scope = None
                                            attrs = cell_obj.get("/A")
                                            if attrs:
                                                if isinstance(attrs, pikepdf.Dictionary):
                                                    colspan = attrs.get("/ColSpan")
                                                    rowspan = attrs.get("/RowSpan")
                                                    scope = attrs.get("/Scope")
                                                elif isinstance(attrs, pikepdf.Array):
                                                    for a in attrs:
                                                        if isinstance(a, pikepdf.Dictionary):
                                                            if colspan is None:
                                                                colspan = a.get("/ColSpan")
                                                            if rowspan is None:
                                                                rowspan = a.get("/RowSpan")
                                                            if scope is None:
                                                                scope = a.get("/Scope")
                                            
                                            cells.append({
                                                "row": new_row_idx,
                                                "col": cell_idx,
                                                "type": str(cell_s),
                                                "colspan": int(colspan) if colspan else 1,
                                                "rowspan": int(rowspan) if rowspan else 1,
                                                "scope": str(scope) if scope else None,
                                                "text_hint": get_cell_text(cell_obj),
                                            })
                                            cell_idx += 1
                                    except Exception:
                                        cell_idx += 1
                            elif isinstance(k, pikepdf.Dictionary):
                                cell_s = k.get("/S")
                                if cell_s and str(cell_s) in ["/TH", "/TD"]:
                                    cells.append({
                                        "row": new_row_idx,
                                        "col": 0,
                                        "type": str(cell_s),
                                        "colspan": 1,
                                        "rowspan": 1,
                                        "scope": None,
                                        "text_hint": get_cell_text(k),
                                    })
                        return
                    
                    # Recurse for other structure elements
                    k = obj.get("/K")
                    if k:
                        walk_table(k, row_idx)
                        
                except Exception:
                    pass
            
            walk_table(table_obj.get("/K"))
            
            summary = table_obj.get("/Summary")
            return {
                "summary": str(summary) if summary else None,
                "cells": cells,
            }
        
        def find_tables(obj: Any) -> None:
            if obj is None or isinstance(obj, int):
                return
                
            if isinstance(obj, (pikepdf.Array, list)):
                for item in obj:
                    find_tables(item)
                return
            
            try:
                s = obj.get("/S")
                if s and str(s) == "/Table":
                    table_data = extract_cells_from_table(obj)
                    tables.append(table_data)
                else:
                    k = obj.get("/K")
                    if k:
                        find_tables(k)
            except Exception:
                pass
        
        find_tables(struct_tree.get("/K"))
    
    return tables


@tool(
    "get_table_spans",
    "Get the ColSpan and RowSpan values tagged in the PDF structure tree for all table cells. "
    "Use this to verify that visually merged cells have correct span values in the tags. "
    "Compare the returned spans against what you see visually in the PDF.",
    {"pdf_path": str},
)
async def get_table_spans_tool(args: dict[str, Any]) -> dict[str, Any]:
    """Get table cell span information from PDF structure tree.

    Args:
        args: Dictionary with 'pdf_path' key containing the path to the PDF file.

    Returns:
        MCP tool response with table cell span information.
    """
    pdf_path = args["pdf_path"]

    if not Path(pdf_path).exists():
        return {
            "content": [{"type": "text", "text": f"Error: PDF file not found: {pdf_path}"}],
            "is_error": True,
        }

    try:
        tables = _extract_table_cell_spans(pdf_path)
        
        if not tables:
            return {
                "content": [{"type": "text", "text": "No tables found in PDF structure tree."}],
            }
        
        lines = ["Table Cell Spans from Structure Tree:", ""]
        
        for i, table in enumerate(tables):
            lines.append(f"## Table {i + 1}")
            if table["summary"]:
                lines.append(f"Summary: {table['summary']}")
            lines.append("")
            
            # Find cells with spans > 1
            merged_cells = [c for c in table["cells"] if c["colspan"] > 1 or c["rowspan"] > 1]
            
            if merged_cells:
                lines.append("Cells with spans > 1:")
                for cell in merged_cells:
                    lines.append(
                        f"  Row {cell['row']}, Col {cell['col']}: "
                        f"{cell['type']} colspan={cell['colspan']} rowspan={cell['rowspan']}"
                        f"{' text=' + repr(cell['text_hint']) if cell['text_hint'] else ''}"
                    )
            else:
                lines.append("No cells have colspan or rowspan > 1")
                lines.append("(All cells tagged as spanning exactly 1 row and 1 column)")
            
            lines.append("")
            lines.append(f"Total cells: {len(table['cells'])}")
            lines.append("")
        
        return {"content": [{"type": "text", "text": "\n".join(lines)}]}

    except Exception as e:
        return {
            "content": [{"type": "text", "text": f"Error reading PDF structure: {e}"}],
            "is_error": True,
        }
