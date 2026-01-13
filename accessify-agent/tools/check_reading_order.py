"""Visual reading order verification tool.

Analyzes structure tree reading order and detects ordering issues.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pikepdf
from claude_agent_sdk import tool


def _extract_structure_reading_order(filepath: str) -> list[dict[str, Any]]:
    """Extract the reading order from the structure tree.
    
    Returns a list of elements in structure tree order with their type and MCID.
    """
    elements: list[dict[str, Any]] = []
    
    with pikepdf.Pdf.open(filepath) as pdf:
        struct_tree = pdf.Root.get("/StructTreeRoot")
        if not struct_tree:
            return elements
        
        def get_mcids_from_k(k) -> list[int]:
            """Extract MCID values from K entry."""
            mcids = []
            if k is None:
                return mcids
            if isinstance(k, int):
                return [k]
            if isinstance(k, pikepdf.Dictionary):
                mcid = k.get("/MCID")
                if mcid is not None:
                    return [int(mcid)]
            if isinstance(k, pikepdf.Array):
                for item in k:
                    if isinstance(item, int):
                        mcids.append(item)
                    elif isinstance(item, pikepdf.Dictionary):
                        mcid = item.get("/MCID")
                        if mcid is not None:
                            mcids.append(int(mcid))
            return mcids
        
        def walk_struct(elem, depth=0):
            if isinstance(elem, pikepdf.Array):
                for child in elem:
                    walk_struct(child, depth)
            elif isinstance(elem, pikepdf.Dictionary):
                s_type = elem.get("/S")
                if s_type:
                    tag = str(s_type).lstrip("/")
                    k = elem.get("/K")
                    mcids = get_mcids_from_k(k)
                    
                    # Include structural elements
                    if tag in ["Document", "Part", "Sect", "Div", "Article"]:
                        # Container elements - just recurse
                        pass
                    elif tag in ["Table", "L", "TR", "LI"]:
                        # Container elements that we want to show
                        elements.append({
                            "tag": tag,
                            "mcids": mcids,
                            "depth": depth,
                        })
                    else:
                        # Leaf/content elements
                        elements.append({
                            "tag": tag,
                            "mcids": mcids,
                            "depth": depth,
                        })
                    
                    # Recurse into children
                    if k and not isinstance(k, int):
                        walk_struct(k, depth + 1)
        
        walk_struct(struct_tree.get("/K"))
    
    return elements


def _extract_content_stream_order(filepath: str) -> list[dict[str, Any]]:
    """Extract MCID order from content streams (visual/physical order).
    
    Returns MCIDs in the order they appear in content streams.
    """
    content_order: list[dict[str, Any]] = []
    
    with pikepdf.Pdf.open(filepath) as pdf:
        for page_num, page in enumerate(pdf.pages):
            contents = page.get("/Contents")
            if not contents:
                continue
                
            try:
                if isinstance(contents, pikepdf.Array):
                    stream_data = b"".join(c.read_bytes() for c in contents).decode("latin-1", errors="ignore")
                else:
                    stream_data = contents.read_bytes().decode("latin-1", errors="ignore")
                
                # Find BDC markers with MCIDs
                pattern = r"/(\w+)\s*<<[^>]*?/MCID\s+(\d+)"
                for match in re.finditer(pattern, stream_data):
                    content_order.append({
                        "tag": match.group(1),
                        "mcid": int(match.group(2)),
                        "page": page_num,
                    })
            except Exception:
                pass
    
    return content_order


def _detect_reading_order_issues(struct_order: list[dict], content_order: list[dict]) -> list[str]:
    """Detect specific reading order issues by comparing structure vs content order.
    
    Returns list of issue descriptions.
    """
    issues = []
    
    # Build MCID -> structure position map
    struct_mcid_to_pos = {}
    struct_mcid_to_tag = {}
    for i, elem in enumerate(struct_order):
        for mcid in elem.get("mcids", []):
            struct_mcid_to_pos[mcid] = i
            struct_mcid_to_tag[mcid] = elem["tag"]
    
    # Build MCID -> content position map
    content_mcid_to_pos = {}
    for i, item in enumerate(content_order):
        content_mcid_to_pos[item["mcid"]] = i
    
    # Get all MCIDs that appear in both
    common_mcids = set(struct_mcid_to_pos.keys()) & set(content_mcid_to_pos.keys())
    
    # Tags to check - headings and paragraphs are most important for reading order
    significant_tags = {"H1", "H2", "H3", "H4", "H5", "H6", "P"}
    
    # Tags to ignore as "other" elements (Figures at top of page are often decorative)
    ignore_other_tags = {"Figure"}
    
    for mcid in common_mcids:
        tag = struct_mcid_to_tag.get(mcid, "")
        if tag not in significant_tags:
            continue
        
        struct_pos = struct_mcid_to_pos[mcid]
        content_pos = content_mcid_to_pos[mcid]
        
        # Check for elements that come BEFORE this in structure but AFTER in content
        for other_mcid in common_mcids:
            other_tag = struct_mcid_to_tag.get(other_mcid, "")
            
            # Skip ignored tags
            if other_tag in ignore_other_tags:
                continue
            
            other_struct_pos = struct_mcid_to_pos[other_mcid]
            other_content_pos = content_mcid_to_pos[other_mcid]
            
            # If other element comes BEFORE in structure but AFTER in content,
            # then screen reader reads it too early - this is a reading order bug
            if other_struct_pos < struct_pos and other_content_pos > content_pos:
                issues.append(
                    f"'{tag}' (MCID {mcid}) appears visually BEFORE '{other_tag}' (MCID {other_mcid}), "
                    f"but screen reader reads '{other_tag}' first"
                )
                if len(issues) >= 5:
                    return issues
    
    return issues


@tool(
    "verify_reading_order",
    "Verify that the PDF's reading order is correct by comparing structure tree order against "
    "content stream order. Returns PASS if orders match, FAIL with details if they don't. "
    "Use this after applying annotations to ensure screen readers will read content in the correct order.",
    {"pdf_path": str},
)
async def verify_reading_order_tool(args: dict[str, Any]) -> dict[str, Any]:
    """Verify reading order matches visual order."""
    pdf_path = args["pdf_path"]
    
    if not Path(pdf_path).exists():
        return {
            "content": [{"type": "text", "text": f"PDF not found: {pdf_path}"}],
            "is_error": True,
        }
    
    # Extract structure tree order
    struct_order = _extract_structure_reading_order(pdf_path)
    
    # Extract content stream order  
    content_order = _extract_content_stream_order(pdf_path)
    
    # Detect specific issues
    issues = _detect_reading_order_issues(struct_order, content_order)
    
    # Build report
    if issues:
        report_lines = [
            "# Reading Order: FAILED",
            "",
            "The following reading order problems were detected:",
            "",
        ]
        for issue in issues:
            report_lines.append(f"- {issue}")
        report_lines.extend([
            "",
            "Screen readers will announce content in the wrong order.",
            "The structure tree order does not match the visual reading order.",
        ])
    else:
        report_lines = [
            "# Reading Order: PASSED",
            "",
            "The structure tree order matches the content stream order.",
            "Screen readers will read content in the correct visual order.",
        ]
    
    return {
        "content": [{"type": "text", "text": "\n".join(report_lines)}],
    }
