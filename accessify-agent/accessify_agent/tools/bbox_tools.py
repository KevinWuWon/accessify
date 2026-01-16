"""Efficient batch annotation tools for building accessible PDFs.

Tools for high-throughput PDF accessibility annotation:
1. list_page_text - List all text on a page with bboxes
2. list_existing_links - List pre-staged link annotations
3. detect_tables - Auto-detect tables with cell bboxes and role suggestions
4. apply_bbox - Stage a single annotation (prefer batch_apply_bboxes)
5. batch_apply_bboxes - Stage multiple annotations at once (PREFERRED)
6. group_elements - Create a single group (prefer batch_group_elements)
7. batch_group_elements - Create multiple groups at once (PREFERRED)
8. finalize_document - Build structure tree and save PDF
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional

from claude_agent_sdk import tool

import pikepdf
from pikepdf import Pdf, Dictionary, Array, Name, String

import fitz

from accessify_core import (
    extract_words_flat,
    SemanticBbox,
    inject_mcids_by_bbox,
    verify_accessibility,
    PageWords,
)


def copy_or_create_link_annotations(
    source_pdf: Pdf,
    dest_pdf: Pdf,
    link_bboxes: list[SemanticBbox],
) -> tuple[int, int, list[SemanticBbox]]:
    """Update existing link annotations or create new ones for Link bboxes.

    Since pages.extend() already copies annotations, this function:
    1. Updates existing link annotations in dest_pdf with /StructParent and /Contents
    2. Creates new annotations for Link bboxes that have no matching annotation
    3. Returns synthetic SemanticBbox objects for orphaned link annotations

    Args:
        source_pdf: The original input PDF (unused, kept for API compatibility)
        dest_pdf: The output PDF being built (already has pages copied)
        link_bboxes: List of SemanticBbox with role="Link"

    Returns:
        Tuple of (links_updated, links_created, orphaned_link_bboxes).
        orphaned_link_bboxes are synthetic SemanticBbox objects for link annotations
        that weren't matched to any semantic element.
    """
    links_updated = 0
    links_created = 0
    struct_parent_idx = 0
    orphaned_link_bboxes: list[SemanticBbox] = []

    # Phase 1: Update existing link annotations in dest_pdf
    for page_idx, page in enumerate(dest_pdf.pages):
        if "/Annots" not in page:
            continue

        page_height = float(page.MediaBox[3])

        for annot in page["/Annots"]:
            if annot.get("/Subtype") != Name("/Link"):
                continue

            # Get URI from action
            action = annot.get("/A")
            if not action or action.get("/S") != Name("/URI"):
                continue
            uri = str(action.get("/URI", ""))

            # Find matching SemanticBbox to get text for /Contents
            link_text = uri
            matched_bbox = None
            for bbox in link_bboxes:
                if bbox.uri == uri and bbox.page == page_idx and bbox.link_annot_ref is None:
                    link_text = bbox.text or uri
                    matched_bbox = bbox
                    break

            # Add accessibility attributes
            annot["/StructParent"] = struct_parent_idx
            annot["/Contents"] = String(link_text)

            if matched_bbox:
                # Store reference on matching bbox for OBJR in structure tree
                matched_bbox.link_annot_ref = annot
            else:
                # No matching semantic element - create a synthetic one
                # Convert PDF rect to top-left origin bbox
                rect = annot.get("/Rect")
                if rect:
                    x0, y0, x1, y1 = [float(r) for r in rect]
                    # PDF y is from bottom, convert to top-left origin
                    bbox_coords = [x0, page_height - y1, x1, page_height - y0]
                else:
                    bbox_coords = [0, 0, 100, 20]

                orphan_bbox = SemanticBbox(
                    role="Link",
                    bbox=bbox_coords,
                    text=link_text,
                    uri=uri,
                    page=page_idx,
                    link_annot_ref=annot,
                )
                orphaned_link_bboxes.append(orphan_bbox)

            struct_parent_idx += 1
            links_updated += 1

    # Phase 2: Create new annotations for unmatched Link bboxes
    # Group unmatched links by page
    unmatched_by_page: dict[int, list[SemanticBbox]] = {}
    for bbox in link_bboxes:
        if bbox.link_annot_ref is None and bbox.uri:
            unmatched_by_page.setdefault(bbox.page, []).append(bbox)

    for page_idx, bboxes in unmatched_by_page.items():
        dest_page = dest_pdf.pages[page_idx]
        page_height = float(dest_page.MediaBox[3])

        if "/Annots" not in dest_page:
            dest_page["/Annots"] = Array([])
        dest_annots = list(dest_page["/Annots"])

        for bbox in bboxes:
            # Convert bbox from top-left origin to PDF bottom-left origin
            x0, top, x1, bottom = bbox.bbox
            rect = [
                float(x0),
                page_height - float(bottom),
                float(x1),
                page_height - float(top),
            ]

            # Create URI action
            action = Dictionary({
                "/Type": Name("/Action"),
                "/S": Name("/URI"),
                "/URI": String(bbox.uri),
            })

            link_contents = bbox.text or bbox.uri or "Link"

            # Create link annotation
            link_annot = Dictionary({
                "/Type": Name("/Annot"),
                "/Subtype": Name("/Link"),
                "/Rect": Array([float(r) for r in rect]),
                "/Border": Array([0, 0, 0]),
                "/A": action,
                "/F": 4,
                "/StructParent": struct_parent_idx,
                "/Contents": String(link_contents),
            })

            link_annot_ref = dest_pdf.make_indirect(link_annot)
            dest_annots.append(link_annot_ref)
            bbox.link_annot_ref = link_annot_ref

            struct_parent_idx += 1
            links_created += 1

        dest_page["/Annots"] = Array(dest_annots)

    return links_updated, links_created, orphaned_link_bboxes


@dataclass
class StagedElement:
    """A staged annotation element."""
    id: str
    role: str
    bbox: list[float]
    page: int
    text: Optional[str] = None
    children: Optional[list[str]] = None  # Child IDs for containers
    # Role-specific attributes
    alt: Optional[str] = None      # Figure
    uri: Optional[str] = None      # Link
    scope: Optional[str] = None    # TH
    colspan: int = 1               # TH/TD
    rowspan: int = 1               # TH/TD
    summary: Optional[str] = None  # Table
    row: Optional[int] = None      # For table cell ordering
    col: Optional[int] = None      # For table cell ordering


@dataclass
class ExistingLink:
    """An existing link annotation extracted from the source PDF."""
    id: str  # Unique ID like "link_0", "link_1", etc.
    page: int
    bbox: list[float]  # Top-left origin
    uri: str
    text: str  # Derived from words in bbox


@dataclass
class AnnotationState:
    """State for the annotation session."""
    pdf_path: str = ""
    elements: dict[str, StagedElement] = field(default_factory=dict)
    page_words: list[PageWords] = field(default_factory=list)
    existing_links: list[ExistingLink] = field(default_factory=list)
    next_element_id: int = 1
    next_group_id: int = 1
    next_link_id: int = 0

    def generate_element_id(self) -> str:
        """Generate a unique element ID."""
        id_ = f"e{self.next_element_id}"
        self.next_element_id += 1
        return id_

    def generate_group_id(self) -> str:
        """Generate a unique group ID."""
        id_ = f"g{self.next_group_id}"
        self.next_group_id += 1
        return id_

    def generate_link_id(self) -> str:
        """Generate a unique existing link ID."""
        id_ = f"link_{self.next_link_id}"
        self.next_link_id += 1
        return id_

    def clear(self) -> None:
        """Clear the state for a new session."""
        self.pdf_path = ""
        self.elements.clear()
        self.page_words.clear()
        self.existing_links.clear()
        self.next_element_id = 1
        self.next_group_id = 1
        self.next_link_id = 0


# Module-level state
_state = AnnotationState()


def _ensure_initialized(pdf_path: str) -> None:
    """Ensure state is initialized with page words and existing links."""
    if pdf_path != _state.pdf_path:
        _state.clear()
        _state.pdf_path = pdf_path
        _state.page_words = extract_words_flat(pdf_path)
        _extract_existing_links(pdf_path)


def _extract_existing_links(pdf_path: str) -> None:
    """Extract existing link annotations from PDF and pre-stage them.

    This populates _state.existing_links with ExistingLink objects and
    creates corresponding StagedElement entries so the LLM can use
    group_elements to nest links inside P/TD/etc.
    """
    with pikepdf.open(pdf_path) as pdf:
        for page_idx, page in enumerate(pdf.pages):
            if "/Annots" not in page:
                continue

            page_height = float(page.MediaBox[3])

            for annot in page["/Annots"]:
                if annot.get("/Subtype") != Name("/Link"):
                    continue

                # Get URI from action
                action = annot.get("/A")
                if not action or action.get("/S") != Name("/URI"):
                    continue
                uri = str(action.get("/URI", ""))

                # Convert /Rect from PDF bottom-left origin to top-left origin
                rect = annot.get("/Rect")
                if rect:
                    x0, y0, x1, y1 = [float(r) for r in rect]
                    # PDF y is from bottom, convert to top-left origin
                    bbox = [x0, page_height - y1, x1, page_height - y0]
                else:
                    continue  # Skip annotations without valid rect

                # Derive link text from words in bbox
                words = _get_words_in_bbox(page_idx, bbox)
                link_text = " ".join(w["text"] for w in words) if words else uri

                # Create ExistingLink
                link_id = _state.generate_link_id()
                existing_link = ExistingLink(
                    id=link_id,
                    page=page_idx,
                    bbox=bbox,
                    uri=uri,
                    text=link_text,
                )
                _state.existing_links.append(existing_link)

                # Pre-stage as StagedElement so LLM can use group_elements
                staged = StagedElement(
                    id=link_id,
                    role="Link",
                    bbox=bbox,
                    page=page_idx,
                    text=link_text,
                    uri=uri,
                )
                _state.elements[link_id] = staged


def _bbox_overlaps(a: list[float], b: list[float]) -> bool:
    """Check if two bboxes overlap."""
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def _get_existing_links_in_bbox(page_idx: int, bbox: list[float]) -> list[ExistingLink]:
    """Get existing link annotations that overlap with a bounding box."""
    return [
        link for link in _state.existing_links
        if link.page == page_idx and _bbox_overlaps(bbox, link.bbox)
    ]


def _get_words_in_bbox(page_idx: int, bbox: list[float]) -> list[dict]:
    """Get words that fall within a bounding box."""
    if page_idx >= len(_state.page_words):
        return []

    page = _state.page_words[page_idx]
    words = []
    for word in page.words:
        word_bbox = word.bbox  # [x0, y0, x1, y1]
        # Check if word center is in bbox
        cx = (word_bbox[0] + word_bbox[2]) / 2
        cy = (word_bbox[1] + word_bbox[3]) / 2
        if bbox[0] <= cx <= bbox[2] and bbox[1] <= cy <= bbox[3]:
            words.append({
                "text": word.text,
                "bbox": word_bbox,
                "fontname": getattr(word, "font_name", None),
                "size": getattr(word, "font_size", None),
            })
    return words


def _compute_tight_bbox(words: list[dict]) -> Optional[list[float]]:
    """Compute the tight bounding box that contains all words."""
    if not words:
        return None

    x0 = min(w["bbox"][0] for w in words)
    y0 = min(w["bbox"][1] for w in words)
    x1 = max(w["bbox"][2] for w in words)
    y1 = max(w["bbox"][3] for w in words)
    return [x0, y0, x1, y1]


@tool(
    "list_page_text",
    "List all text on a page grouped by lines, with bounding boxes. Use this FIRST to see "
    "what text is on the page and where it is located, then use preview_bbox to refine.",
    {
        "pdf_path": str,
        "page": int,
    },
)
async def list_page_text(args: dict[str, Any]) -> dict[str, Any]:
    """List all text on a page with coordinates.

    Args:
        args: Dictionary with:
            - pdf_path: Path to the PDF (required on first call, optional after)
            - page: Page index (0-based)

    Returns:
        Text grouped by lines with bounding boxes.
    """
    pdf_path = args["pdf_path"]
    page_idx = args["page"]

    _ensure_initialized(pdf_path)

    if page_idx >= len(_state.page_words):
        return {
            "content": [{"type": "text", "text": f"Page {page_idx} out of range (0-{len(_state.page_words)-1})"}],
            "is_error": True,
        }

    page = _state.page_words[page_idx]

    # Group words by approximate y-coordinate (within 5 points = same line)
    lines: dict[int, list] = {}
    for word in page.words:
        y_key = int(word.bbox[1] / 5) * 5  # Round to nearest 5
        if y_key not in lines:
            lines[y_key] = []
        lines[y_key].append(word)

    # Sort lines by y, then words by x within each line
    response = f"Page {page_idx} text ({len(page.words)} words):\n\n"

    for y_key in sorted(lines.keys()):
        line_words = sorted(lines[y_key], key=lambda w: w.bbox[0])
        line_text = " ".join(w.text for w in line_words)

        # Compute line bbox
        x0 = min(w.bbox[0] for w in line_words)
        y0 = min(w.bbox[1] for w in line_words)
        x1 = max(w.bbox[2] for w in line_words)
        y1 = max(w.bbox[3] for w in line_words)

        response += f"[{x0:.0f}, {y0:.0f}, {x1:.0f}, {y1:.0f}] {line_text}\n"

    return {"content": [{"type": "text", "text": response}]}


@tool(
    "list_existing_links",
    "List all existing link annotations extracted from the PDF. These are pre-staged "
    "as Link elements and can be used with group_elements to nest them inside P/TD/etc.",
    {
        "pdf_path": str,
        "page": int,
    },
)
async def list_existing_links(args: dict[str, Any]) -> dict[str, Any]:
    """List existing link annotations on a page.

    Args:
        args: Dictionary with:
            - pdf_path: Path to the PDF
            - page: Page index (0-based), or -1 for all pages

    Returns:
        List of existing links with their IDs, URIs, bboxes, and text.
    """
    pdf_path = args["pdf_path"]
    page_filter = args.get("page", -1)

    _ensure_initialized(pdf_path)

    if not _state.existing_links:
        return {
            "content": [{"type": "text", "text": "No existing link annotations found in the PDF."}],
        }

    # Filter by page if specified
    links = _state.existing_links
    if page_filter >= 0:
        links = [l for l in links if l.page == page_filter]

    if not links:
        return {
            "content": [{"type": "text", "text": f"No existing link annotations on page {page_filter}."}],
        }

    response = f"Existing link annotations ({len(links)} links):\n\n"
    for link in links:
        bbox_str = [round(c, 1) for c in link.bbox]
        response += f"ID: {link.id}\n"
        response += f"  Page: {link.page}\n"
        response += f"  Bbox: {bbox_str}\n"
        response += f"  URI: {link.uri}\n"
        response += f"  Text: \"{link.text}\"\n\n"

    response += "Use these link IDs with group_elements to nest them inside P/TD elements.\n"
    response += "Example: group_elements(role='P', child_ids='[\"e1\", \"link_0\"]')"

    return {"content": [{"type": "text", "text": response}]}


@tool(
    "detect_tables",
    "Automatically detect tables on a page and get their cell structure with bboxes. "
    "This gives you the exact bboxes for each cell, making it easy to annotate tables.",
    {
        "pdf_path": str,
        "page": int,
    },
)
async def detect_tables(args: dict[str, Any]) -> dict[str, Any]:
    """Detect tables on a page using PyMuPDF.

    Args:
        args: Dictionary with:
            - pdf_path: Path to the PDF
            - page: Page index (0-based)

    Returns:
        List of detected tables with their cell bboxes and text.
    """
    pdf_path = args["pdf_path"]
    page_idx = args["page"]

    _ensure_initialized(pdf_path)

    with fitz.open(_state.pdf_path) as doc:
        if page_idx >= len(doc):
            return {
                "content": [{"type": "text", "text": f"Page {page_idx} out of range (0-{len(doc)-1})"}],
                "is_error": True,
            }

        fitz_page = doc[page_idx]
        tables = fitz_page.find_tables()

        if not tables.tables:
            return {
                "content": [{"type": "text", "text": f"No tables detected on page {page_idx}."}],
            }

        response = f"Found {len(tables.tables)} table(s) on page {page_idx}:\n\n"

        for t_idx, table in enumerate(tables.tables):
            response += f"## Table {t_idx + 1}\n"
            response += f"Rows: {table.row_count}, Columns: {table.col_count}\n"
            response += f"Table bbox: [{table.bbox[0]:.0f}, {table.bbox[1]:.0f}, {table.bbox[2]:.0f}, {table.bbox[3]:.0f}]\n\n"

            # Analyze first column to detect potential row headers
            first_col_texts = []
            for row_idx in range(1, table.row_count):  # Skip header row
                if row_idx < len(table.cells) and 0 < len(table.cells[row_idx]):
                    cell_bbox = table.cells[row_idx][0]
                    if cell_bbox:
                        rect = fitz.Rect(cell_bbox)
                        text = fitz_page.get_text("text", clip=rect).strip()
                        first_col_texts.append(text)

            # Heuristic: first column is likely row headers if cells are short identifiers
            has_row_headers = False
            if first_col_texts:
                avg_len = sum(len(t) for t in first_col_texts) / len(first_col_texts)
                has_row_headers = avg_len < 30 and len(first_col_texts) == len(set(first_col_texts))

            # Extract cell data
            for row_idx in range(table.row_count):
                response += f"Row {row_idx}:\n"
                for col_idx in range(table.col_count):
                    if row_idx < len(table.cells) and col_idx < len(table.cells[row_idx]):
                        cell_bbox = table.cells[row_idx][col_idx]
                        if cell_bbox:
                            rect = fitz.Rect(cell_bbox)
                            cell_text = fitz_page.get_text("text", clip=rect).strip()

                            if row_idx == 0:
                                role = "TH"
                                scope_hint = ' scope="Column"'
                            elif col_idx == 0 and has_row_headers:
                                role = "TH"
                                scope_hint = ' scope="Row"'
                            else:
                                role = "TD"
                                scope_hint = ""

                            response += f"  [{col_idx}] {role}{scope_hint}: [{cell_bbox[0]:.0f}, {cell_bbox[1]:.0f}, {cell_bbox[2]:.0f}, {cell_bbox[3]:.0f}] \"{cell_text}\"\n"
                response += "\n"

            if has_row_headers:
                response += "Note: First column appears to be row headers (use TH with scope=\"Row\")\n\n"

        return {"content": [{"type": "text", "text": response}]}


@tool(
    "apply_bbox",
    "Apply an accessibility annotation to a leaf element. Returns an ID that can be "
    "used with group_elements to build containers. Only use for leaf roles: H1-H6, P, "
    "TH, TD, LI, Figure, Link.",
    {
        "page": int,
        "bbox": str,
        "role": str,
        "alt": str,
        "uri": str,
        "scope": str,
        "colspan": int,
        "rowspan": int,
    },
)
async def apply_bbox(args: dict[str, Any]) -> dict[str, Any]:
    """Apply an annotation to a leaf element.

    Args:
        args: Dictionary with:
            - page: Page index (0-based)
            - bbox: JSON string of [x0, y0, x1, y1] coordinates
            - role: Semantic role (H1-H6, P, TH, TD, LI, Figure, Link)
            - alt: Alt text for Figure (optional)
            - uri: URL for Link (optional)
            - scope: "Column" or "Row" for TH (optional)
            - colspan: Column span for TH/TD (optional, default 1)
            - rowspan: Row span for TH/TD (optional, default 1)

    Returns:
        Element ID and captured text.
    """
    page = args["page"]
    bbox = json.loads(args["bbox"])
    role = args["role"]

    if not _state.pdf_path:
        return {
            "content": [{"type": "text", "text": "No PDF initialized. Call preview_bbox first with pdf_path."}],
            "is_error": True,
        }

    # Validate role is a leaf role
    leaf_roles = {"H1", "H2", "H3", "H4", "H5", "H6", "P", "TH", "TD", "LI", "Figure", "Link"}
    if role not in leaf_roles:
        return {
            "content": [{
                "type": "text",
                "text": f"Role '{role}' is not a leaf role. Use group_elements for containers (Table, TR, L).",
            }],
            "is_error": True,
        }

    words = _get_words_in_bbox(page, bbox)
    text = " ".join(w["text"] for w in words) if words else None

    # Create staged element
    elem_id = _state.generate_element_id()
    elem = StagedElement(
        id=elem_id,
        role=role,
        bbox=bbox,
        page=page,
        text=text,
        alt=args.get("alt"),
        uri=args.get("uri"),
        scope=args.get("scope"),
        colspan=args.get("colspan", 1),
        rowspan=args.get("rowspan", 1),
    )
    _state.elements[elem_id] = elem

    response = f"""Applied {role} annotation:

