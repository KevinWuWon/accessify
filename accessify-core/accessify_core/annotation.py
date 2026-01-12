"""
Apply accessibility annotations to a PDF with full MCID linking and proper nesting.

Takes an annotations JSON file and applies:
- Marked content operators (BDC/EMC) with MCIDs in content streams
- StructTreeRoot with PROPERLY NESTED structure elements (L->LI->LBody, Table->TR->TH/TD)
- Link annotations for Link elements with URIs (creates clickable hyperlinks)
- Bookmarks/Outlines from heading elements
- Metadata (title, author, language)
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import List, Dict, Optional, Tuple, Any
import pikepdf
from pikepdf import (
    Pdf,
    Dictionary,
    Array,
    Name,
    String,
    Operator,
    parse_content_stream,
    unparse_content_stream,
    ContentStreamInstruction,
)


@dataclass
class AnnotatedElement:
    """An element with its assigned semantic role."""
    id: str
    role: str
    page: int
    bbox: List[float]
    text: str
    mcid: Optional[int] = None
    parent: Optional[str] = None
    children: Optional[List[str]] = None
    alt: Optional[str] = None  # For figures
    uri: Optional[str] = None  # For links
    summary: Optional[str] = None  # For tables
    text_ref: Optional[str] = None  # For links: reference to the text element
    # Table cell info
    row: Optional[int] = None
    col: Optional[int] = None
    is_header: bool = False
    # Link annotation reference (set during processing)
    link_annot_ref: Optional[Any] = None


def load_annotations(annotations_path: str, elements_path: Optional[str] = None) -> Tuple[Dict, List[AnnotatedElement]]:
    """
    Load annotations and merge with element data.
    """
    with open(annotations_path, 'r', encoding='utf-8') as f:
        annotations = json.load(f)

    # Build element lookup if we have elements file
    elements_lookup: Dict[str, Dict] = {}
    images_lookup: Dict[str, Dict] = {}
    links_lookup: Dict[str, Dict] = {}
    tables_lookup: Dict[str, Dict] = {}

    if elements_path and Path(elements_path).exists():
        with open(elements_path, 'r', encoding='utf-8') as f:
            elements_data = json.load(f)

        for page in elements_data.get('pages', []):
            page_num = page['page']

            # Regular text elements
            for elem in page.get('elements', []):
                elements_lookup[elem['id']] = {
                    'page': page_num,
                    'bbox': elem['bbox'],
                    'text': elem['text'],
                }

            # Images
            for img in page.get('images', []):
                images_lookup[img['id']] = {
                    'page': page_num,
                    'bbox': img.get('bbox', [0, 0, 100, 100]),
                    'text': '',
                }

            # Links
            for link in page.get('links', []):
                links_lookup[link['id']] = {
                    'page': page_num,
                    'bbox': link.get('bbox', [0, 0, 100, 20]),
                    'text': link.get('text', ''),
                    'uri': link.get('uri', ''),
                }

            # Tables and cells
            for table in page.get('tables', []):
                tables_lookup[table['id']] = {
                    'page': page_num,
                    'bbox': table['bbox'],
                    'text': '',
                    'rows': table.get('rows', 0),
                    'cols': table.get('cols', 0),
                }
                # Table cells
                for cell in table.get('cells', []):
                    cell_id = cell['id']
                    tables_lookup[cell_id] = {
                        'page': page_num,
                        'bbox': table['bbox'],  # Use table bbox for cells
                        'text': cell.get('text', ''),
                        'row': cell.get('row'),
                        'col': cell.get('col'),
                        'is_header': cell.get('is_header', False),
                    }

    # Merge all lookups
    all_lookup = {**elements_lookup, **images_lookup, **links_lookup, **tables_lookup}

    # Process structure annotations
    annotated = []
    for item in annotations.get('structure', []):
        elem_id = item['id']
        role = item.get('role', 'P')

        if role == 'skip':
            continue

        # Get element details
        if elem_id in all_lookup:
            details = all_lookup[elem_id]
            page = details['page']
            bbox = details['bbox']
            text = details['text']
            row = details.get('row')
            col = details.get('col')
            is_header = details.get('is_header', False)
            uri = details.get('uri')
        else:
            # Parse page from ID
            try:
                page = int(elem_id.split('_')[0][1:])
            except:
                page = 0
            bbox = item.get('bbox', [0, 0, 100, 20])
            text = item.get('text', '')
            row = None
            col = None
            is_header = False
            uri = None

        # Handle text_ref for Link elements
        text_ref = item.get('text_ref')
        if text_ref and text_ref in all_lookup:
            # Get bbox and page from referenced text element
            ref_details = all_lookup[text_ref]
            if item.get('bbox'):
                bbox = item['bbox']
            else:
                bbox = ref_details['bbox']
            page = ref_details['page']
            text = ref_details.get('text', '')

        annotated.append(AnnotatedElement(
            id=elem_id,
            role=role,
            page=page,
            bbox=bbox,
            text=text,
            parent=item.get('parent'),
            children=item.get('children'),
            alt=item.get('alt'),
            uri=uri or item.get('uri'),
            summary=item.get('summary'),
            text_ref=text_ref,
            row=row,
            col=col,
            is_header=is_header,
        ))

    return annotations, annotated


def inject_mcids_into_page(pdf: Pdf, page_idx: int, elements: List[AnnotatedElement], element_order: List[str]) -> Dict[str, int]:
    """
    Inject BDC/EMC marked content operators into a page's content stream.
    """
    page = pdf.pages[page_idx]
    instructions = list(parse_content_stream(page))

    # Get all text instruction indices
    text_show_ops = {
        Operator('Tj'),
        Operator('TJ'),
        Operator("'"),
        Operator('"'),
    }

    text_indices = []
    for i, instruction in enumerate(instructions):
        if instruction.operator in text_show_ops:
            text_indices.append(i)

    # Track MCIDs
    mcid_map: Dict[str, int] = {}
    current_mcid = 0

    # Build element lookup
    element_lookup = {e.id: e for e in elements if e.page == page_idx}

    # Process elements in order
    insertions = []
    page_element_order = [eid for eid in element_order if eid in element_lookup]

    for elem_idx, elem_id in enumerate(page_element_order):
        element = element_lookup[elem_id]

        # Find corresponding text instruction
        instr_idx = None
        if elem_idx < len(text_indices):
            instr_idx = text_indices[elem_idx]

        if instr_idx is not None:
            # Create BDC instruction
            role_name = Name(f"/{element.role}")
            bdc_dict = Dictionary({"/MCID": current_mcid})
            bdc_instruction = ContentStreamInstruction(
                [role_name, bdc_dict],
                Operator("BDC")
            )

            emc_instruction = ContentStreamInstruction([], Operator("EMC"))

            insertions.append((instr_idx, 'before', bdc_instruction))
            insertions.append((instr_idx, 'after', emc_instruction))

            mcid_map[element.id] = current_mcid
            element.mcid = current_mcid
            current_mcid += 1

    # Track which text indices are tagged
    tagged_text_indices = set()
    for instr_idx, _, _ in insertions:
        tagged_text_indices.add(instr_idx)

    # Tag remaining text operators as Artifacts
    artifact_bdc = ContentStreamInstruction(
        [Name("/Artifact"), Dictionary()],
        Operator("BDC")
    )
    artifact_emc = ContentStreamInstruction([], Operator("EMC"))

    for text_idx in text_indices:
        if text_idx not in tagged_text_indices:
            insertions.append((text_idx, 'before', artifact_bdc))
            insertions.append((text_idx, 'after', artifact_emc))

    # Apply insertions in reverse order of index
    # For the same index, process 'after' first, then 'before'
    # This ensures: BDC inserted before text op, EMC inserted after
    insertions.sort(key=lambda x: (x[0], 1 if x[1] == 'after' else 0), reverse=True)

    for idx, position, instruction in insertions:
        if position == 'before':
            instructions.insert(idx, instruction)
        else:
            instructions.insert(idx + 1, instruction)

    # Write back
    new_stream = unparse_content_stream(instructions)
    page.Contents = pdf.make_stream(new_stream)

    return mcid_map


def create_link_annotations(pdf: Pdf, elements: List[AnnotatedElement]) -> Dict[str, Any]:
    """
    Create PDF link annotations for Link elements that have URIs.

    Returns a dict mapping element id to the link annotation reference.
    """
    link_annot_refs: Dict[str, Any] = {}

    # Group link elements by page
    links_by_page: Dict[int, List[AnnotatedElement]] = {}
    for elem in elements:
        if elem.role == "Link" and elem.uri and elem.bbox:
            if elem.page not in links_by_page:
                links_by_page[elem.page] = []
            links_by_page[elem.page].append(elem)

    for page_idx, link_elements in links_by_page.items():
        page = pdf.pages[page_idx]
        page_height = float(page.MediaBox[3])

        # Get existing annotations or create new array
        if "/Annots" in page:
            annots = list(page["/Annots"])
        else:
            annots = []

        for elem in link_elements:
            # Convert bbox from top-left origin to PDF bottom-left origin
            # bbox is [x0, top, x1, bottom] where top/bottom are from page top
            x0, top, x1, bottom = elem.bbox

            # PDF rect is [x0, y0, x1, y1] where y is from bottom
            rect = [
                float(x0),
                page_height - float(bottom),  # y0 (bottom of rect)
                float(x1),
                page_height - float(top),     # y1 (top of rect)
            ]

            # Create URI action
            action = Dictionary({
                "/Type": Name("/Action"),
                "/S": Name("/URI"),
                "/URI": String(elem.uri),
            })

            # Create link annotation
            link_annot = Dictionary({
                "/Type": Name("/Annot"),
                "/Subtype": Name("/Link"),
                "/Rect": Array([float(r) for r in rect]),
                "/Border": Array([0, 0, 0]),  # No visible border
                "/A": action,
                "/F": 4,  # Print flag
            })

            # Make indirect and add to page
            link_annot_ref = pdf.make_indirect(link_annot)
            annots.append(link_annot_ref)

            # Store reference for structure tree
            link_annot_refs[elem.id] = link_annot_ref
            elem.link_annot_ref = link_annot_ref

        # Update page annotations
        page["/Annots"] = Array(annots)

    return link_annot_refs


def build_structure_tree(pdf: Pdf, elements: List[AnnotatedElement]) -> None:
    """
    Build StructTreeRoot with PROPERLY NESTED structure elements.

    Key improvements:
    - Lists: L -> LI -> LBody (proper nesting)
    - Tables: Table -> TR -> TH/TD (proper nesting)
    - Figures: Include alt text
    - Links: Include OBJR for link annotations
    """
    root = pdf.Root

    # Role map for standard structure types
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
        "/Lbl": Name("/Lbl"),
        "/Table": Name("/Table"),
        "/TR": Name("/TR"),
        "/TH": Name("/TH"),
        "/TD": Name("/TD"),
        "/Figure": Name("/Figure"),
        "/Caption": Name("/Caption"),
        "/Link": Name("/Link"),
        "/Span": Name("/Span"),
    })

    # Create document structure element
    doc_elem = Dictionary({
        "/Type": Name("/StructElem"),
        "/S": Name("/Document"),
        "/K": Array([]),
    })
    doc_elem_ref = pdf.make_indirect(doc_elem)

    # Build parent-child relationships
    parent_map: Dict[str, str] = {}  # id -> parent_id
    children_map: Dict[str, List[str]] = {}  # id -> [child_ids]

    for elem in elements:
        if elem.parent:
            parent_map[elem.id] = elem.parent
        if elem.children:
            children_map[elem.id] = elem.children

    # Find root elements (no parent specified)
    root_element_ids = set()
    for elem in elements:
        if elem.id not in parent_map:
            root_element_ids.add(elem.id)

    # Create structure elements
    struct_elem_refs: Dict[str, Any] = {}  # id -> struct_elem reference

    def create_struct_elem(elem: AnnotatedElement, parent_ref: Any) -> Any:
        """Create a structure element with proper content."""
        struct_elem = Dictionary({
            "/Type": Name("/StructElem"),
            "/S": Name(f"/{elem.role}"),
            "/P": parent_ref,
        })

        # Add page reference
        struct_elem["/Pg"] = pdf.pages[elem.page].obj

        # Handle Link elements with OBJR (Object Reference to link annotation)
        if elem.role == "Link" and elem.link_annot_ref is not None:
            # Create OBJR (Object Reference) pointing to the link annotation
            objr = Dictionary({
                "/Type": Name("/OBJR"),
                "/Pg": pdf.pages[elem.page].obj,
                "/Obj": elem.link_annot_ref,
            })
            struct_elem["/K"] = objr

            # Set the StructParent on the annotation to enable reverse lookup
            if "/StructParent" not in elem.link_annot_ref:
                # We'll set StructParent after we know the struct elem index
                pass
        elif elem.mcid is not None:
            # Create marked content reference for non-link elements
            mcr = Dictionary({
                "/Type": Name("/MCR"),
                "/Pg": pdf.pages[elem.page].obj,
                "/MCID": elem.mcid,
            })
            struct_elem["/K"] = mcr

        # Add alt text for figures
        if elem.role == "Figure" and elem.alt:
            struct_elem["/Alt"] = String(elem.alt)

        # Add alt text for links (use link text as alt)
        if elem.role == "Link":
            alt_text = elem.text or elem.uri or "Link"
            struct_elem["/Alt"] = String(alt_text)

        # Add summary for tables
        if elem.role == "Table" and elem.summary:
            struct_elem["/Summary"] = String(elem.summary)

        return pdf.make_indirect(struct_elem)

    def build_nested_structure(elem_id: str, parent_ref: Any) -> Optional[Any]:
        """Recursively build nested structure elements."""
        elem = next((e for e in elements if e.id == elem_id), None)
        if not elem:
            return None

        struct_ref = create_struct_elem(elem, parent_ref)
        struct_elem_refs[elem_id] = struct_ref

        # Handle children
        child_ids = children_map.get(elem_id, [])
        if child_ids:
            # Special handling for Table elements: auto-generate TR wrappers
            if elem.role == "Table":
                # Group children by row number
                rows: Dict[int, List[str]] = {}
                other_children: List[str] = []  # Children that aren't TH/TD cells

                def parse_row_col_from_id(cell_id: str) -> Tuple[Optional[int], Optional[int]]:
                    """Parse row/col from cell ID like 'p0_table0_r1c2'."""
                    import re
                    match = re.search(r'_r(\d+)c(\d+)$', cell_id)
                    if match:
                        return int(match.group(1)), int(match.group(2))
                    return None, None

                for child_id in child_ids:
                    child_elem = next((e for e in elements if e.id == child_id), None)
                    if child_elem and child_elem.role in ("TH", "TD"):
                        # Try to get row from element, fallback to parsing from ID
                        row_num = child_elem.row
                        col_num = child_elem.col
                        if row_num is None:
                            row_num, col_num = parse_row_col_from_id(child_id)
                            if row_num is not None:
                                child_elem.row = row_num
                                child_elem.col = col_num
                        if row_num is not None:
                            if row_num not in rows:
                                rows[row_num] = []
                            rows[row_num].append(child_id)
                        else:
                            other_children.append(child_id)
                    else:
                        other_children.append(child_id)

                if rows:
                    # Determine max columns for regularity
                    max_cols = 0
                    for row_num, row_cells in rows.items():
                        col_count = 0
                        for cid in row_cells:
                            cell_elem = next((e for e in elements if e.id == cid), None)
                            if cell_elem and cell_elem.col is not None:
                                col_count = max(col_count, cell_elem.col + 1)
                            else:
                                col_count += 1
                        max_cols = max(max_cols, col_count)

                    # Create TR for each row
                    tr_refs = []
                    for row_num in sorted(rows.keys()):
                        tr_elem = Dictionary({
                            "/Type": Name("/StructElem"),
                            "/S": Name("/TR"),
                            "/P": struct_ref,
                        })
                        tr_ref = pdf.make_indirect(tr_elem)

                        # Build cell refs for this row, sorted by column
                        row_cells = rows[row_num]
                        row_cells_sorted = sorted(row_cells, key=lambda cid: (
                            next((e.col for e in elements if e.id == cid), 0) or 0
                        ))

                        cell_refs = []
                        cols_present = set()
                        for cell_id in row_cells_sorted:
                            cell_ref = build_nested_structure(cell_id, tr_ref)
                            if cell_ref:
                                cell_refs.append(cell_ref)
                                cell_elem = next((e for e in elements if e.id == cell_id), None)
                                if cell_elem and cell_elem.col is not None:
                                    cols_present.add(cell_elem.col)

                        # Pad row with empty TD cells for regularity if needed
                        while len(cell_refs) < max_cols:
                            empty_td = Dictionary({
                                "/Type": Name("/StructElem"),
                                "/S": Name("/TD"),
                                "/P": tr_ref,
                            })
                            cell_refs.append(pdf.make_indirect(empty_td))

                        if cell_refs:
                            tr_elem["/K"] = Array(cell_refs)
                            tr_refs.append(tr_ref)

                    # Add any non-cell children (e.g., Caption)
                    for other_id in other_children:
                        other_ref = build_nested_structure(other_id, struct_ref)
                        if other_ref:
                            tr_refs.append(other_ref)

                    struct_ref["/K"] = Array(tr_refs)
                else:
                    # No cells with row info, fall back to normal child handling
                    child_refs = []
                    for child_id in child_ids:
                        child_ref = build_nested_structure(child_id, struct_ref)
                        if child_ref:
                            child_refs.append(child_ref)
                    if child_refs:
                        struct_ref["/K"] = Array(child_refs)
            else:
                child_refs = []
                for child_id in child_ids:
                    child_ref = build_nested_structure(child_id, struct_ref)
                    if child_ref:
                        child_refs.append(child_ref)

                if child_refs:
                    # For list items, wrap content in LBody if not already
                    if elem.role == "LI":
                        # Check if children are already LBody
                        has_lbody = any(
                            (child_e := next((e for e in elements if e.id == cid), None)) is not None and
                            child_e.role == "LBody"
                            for cid in child_ids
                        )
                        if not has_lbody and elem.mcid is not None:
                            # Create implicit LBody wrapper
                            lbody = Dictionary({
                                "/Type": Name("/StructElem"),
                                "/S": Name("/LBody"),
                                "/P": struct_ref,
                                "/K": struct_ref["/K"],  # Move MCR to LBody
                                "/Pg": pdf.pages[elem.page].obj,
                            })
                            lbody_ref = pdf.make_indirect(lbody)
                            struct_ref["/K"] = Array([lbody_ref] + child_refs)
                        else:
                            struct_ref["/K"] = Array(child_refs)
                    else:
                        # Combine MCID and children
                        if elem.mcid is not None:
                            existing_k = struct_ref["/K"]
                            struct_ref["/K"] = Array([existing_k] + child_refs)
                        else:
                            struct_ref["/K"] = Array(child_refs)
        elif elem.role == "LI" and elem.mcid is not None:
            # Single LI with content: wrap in LBody
            lbody = Dictionary({
                "/Type": Name("/StructElem"),
                "/S": Name("/LBody"),
                "/P": struct_ref,
                "/K": struct_ref["/K"],  # Move MCR to LBody
                "/Pg": pdf.pages[elem.page].obj,
            })
            lbody_ref = pdf.make_indirect(lbody)
            struct_ref["/K"] = lbody_ref

        return struct_ref

    # Build structure for root elements
    top_level_refs = []

    # First, handle explicit parent-child relationships
    processed_ids: set = set()

    for elem in elements:
        if elem.id in root_element_ids and elem.id not in processed_ids:
            ref = build_nested_structure(elem.id, doc_elem_ref)
            if ref:
                top_level_refs.append(ref)
                processed_ids.add(elem.id)
                # Mark children as processed
                def mark_children_processed(eid: str) -> None:
                    for cid in children_map.get(eid, []):
                        processed_ids.add(cid)
                        mark_children_processed(cid)
                mark_children_processed(elem.id)

    # Handle remaining elements (those not in explicit hierarchy)
    for elem in elements:
        if elem.id not in processed_ids and elem.mcid is not None:
            ref = create_struct_elem(elem, doc_elem_ref)
            struct_elem_refs[elem.id] = ref

            # Auto-wrap LI in LBody
            if elem.role == "LI":
                lbody = Dictionary({
                    "/Type": Name("/StructElem"),
                    "/S": Name("/LBody"),
                    "/P": ref,
                    "/K": ref["/K"],
                    "/Pg": pdf.pages[elem.page].obj,
                })
                lbody_ref = pdf.make_indirect(lbody)
                ref["/K"] = lbody_ref

            top_level_refs.append(ref)
            processed_ids.add(elem.id)

    # Set document children
    doc_elem["/K"] = Array(top_level_refs)

    # Build ParentTree for reverse MCID and annotation lookup
    elements_by_page: Dict[int, List[AnnotatedElement]] = {}
    for elem in elements:
        if elem.mcid is not None:
            if elem.page not in elements_by_page:
                elements_by_page[elem.page] = []
            elements_by_page[elem.page].append(elem)

    parent_tree_nums = Array([])
    for page_idx in sorted(elements_by_page.keys()):
        page_elems = sorted(elements_by_page[page_idx], key=lambda e: e.mcid)  # type: ignore

        page_struct_refs = Array([])
        for elem in page_elems:
            if elem.id in struct_elem_refs:
                page_struct_refs.append(struct_elem_refs[elem.id])

        parent_tree_nums.append(page_idx)
        parent_tree_nums.append(page_struct_refs)

    # Add StructParent entries for link annotations
    # StructParent values start after the highest page index
    struct_parent_counter = max(elements_by_page.keys()) + 1 if elements_by_page else 0
    for elem in elements:
        if elem.role == "Link" and elem.link_annot_ref is not None and elem.id in struct_elem_refs:
            # Set StructParent on the annotation
            elem.link_annot_ref["/StructParent"] = struct_parent_counter
            # Add mapping from StructParent to structure element
            parent_tree_nums.append(struct_parent_counter)
            parent_tree_nums.append(struct_elem_refs[elem.id])
            struct_parent_counter += 1

    parent_tree = Dictionary({
        "/Nums": parent_tree_nums,
    })

    # Create StructTreeRoot
    struct_tree_root = Dictionary({
        "/Type": Name("/StructTreeRoot"),
        "/K": doc_elem_ref,
        "/RoleMap": role_map,
        "/ParentTree": pdf.make_indirect(parent_tree),
    })

    root["/StructTreeRoot"] = pdf.make_indirect(struct_tree_root)


def add_bookmarks(pdf: Pdf, elements: List[AnnotatedElement]) -> int:
    """
    Add bookmarks/outlines for heading elements with proper hierarchy.
    """
    headings = [e for e in elements if e.role in ('H1', 'H2', 'H3', 'H4', 'H5', 'H6') and e.mcid is not None]

    if not headings:
        return 0

    root = pdf.Root

    # Create outline dictionary
    outlines = Dictionary({
        "/Type": Name("/Outlines"),
    })

    # Get page heights
    page_heights: Dict[int, float] = {}
    for page_idx, page in enumerate(pdf.pages):
        page_heights[page_idx] = float(page.MediaBox[3])

    # Create bookmark items with hierarchy
    bookmark_objects = []

    for heading in headings:
        page_height = page_heights.get(heading.page, 792)
        y_from_bottom = page_height - heading.bbox[1]

        page_ref = pdf.pages[heading.page].obj
        dest = Array([page_ref, Name("/XYZ"), 0, y_from_bottom + 10, 0])

        # Determine indent level from heading level
        level = int(heading.role[1]) if heading.role[1].isdigit() else 1

        bookmark = pdf.make_indirect(Dictionary({
            "/Title": String(heading.text[:80]),
            "/Parent": outlines,
            "/Dest": dest,
            "/Count": 0,
        }))
        bookmark_objects.append((bookmark, level))

    if bookmark_objects:
        outlines["/First"] = bookmark_objects[0][0]
        outlines["/Last"] = bookmark_objects[-1][0]
        outlines["/Count"] = len(bookmark_objects)

        # Link bookmarks sequentially (flat structure for simplicity)
        for i, (bookmark, level) in enumerate(bookmark_objects):
            if i > 0:
                bookmark["/Prev"] = bookmark_objects[i - 1][0]
            if i < len(bookmark_objects) - 1:
                bookmark["/Next"] = bookmark_objects[i + 1][0]

    root["/Outlines"] = pdf.make_indirect(outlines)

    return len(bookmark_objects)


def add_metadata(pdf: Pdf, title: str, author: Optional[str], lang: str) -> None:
    """Add document metadata."""
    root = pdf.Root

    root["/Lang"] = lang

    if "/MarkInfo" not in root:
        root["/MarkInfo"] = Dictionary()
    root["/MarkInfo"]["/Marked"] = True

    # Set ViewerPreferences to display document title in title bar
    if "/ViewerPreferences" not in root:
        root["/ViewerPreferences"] = Dictionary()
    root["/ViewerPreferences"]["/DisplayDocTitle"] = True

    with pdf.open_metadata() as meta:
        meta["dc:title"] = title
        if author:
            meta["dc:creator"] = [author]
        meta["dc:language"] = [lang]

    pdf.docinfo["/Title"] = title
    if author:
        pdf.docinfo["/Author"] = author


def apply_accessibility(
    input_path: str,
    annotations_path: str,
    output_path: str,
    elements_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Apply accessibility annotations to a PDF.
    """
    annotations, elements = load_annotations(annotations_path, elements_path)

    title = annotations.get('title', 'Untitled Document')
    author = annotations.get('author')
    lang = annotations.get('lang', 'en-US')

    # Get element order
    element_order_by_page: Dict[int, List[str]] = {}
    if elements_path and Path(elements_path).exists():
        with open(elements_path, 'r', encoding='utf-8') as f:
            elements_data = json.load(f)
        for page in elements_data.get('pages', []):
            page_num = page['page']
            element_order_by_page[page_num] = [e['id'] for e in page.get('elements', [])]
    else:
        for e in elements:
            if e.page not in element_order_by_page:
                element_order_by_page[e.page] = []
            element_order_by_page[e.page].append(e.id)

    # Count by role
    role_counts: Dict[str, int] = {}
    for e in elements:
        role_counts[e.role] = role_counts.get(e.role, 0) + 1

    with Pdf.open(input_path) as pdf:
        pages_with_elements = set(e.page for e in elements)

        all_mcids: Dict[str, int] = {}
        for page_idx in pages_with_elements:
            page_elements = [e for e in elements if e.page == page_idx]
            element_order = element_order_by_page.get(page_idx, [])
            mcids = inject_mcids_into_page(pdf, page_idx, page_elements, element_order)
            all_mcids.update(mcids)

        # Create link annotations for Link elements with URIs
        # This must be done before build_structure_tree so the link_annot_ref is available
        link_annot_refs = create_link_annotations(pdf, elements)
        links_created = len(link_annot_refs)

        build_structure_tree(pdf, elements)
        bookmark_count = add_bookmarks(pdf, elements)
        add_metadata(pdf, title, author, lang)

        # Set tab order to structure order on all pages for accessibility
        for page in pdf.pages:
            page["/Tabs"] = Name("/S")

        pdf.save(output_path)

    return {
        "title": title,
        "author": author,
        "lang": lang,
        "elements_processed": len(elements),
        "mcids_created": len(all_mcids),
        "links_created": links_created,
        "bookmarks_added": bookmark_count,
        "role_counts": role_counts,
    }
