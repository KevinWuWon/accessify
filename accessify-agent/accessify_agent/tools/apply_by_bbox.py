"""Tool for applying accessibility annotations using vision-first bbox approach."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

import pikepdf
from pikepdf import Pdf, Dictionary, Array, Name, String

# Import from accessify_core
import sys
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "accessify-core"))

from accessify_core import (
    extract_words_flat,
    SemanticBbox,
    inject_mcids_by_bbox,
    verify_accessibility,
)


def build_structure_tree_from_bboxes(
    pdf: Pdf,
    all_bboxes: list[SemanticBbox],
    title: str,
    author: str | None,
    lang: str
) -> dict[str, int]:
    """Build a structure tree from semantic bboxes with proper nesting."""
    root = pdf.Root

    # Role map
    role_map = Dictionary({
        "/Document": Name("/Document"),
        "/H1": Name("/H1"),
        "/H2": Name("/H2"),
        "/H3": Name("/H3"),
        "/H4": Name("/H4"),
        "/H5": Name("/H5"),
        "/H6": Name("/H6"),
        "/P": Name("/P"),
        "/L": Name("/L"),
        "/LI": Name("/LI"),
        "/LBody": Name("/LBody"),
        "/Table": Name("/Table"),
        "/TR": Name("/TR"),
        "/TH": Name("/TH"),
        "/TD": Name("/TD"),
        "/Figure": Name("/Figure"),
        "/Link": Name("/Link"),
    })

    # Create document element
    doc_elem = Dictionary({
        "/Type": Name("/StructElem"),
        "/S": Name("/Document"),
        "/K": Array([]),
    })
    doc_elem_ref = pdf.make_indirect(doc_elem)

    def create_struct_elem(bbox: SemanticBbox, parent_ref: Any) -> Any:
        """Create a structure element for a bbox, using bbox.page for /Pg."""
        struct_elem = Dictionary({
            "/Type": Name("/StructElem"),
            "/S": Name(f"/{bbox.role}"),
            "/P": parent_ref,
            "/Pg": pdf.pages[bbox.page].obj,
        })

        # Add MCID reference if assigned
        if bbox.mcid is not None:
            struct_elem["/K"] = Dictionary({
                "/Type": Name("/MCR"),
                "/Pg": pdf.pages[bbox.page].obj,
                "/MCID": bbox.mcid,
            })

        # Add alt text for figures
        if bbox.alt:
            struct_elem["/Alt"] = String(bbox.alt)

        # Add table header attributes
        if bbox.role == "TH":
            scope_value = "/Row" if bbox.scope == "Row" else "/Column"
            attrs = Dictionary({
                "/O": Name("/Table"),
                "/Scope": Name(scope_value),
            })
            if bbox.colspan > 1:
                attrs["/ColSpan"] = bbox.colspan
            if bbox.rowspan > 1:
                attrs["/RowSpan"] = bbox.rowspan
            struct_elem["/A"] = attrs

        # Add list numbering
        if bbox.role == "L":
            attrs = Dictionary({
                "/O": Name("/List"),
                "/ListNumbering": Name("/Disc"),
            })
            struct_elem["/A"] = attrs

        return pdf.make_indirect(struct_elem)

    def process_bbox_tree(bbox: SemanticBbox, parent_ref: Any) -> Any:
        """Recursively process a bbox and its children."""
        struct_ref = create_struct_elem(bbox, parent_ref)

        if bbox.children:
            child_refs = []

            # Special handling for tables - group by rows
            if bbox.role == "Table":
                # Group cells by row
                rows: dict[int, list[SemanticBbox]] = {}
                for child in bbox.children:
                    row_num = child.row if child.row is not None else 0
                    if row_num not in rows:
                        rows[row_num] = []
                    rows[row_num].append(child)

                # Create TR for each row
                tr_refs = []
                for row_num in sorted(rows.keys()):
                    tr_elem = Dictionary({
                        "/Type": Name("/StructElem"),
                        "/S": Name("/TR"),
                        "/P": struct_ref,
                    })
                    tr_ref = pdf.make_indirect(tr_elem)

                    cell_refs = []
                    for cell_bbox in sorted(rows[row_num], key=lambda c: c.col or 0):
                        cell_ref = create_struct_elem(cell_bbox, tr_ref)
                        cell_refs.append(cell_ref)

                    if cell_refs:
                        tr_elem["/K"] = Array(cell_refs)
                        tr_refs.append(tr_ref)

                if tr_refs:
                    existing_k = struct_ref.get("/K")
                    if existing_k:
                        # Merge existing MCR with TR children
                        struct_ref["/K"] = Array([existing_k] + tr_refs)
                    else:
                        struct_ref["/K"] = Array(tr_refs)

            # Special handling for lists
            elif bbox.role == "L":
                for child in bbox.children:
                    li_ref = create_struct_elem(child, struct_ref)

                    # Wrap content in LBody
                    if child.mcid is not None:
                        lbody = Dictionary({
                            "/Type": Name("/StructElem"),
                            "/S": Name("/LBody"),
                            "/P": li_ref,
                            "/K": li_ref["/K"],
                            "/Pg": pdf.pages[child.page].obj,
                        })
                        lbody_ref = pdf.make_indirect(lbody)
                        li_ref["/K"] = lbody_ref

                    child_refs.append(li_ref)

                if child_refs:
                    struct_ref["/K"] = Array(child_refs)

            else:
                # Regular children
                for child in bbox.children:
                    child_ref = process_bbox_tree(child, struct_ref)
                    child_refs.append(child_ref)

                if child_refs:
                    existing_k = struct_ref.get("/K")
                    if existing_k:
                        struct_ref["/K"] = Array([existing_k] + child_refs)
                    else:
                        struct_ref["/K"] = Array(child_refs)

        return struct_ref

    # Process all top-level bboxes
    struct_refs = []
    for bbox in all_bboxes:
        struct_ref = process_bbox_tree(bbox, doc_elem_ref)
        struct_refs.append(struct_ref)

    doc_elem["/K"] = Array(struct_refs)

    # Collect all bboxes with MCIDs for parent tree
    def collect_all_bboxes(bboxes: list[SemanticBbox]) -> list[SemanticBbox]:
        result = []
        for bbox in bboxes:
            if bbox.mcid is not None:
                result.append(bbox)
            if bbox.children:
                result.extend(collect_all_bboxes(bbox.children))
        return result

    all_with_mcids = collect_all_bboxes(all_bboxes)

    # Group bboxes by page for parent tree
    bboxes_by_page: dict[int, list[SemanticBbox]] = {}
    for bbox in all_with_mcids:
        if bbox.page not in bboxes_by_page:
            bboxes_by_page[bbox.page] = []
        bboxes_by_page[bbox.page].append(bbox)

    # Build parent tree with entries for each page
    parent_tree_nums = Array([])
    for page_idx in sorted(bboxes_by_page.keys()):
        page_bboxes = sorted(bboxes_by_page[page_idx], key=lambda b: b.mcid or 0)
        # For now, just use doc_elem_ref for all entries (simplified)
        page_struct_refs = Array([doc_elem_ref] * len(page_bboxes))
        parent_tree_nums.append(page_idx)
        parent_tree_nums.append(page_struct_refs)

    parent_tree = Dictionary({"/Nums": parent_tree_nums})

    # Create StructTreeRoot
    struct_tree_root = Dictionary({
        "/Type": Name("/StructTreeRoot"),
        "/K": doc_elem_ref,
        "/RoleMap": role_map,
        "/ParentTree": pdf.make_indirect(parent_tree),
    })

    root["/StructTreeRoot"] = pdf.make_indirect(struct_tree_root)

    # Add metadata
    root["/Lang"] = lang
    if "/MarkInfo" not in root:
        root["/MarkInfo"] = Dictionary()
    root["/MarkInfo"]["/Marked"] = True

    if "/ViewerPreferences" not in root:
        root["/ViewerPreferences"] = Dictionary()
    root["/ViewerPreferences"]["/DisplayDocTitle"] = True

    pdf.docinfo["/Title"] = title
    if author:
        pdf.docinfo["/Author"] = author

    # Set tab order on all pages
    for page in pdf.pages:
        page["/Tabs"] = Name("/S")

    return {"elements": len(all_with_mcids)}


def parse_semantic_bboxes(bboxes_json: list[dict]) -> list[SemanticBbox]:
    """Parse JSON bbox definitions into SemanticBbox objects."""
    result = []

    for item in bboxes_json:
        # Get page index from JSON (default to 0 for backwards compatibility)
        page_idx = item.get("page", 0)

        children = None
        if "children" in item:
            children = parse_semantic_bboxes(item["children"])
            # Inherit page from parent for children that don't specify their own
            for child in children:
                if child.page == 0 and "page" not in item.get("children", [{}])[0]:
                    child.page = page_idx
        elif "rows" in item:
            # Table with row-based format
            children = []
            for row_idx, row in enumerate(item["rows"]):
                for col_idx, cell in enumerate(row.get("cells", [])):
                    cell_bbox = SemanticBbox(
                        role=cell.get("role", "TD"),
                        bbox=cell.get("bbox", [0, 0, 100, 20]),
                        text=cell.get("text"),
                        row=row_idx,
                        col=col_idx,
                        scope=cell.get("scope"),
                        colspan=cell.get("colspan", 1),
                        rowspan=cell.get("rowspan", 1),
                        page=page_idx,  # Inherit page from parent table
                    )
                    children.append(cell_bbox)

        bbox = SemanticBbox(
            role=item.get("role", "P"),
            bbox=item.get("bbox", [0, 0, 100, 20]),
            text=item.get("text"),
            children=children,
            alt=item.get("alt"),
            uri=item.get("uri"),
            page=page_idx,
        )
        result.append(bbox)

    return result


@tool(
    "apply_annotations_by_bbox",
    "Apply accessibility annotations using vision-first bbox approach. Takes semantic bboxes "
    "(elements with bounding boxes) and creates an accessible PDF by matching bboxes to content "
    "stream operators. This approach wraps ALL operators within each bbox, matching how "
    "ground-truth accessible PDFs work.",
    {
        "pdf_path": str,
        "bboxes_json": str,
        "output_path": str,
        "title": str,
        "author": str,
        "lang": str,
    },
)
async def apply_annotations_by_bbox(args: dict[str, Any]) -> dict[str, Any]:
    """Apply accessibility annotations using vision-first bbox approach.

    Args:
        args: Dictionary with:
            - pdf_path: Path to the input PDF
            - bboxes_json: JSON string with semantic bboxes (role, bbox, text, children)
            - output_path: Path for the output accessible PDF
            - title: Document title
            - author: Document author (optional)
            - lang: Document language (e.g., "en-US")

    Returns:
        MCP tool response with result summary and verification status.
    """
    pdf_path = args["pdf_path"]
    bboxes_json_str = args["bboxes_json"]
    output_path = args["output_path"]
    title = args["title"]
    author = args.get("author")
    lang = args.get("lang", "en-US")

    if not Path(pdf_path).exists():
        return {
            "content": [{"type": "text", "text": f"Error: PDF file not found: {pdf_path}"}],
            "is_error": True,
        }

    try:
        # Parse bboxes JSON
        bboxes_data = json.loads(bboxes_json_str)
        if isinstance(bboxes_data, dict) and "elements" in bboxes_data:
            bboxes_list = bboxes_data["elements"]
        else:
            bboxes_list = bboxes_data

        semantic_bboxes = parse_semantic_bboxes(bboxes_list)

        # Extract flat words
        pages = extract_words_flat(pdf_path)

        # Apply annotations
        with Pdf.open(pdf_path) as pdf:
            total_mcids = 0

            # Helper to collect all bboxes including nested children
            def collect_bboxes_for_page(bboxes: list[SemanticBbox], target_page: int) -> list[SemanticBbox]:
                """Collect bboxes for a specific page (including nested children)."""
                result = []
                for bbox in bboxes:
                    if bbox.page == target_page:
                        result.append(bbox)
                    # Recursively collect from children regardless of parent's page
                    if bbox.children:
                        result.extend(collect_bboxes_for_page(bbox.children, target_page))
                return result

            # Process each page
            for page_idx, page_words in enumerate(pages):
                # Filter bboxes for this page
                page_bboxes = collect_bboxes_for_page(semantic_bboxes, page_idx)

                if page_bboxes:
                    mcid_map = inject_mcids_by_bbox(
                        pdf, page_idx, page_bboxes, page_words.words
                    )
                    total_mcids += len(mcid_map)

            # Build structure tree
            build_structure_tree_from_bboxes(pdf, semantic_bboxes, title, author, lang)

            # Save
            pdf.save(output_path)

        # Verify the output
        verification = verify_accessibility(output_path)

        # Count roles
        role_counts: dict[str, int] = {}
        def count_roles(bboxes: list[SemanticBbox]) -> None:
            for bbox in bboxes:
                role_counts[bbox.role] = role_counts.get(bbox.role, 0) + 1
                if bbox.children:
                    count_roles(bbox.children)
        count_roles(semantic_bboxes)

        # Build response
        response_text = f"""Accessibility Applied Successfully (Vision-First)!