ID: {elem_id}
Role: {role}
Bbox: {[round(c, 1) for c in bbox]}
Page: {page}
Text: "{text or '(no text)'}"
"""
    if role == "Figure":
        response += f"Alt: {args.get('alt', '(not set)')}\n"
    if role == "Link":
        response += f"URI: {args.get('uri', '(not set)')}\n"
    if role == "TH":
        response += f"Scope: {args.get('scope', '(not set)')}\n"

    response += f"\nTotal staged elements: {len(_state.elements)}"

    return {"content": [{"type": "text", "text": response}]}


@tool(
    "batch_apply_bboxes",
    "Apply multiple accessibility annotations at once. Much more efficient than calling "
    "apply_bbox repeatedly. Returns a list of IDs for use with batch_group_elements.",
    {
        "annotations": str,
    },
)
async def batch_apply_bboxes(args: dict[str, Any]) -> dict[str, Any]:
    """Apply multiple annotations in a single call.

    Args:
        args: Dictionary with:
            - annotations: JSON array of annotation objects, each with:
                - page: Page index (0-based)
                - bbox: [x0, y0, x1, y1] coordinates
                - role: Semantic role (H1-H6, P, TH, TD, LI, Figure, Link)
                - alt: Alt text for Figure (optional)
                - uri: URL for Link (optional)
                - scope: "Column" or "Row" for TH (optional)
                - colspan: Column span for TH/TD (optional, default 1)
                - rowspan: Row span for TH/TD (optional, default 1)

    Returns:
        List of element IDs in the same order as input.
    """
    annotations = json.loads(args["annotations"])

    if not _state.pdf_path:
        return {
            "content": [{"type": "text", "text": "No PDF initialized. Call list_page_text first."}],
            "is_error": True,
        }

    if not annotations:
        return {
            "content": [{"type": "text", "text": "No annotations provided."}],
            "is_error": True,
        }

    leaf_roles = {"H1", "H2", "H3", "H4", "H5", "H6", "P", "TH", "TD", "LI", "Figure", "Link"}

    results = []
    errors = []

    for i, ann in enumerate(annotations):
        page = ann.get("page", 0)
        bbox = ann.get("bbox", [])
        role = ann.get("role", "")

        if role not in leaf_roles:
            errors.append(f"[{i}] Role '{role}' is not a leaf role")
            continue

        if len(bbox) != 4:
            errors.append(f"[{i}] Invalid bbox: {bbox}")
            continue

        words = _get_words_in_bbox(page, bbox)
        text = " ".join(w["text"] for w in words) if words else None

        elem_id = _state.generate_element_id()
        elem = StagedElement(
            id=elem_id,
            role=role,
            bbox=bbox,
            page=page,
            text=text,
            alt=ann.get("alt"),
            uri=ann.get("uri"),
            scope=ann.get("scope"),
            colspan=ann.get("colspan", 1),
            rowspan=ann.get("rowspan", 1),
        )
        _state.elements[elem_id] = elem
        results.append({
            "id": elem_id,
            "role": role,
            "text": text[:50] + "..." if text and len(text) > 50 else text,
        })

    response = f"Applied {len(results)} annotations:\n\n"
    for r in results:
        response += f"  {r['id']}: {r['role']} - \"{r['text'] or '(no text)'}\"\n"

    if errors:
        response += f"\nErrors ({len(errors)}):\n"
        for e in errors:
            response += f"  {e}\n"

    response += f"\nIDs: {json.dumps([r['id'] for r in results])}"
    response += f"\nTotal staged elements: {len(_state.elements)}"

    return {"content": [{"type": "text", "text": response}]}


@tool(
    "group_elements",
    "Group element IDs together to form a container (Table, TR, or L). The container's "
    "bbox is computed automatically from its children.",
    {
        "role": str,
        "child_ids": str,
        "summary": str,
    },
)
async def group_elements(args: dict[str, Any]) -> dict[str, Any]:
    """Group elements into a container.

    Args:
        args: Dictionary with:
            - role: Container role (Table, TR, L)
            - child_ids: JSON array of element/group IDs
            - summary: Table summary (optional, for Table role)

    Returns:
        Group ID and computed bbox.
    """
    role = args["role"]
    child_ids = json.loads(args["child_ids"])
    summary = args.get("summary")

    if not _state.pdf_path:
        return {
            "content": [{"type": "text", "text": "No PDF initialized. Call preview_bbox first with pdf_path."}],
            "is_error": True,
        }

    # Validate role is a container role
    # P is included to allow nesting Link elements inside paragraphs
    container_roles = {"Table", "TR", "L", "P"}
    if role not in container_roles:
        return {
            "content": [{
                "type": "text",
                "text": f"Role '{role}' is not a container role. Use apply_bbox for leaf elements.",
            }],
            "is_error": True,
        }

    # Validate all child IDs exist
    missing = [cid for cid in child_ids if cid not in _state.elements]
    if missing:
        return {
            "content": [{
                "type": "text",
                "text": f"Unknown element IDs: {missing}. Stage elements with apply_bbox first.",
            }],
            "is_error": True,
        }

    # Get children and compute bbox
    children = [_state.elements[cid] for cid in child_ids]

    # Verify all children are on the same page
    pages = set(c.page for c in children)
    if len(pages) > 1:
        return {
            "content": [{
                "type": "text",
                "text": f"Children span multiple pages {pages}. Container children must be on same page.",
            }],
            "is_error": True,
        }

    page = children[0].page

    # Compute union bbox
    x0 = min(c.bbox[0] for c in children)
    y0 = min(c.bbox[1] for c in children)
    x1 = max(c.bbox[2] for c in children)
    y1 = max(c.bbox[3] for c in children)
    bbox = [x0, y0, x1, y1]

    # Assign row/col for table cells if this is a TR
    if role == "TR":
        for i, cid in enumerate(child_ids):
            _state.elements[cid].col = i

    # Create group element
    group_id = _state.generate_group_id()
    elem = StagedElement(
        id=group_id,
        role=role,
        bbox=bbox,
        page=page,
        children=child_ids,
        summary=summary,
    )
    _state.elements[group_id] = elem

    response = f"""Created {role} group:

ID: {group_id}
Role: {role}
Children: {child_ids}
Bbox: {[round(c, 1) for c in bbox]}
Page: {page}
"""
    if summary:
        response += f"Summary: {summary}\n"

    response += f"\nTotal staged elements: {len(_state.elements)}"

    return {"content": [{"type": "text", "text": response}]}


@tool(
    "batch_group_elements",
    "Group multiple sets of elements at once. Much more efficient than calling "
    "group_elements repeatedly. Returns a list of group IDs.",
    {
        "groups": str,
    },
)
async def batch_group_elements(args: dict[str, Any]) -> dict[str, Any]:
    """Group multiple sets of elements in a single call.

    Args:
        args: Dictionary with:
            - groups: JSON array of group objects, each with:
                - role: Container role (Table, TR, L)
                - child_ids: Array of element/group IDs
                - summary: Table summary (optional, for Table role)

    Returns:
        List of group IDs in the same order as input.
    """
    groups = json.loads(args["groups"])

    if not _state.pdf_path:
        return {
            "content": [{"type": "text", "text": "No PDF initialized. Call list_page_text first."}],
            "is_error": True,
        }

    if not groups:
        return {
            "content": [{"type": "text", "text": "No groups provided."}],
            "is_error": True,
        }

    # P is included to allow nesting Link elements inside paragraphs
    container_roles = {"Table", "TR", "L", "P"}
    results = []
    errors = []

    for i, grp in enumerate(groups):
        role = grp.get("role", "")
        child_ids = grp.get("child_ids", [])
        summary = grp.get("summary")

        if role not in container_roles:
            errors.append(f"[{i}] Role '{role}' is not a container role")
            continue

        # Validate all child IDs exist
        missing = [cid for cid in child_ids if cid not in _state.elements]
        if missing:
            errors.append(f"[{i}] Unknown element IDs: {missing}")
            continue

        # Get children and compute bbox
        children = [_state.elements[cid] for cid in child_ids]

        # Verify all children are on the same page
        pages = set(c.page for c in children)
        if len(pages) > 1:
            errors.append(f"[{i}] Children span multiple pages {pages}")
            continue

        page = children[0].page

        # Compute union bbox
        x0 = min(c.bbox[0] for c in children)
        y0 = min(c.bbox[1] for c in children)
        x1 = max(c.bbox[2] for c in children)
        y1 = max(c.bbox[3] for c in children)
        bbox = [x0, y0, x1, y1]

        # Assign row/col for table cells if this is a TR
        if role == "TR":
            for j, cid in enumerate(child_ids):
                _state.elements[cid].col = j

        # Create group element
        group_id = _state.generate_group_id()
        elem = StagedElement(
            id=group_id,
            role=role,
            bbox=bbox,
            page=page,
            children=child_ids,
            summary=summary,
        )
        _state.elements[group_id] = elem
        results.append({
            "id": group_id,
            "role": role,
            "children_count": len(child_ids),
        })

    response = f"Created {len(results)} groups:\n\n"
    for r in results:
        response += f"  {r['id']}: {r['role']} ({r['children_count']} children)\n"

    if errors:
        response += f"\nErrors ({len(errors)}):\n"
        for e in errors:
            response += f"  {e}\n"

    response += f"\nIDs: {json.dumps([r['id'] for r in results])}"
    response += f"\nTotal staged elements: {len(_state.elements)}"

    return {"content": [{"type": "text", "text": response}]}


def _staged_to_semantic(elem: StagedElement, row_idx: Optional[int] = None) -> SemanticBbox:
    """Convert StagedElement to SemanticBbox recursively."""
    children = None
    if elem.children:
        if elem.role == "Table":
            # For tables, assign row indices to TR children
            children = []
            for i, cid in enumerate(elem.children):
                child_elem = _state.elements[cid]
                children.append(_staged_to_semantic(child_elem, row_idx=i))
        else:
            children = [_staged_to_semantic(_state.elements[cid]) for cid in elem.children]

    return SemanticBbox(
        role=elem.role,
        bbox=elem.bbox,
        text=elem.text,
        page=elem.page,
        children=children,
        alt=elem.alt,
        uri=elem.uri,
        scope=elem.scope,
        colspan=elem.colspan,
        rowspan=elem.rowspan,
        row=row_idx if row_idx is not None else elem.row,
        col=elem.col,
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

        # Handle Link elements with OBJR (Object Reference to link annotation)
        if bbox.role == "Link" and bbox.link_annot_ref is not None:
            # Create OBJR pointing to the link annotation
            objr = Dictionary({
                "/Type": Name("/OBJR"),
                "/Pg": pdf.pages[bbox.page].obj,
                "/Obj": bbox.link_annot_ref,
            })
            # If Link has MCID (for link text), create Array with both OBJR and MCR
            # Ground truth shows Link /K = [OBJR, MCR] for proper accessibility
            if bbox.mcid is not None:
                mcr = Dictionary({
                    "/Type": Name("/MCR"),
                    "/Pg": pdf.pages[bbox.page].obj,
                    "/MCID": bbox.mcid,
                })
                struct_elem["/K"] = Array([objr, mcr])
            else:
                struct_elem["/K"] = objr
            # Add alt text for accessibility
            alt_text = bbox.text or bbox.uri or "Link"
            struct_elem["/Alt"] = String(alt_text)
        # Add MCID reference if assigned (for non-link elements)
        elif bbox.mcid is not None:
            struct_elem["/K"] = Dictionary({
                "/Type": Name("/MCR"),
                "/Pg": pdf.pages[bbox.page].obj,
                "/MCID": bbox.mcid,
            })

        # Add alt text for figures only (not other elements)
        if bbox.role == "Figure" and bbox.alt:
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

            # Special handling for tables
            if bbox.role == "Table":
                # Check if children are already TRs (from group_elements)
                children_are_trs = all(c.role == "TR" for c in bbox.children)

                if children_are_trs:
                    # Children are already TRs - process them recursively
                    for tr_bbox in bbox.children:
                        tr_ref = process_bbox_tree(tr_bbox, struct_ref)
                        child_refs.append(tr_ref)
                else:
                    # Children are raw cells - group by row
                    rows: dict[int, list[SemanticBbox]] = {}
                    for child in bbox.children:
                        row_num = child.row if child.row is not None else 0
                        if row_num not in rows:
                            rows[row_num] = []
                        rows[row_num].append(child)

                    # Create TR for each row
                    for row_num in sorted(rows.keys()):
                        tr_elem = Dictionary({
                            "/Type": Name("/StructElem"),
                            "/S": Name("/TR"),
                            "/P": struct_ref,
                            "/Pg": pdf.pages[bbox.children[0].page].obj,
                        })
                        tr_ref = pdf.make_indirect(tr_elem)

                        cell_refs = []
                        for cell_bbox in sorted(rows[row_num], key=lambda c: c.col or 0):
                            cell_ref = create_struct_elem(cell_bbox, tr_ref)
                            cell_refs.append(cell_ref)

                        if cell_refs:
                            tr_elem["/K"] = Array(cell_refs)
                            child_refs.append(tr_ref)

                if child_refs:
                    struct_ref["/K"] = Array(child_refs)

            # Special handling for TRs - process TH/TD children
            elif bbox.role == "TR":
                for child in bbox.children:
                    cell_ref = create_struct_elem(child, struct_ref)
                    child_refs.append(cell_ref)

                if child_refs:
                    struct_ref["/K"] = Array(child_refs)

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


@tool(
    "finalize_document",
    "Build the structure tree and save the accessible PDF. Call this after all "
    "elements have been staged with apply_bbox and grouped with group_elements.",
    {
        "output_path": str,
        "title": str,
        "author": str,
        "lang": str,
    },
)
async def finalize_document(args: dict[str, Any]) -> dict[str, Any]:
    """Finalize and save the accessible PDF.

    Args:
        args: Dictionary with:
            - output_path: Path for the output PDF
            - title: Document title
            - author: Document author (optional)
            - lang: Document language (e.g., "en-US")

    Returns:
        Summary of the created document.
    """
    output_path = args["output_path"]
    title = args["title"]
    author = args.get("author")
    lang = args.get("lang", "en-US")

    if not _state.pdf_path:
        return {
            "content": [{"type": "text", "text": "No PDF initialized. Stage elements first."}],
            "is_error": True,
        }

    if not _state.elements:
        return {
            "content": [{"type": "text", "text": "No elements staged. Use apply_bbox to stage elements."}],
            "is_error": True,
        }

    # Find top-level elements (not referenced as children)
    all_child_ids = set()
    for elem in _state.elements.values():
        if elem.children:
            all_child_ids.update(elem.children)

    top_level_ids = [eid for eid in _state.elements if eid not in all_child_ids]

    # Sort by page, then by y0 (top-to-bottom), then by x0 (left-to-right)
    top_level_ids.sort(key=lambda eid: (
        _state.elements[eid].page,
        _state.elements[eid].bbox[1],
        _state.elements[eid].bbox[0],
    ))

    # Convert to SemanticBbox tree
    semantic_bboxes = [_staged_to_semantic(_state.elements[eid]) for eid in top_level_ids]

    # Helper to collect all bboxes for a page
    def collect_bboxes_for_page(bboxes: list[SemanticBbox], target_page: int) -> list[SemanticBbox]:
        result = []
        for bbox in bboxes:
            if bbox.page == target_page:
                result.append(bbox)
            if bbox.children:
                result.extend(collect_bboxes_for_page(bbox.children, target_page))
        return result

    # Helper to collect all Link bboxes
    def collect_link_bboxes(bboxes: list[SemanticBbox]) -> list[SemanticBbox]:
        result = []
        for bbox in bboxes:
            if bbox.role == "Link":
                result.append(bbox)
            if bbox.children:
                result.extend(collect_link_bboxes(bbox.children))
        return result

    # Open both source and destination PDFs
    with Pdf.open(_state.pdf_path) as source_pdf:
        with Pdf.new() as pdf:
            # Copy all pages from source
            pdf.pages.extend(source_pdf.pages)

            total_mcids = 0

            # Process each page for MCIDs
            for page_idx in range(len(pdf.pages)):
                page_bboxes = collect_bboxes_for_page(semantic_bboxes, page_idx)

                if page_bboxes and page_idx < len(_state.page_words):
                    mcid_map = inject_mcids_by_bbox(
                        pdf, page_idx, page_bboxes, _state.page_words[page_idx].words
                    )
                    total_mcids += len(mcid_map)

            # Update existing link annotations with accessibility attributes
            # Links are pre-staged at init, so all should be in semantic_bboxes
            link_bboxes = collect_link_bboxes(semantic_bboxes)
            links_updated, links_created, _ = copy_or_create_link_annotations(source_pdf, pdf, link_bboxes)

            # Build structure tree
            build_structure_tree_from_bboxes(pdf, semantic_bboxes, title, author, lang)

            # Save
            pdf.save(output_path)

    # Verify the output
    verification = verify_accessibility(output_path)

    # Count roles
    role_counts: dict[str, int] = {}
    for elem in _state.elements.values():
        role_counts[elem.role] = role_counts.get(elem.role, 0) + 1

    # Clear state
    num_elements = len(_state.elements)
    _state.clear()

    response = f"""Accessible PDF Created!

Output: {output_path}

Results:
- Title: {title}
- Author: {author or '(not set)'}
- Language: {lang}
- Elements processed: {num_elements}
- Top-level elements: {len(top_level_ids)}
- MCIDs created: {total_mcids}
- Links: {links_updated} updated, {links_created} created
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

    return {"content": [{"type": "text", "text": response}]}