Output: {output_path}

Results:
- Title: {title}
- Author: {author or '(not set)'}
- Language: {lang}
- Semantic bboxes processed: {len(semantic_bboxes)}
- MCIDs created: {total_mcids}
- Role counts: {json.dumps(role_counts)}

Verification:
- Marked: {'PASS' if verification['marked'] else 'FAIL'}
- Structure Tree: {'PASS' if verification['struct_tree'] else 'FAIL'}
- Has MCIDs: {'PASS' if verification['has_mcids'] else 'FAIL'}
- Nested Lists: {'PASS' if verification['has_nested_lists'] else 'FAIL'}
- Table Structure: {'PASS' if verification['has_table_structure'] else 'FAIL'}
- Alt Text: {'PASS' if verification['has_alt_text'] else 'FAIL'}
- Language: {verification['lang'] or 'Missing'}
- Title: {verification['title'] or 'Missing'}
- Tag counts: {json.dumps(verification['tag_counts'])}
"""

        return {"content": [{"type": "text", "text": response_text}]}

    except json.JSONDecodeError as e:
        return {
            "content": [{"type": "text", "text": f"Error parsing JSON: {e}"}],
            "is_error": True,
        }
    except Exception as e:
        import traceback
        return {
            "content": [{"type": "text", "text": f"Error applying accessibility: {e}\n{traceback.format_exc()}"}],
            "is_error": True,
        }
