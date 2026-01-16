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

# Try to import fitz (PyMuPDF) for better table cell bbox detection
try:
    import fitz
    HAS_FITZ = True
except ImportError:
    HAS_FITZ = False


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
    scope: Optional[str] = None  # For TH: "Column" or "Row"
    colspan: int = 1  # For TH/TD: number of columns this cell spans
    rowspan: int = 1  # For TH/TD: number of rows this cell spans
    # Link annotation reference (set during processing)
    link_annot_ref: Optional[Any] = None
    # Content stream position for MCID injection
    content_stream_index: Optional[int] = None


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
                    'content_stream_index': elem.get('content_stream_index'),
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
    
    # Pre-process tables with row-based format (new format)
    # This allows the agent to describe tables by visual structure instead of cell IDs
    for item in annotations.get('structure', []):
        if item.get('role') == 'Table' and 'rows' in item:
            # New format: Table with rows array
            # Convert to old format with generated cell IDs
            table_id = item['id']
            table_details = tables_lookup.get(table_id, {})
            page = table_details.get('page', 0)
            
            # Generate cell annotations from rows
            generated_children = []
            for row_idx, row_data in enumerate(item.get('rows', [])):
                col_idx = 0
                for cell in row_data.get('cells', []):
                    cell_text = cell.get('text', '')
                    cell_role = cell.get('role', 'TD')
                    
                    # Generate a cell ID based on row/col
                    cell_id = f"{table_id}_r{row_idx}c{col_idx}"
                    generated_children.append(cell_id)
                    
                    # Create the cell annotation
                    cell_annotation = {
                        'id': cell_id,
                        'role': cell_role,
                        'parent': table_id,
                        'text': cell_text,  # Store text for matching
                        'row': row_idx,
                        'col': col_idx,
                    }
                    if cell.get('scope'):
                        cell_annotation['scope'] = cell['scope']
                    if cell.get('colspan'):
                        cell_annotation['colspan'] = cell['colspan']
                    if cell.get('rowspan'):
                        cell_annotation['rowspan'] = cell['rowspan']
                    
                    # Add to lookup so it can be found
                    all_lookup[cell_id] = {
                        'page': page,
                        'bbox': table_details.get('bbox', [0, 0, 100, 100]),
                        'text': cell_text,
                        'row': row_idx,
                        'col': col_idx,
                        'is_header': cell_role == 'TH',
                    }
                    
                    # Insert cell annotation into structure
                    annotations['structure'].append(cell_annotation)
                    
                    # Advance column by colspan (cells after this start at col + colspan)
                    col_idx += cell.get('colspan', 1)
            
            # Update table's children to reference generated cells
            item['children'] = generated_children
    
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
            content_stream_index = details.get('content_stream_index')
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
            content_stream_index = None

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
            scope=item.get('scope'),  # "Column" or "Row" for TH elements
            colspan=item.get('colspan', 1),  # Number of columns cell spans
            rowspan=item.get('rowspan', 1),  # Number of rows cell spans
            content_stream_index=content_stream_index,
        ))

    return annotations, annotated


def _get_text_operator_positions(instructions: List, page_height: float) -> List[Tuple[int, float, float]]:
    """
    Parse content stream instructions and return positions for each text operator.
    
    Returns list of (instruction_index, x, y) where y is in page coordinates (top-down).
    """
    # Graphics state - simplified transformation tracking
    ctm_stack = [[1.0, 0.0, 0.0, 1.0, 0.0, 0.0]]
    tm = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
    
    text_positions = []
    
    for i, instr in enumerate(instructions):
        op = str(instr.operator)
        
        if op == 'q':
            ctm_stack.append(ctm_stack[-1].copy())
        elif op == 'Q':
            if len(ctm_stack) > 1:
                ctm_stack.pop()
        elif op == 'cm':
            # Apply transformation matrix
            try:
                a, b, c, d, e, f = [float(x) for x in instr.operands]
                ctm_stack[-1] = [a, b, c, d, e, f]
            except (ValueError, IndexError):
                pass
        elif op == 'BT':
            tm = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
        elif op == 'Tm':
            try:
                tm = [float(x) for x in instr.operands]
            except (ValueError, IndexError):
                pass
        elif op == 'Td' or op == 'TD':
            try:
                tx, ty = float(instr.operands[0]), float(instr.operands[1])
                tm[4] += tx
                tm[5] += ty
            except (ValueError, IndexError):
                pass
        elif op == 'T*':
            # Move to start of next line (use leading)
            pass  # Simplified - would need to track TL
        elif op in ['Tj', 'TJ', "'", '"']:
            # Calculate position using CTM and text matrix
            ctm = ctm_stack[-1]
            x = tm[4] * ctm[0] + tm[5] * ctm[2] + ctm[4]
            y = tm[4] * ctm[1] + tm[5] * ctm[3] + ctm[5]
            # Convert from bottom-up to top-down coordinates
            y_page = page_height - y
            text_positions.append((i, x, y_page))
    
    return text_positions


def inject_mcids_into_page(pdf: Pdf, page_idx: int, elements: List[AnnotatedElement], element_order: List[str], table_cells: Optional[List[Dict]] = None) -> Dict[str, int]:
    """
    Inject BDC/EMC marked content operators into a page's content stream.
    Handles text operators, image XObject invocations, and table cells.

    Args:
        pdf: The PDF object
        page_idx: Page index (0-based)
        elements: List of annotated elements for this page
        element_order: Order of element IDs for matching to content stream
        table_cells: List of table cell dicts with id, text, row, col, bbox
    """
    if table_cells is None:
        table_cells = []
    page = pdf.pages[page_idx]
    instructions = list(parse_content_stream(page))

    # Get all text instruction indices
    text_show_ops = {
        Operator('Tj'),
        Operator('TJ'),
        Operator("'"),
        Operator('"'),
    }

    text_indices = set()
    for i, instruction in enumerate(instructions):
        if instruction.operator in text_show_ops:
            text_indices.add(i)

    # Get all image (Do) instruction indices for Figure elements
    do_indices = []
    for i, instruction in enumerate(instructions):
        if instruction.operator == Operator('Do'):
            do_indices.append(i)

    # Track MCIDs
    mcid_map: Dict[str, int] = {}
    current_mcid = 0

    # Build element lookup
    element_lookup = {e.id: e for e in elements if e.page == page_idx}

    # Process elements in order
    insertions = []
    page_element_order = [eid for eid in element_order if eid in element_lookup]

    # Separate figure elements from text elements
    figure_elements = [(eid, element_lookup[eid]) for eid in page_element_order 
                       if eid in element_lookup and element_lookup[eid].role == "Figure"]
    text_element_order = [eid for eid in page_element_order 
                         if eid in element_lookup and element_lookup[eid].role != "Figure"]

    # Process figure elements - match to Do operators
    for fig_idx, (elem_id, element) in enumerate(figure_elements):
        if fig_idx < len(do_indices):
            instr_idx = do_indices[fig_idx]
            
            # Create BDC instruction for Figure
            role_name = Name("/Figure")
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

    # Track which Do indices are tagged
    tagged_do_indices = set()
    for instr_idx, _, _ in insertions:
        if instr_idx in do_indices:
            tagged_do_indices.add(instr_idx)

    # Process text elements using content_stream_index for direct mapping
    for elem_id in text_element_order:
        element = element_lookup[elem_id]

        # Use content_stream_index if available, fall back to position-based matching
        instr_idx = element.content_stream_index

        if instr_idx is not None and instr_idx in text_indices:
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
        if instr_idx in text_indices:
            tagged_text_indices.add(instr_idx)

    # Process table cells using position-based matching
    # Get page height for coordinate conversion
    page_height = float(page.MediaBox[3]) if page.MediaBox else 792.0
    
    # Get text operator positions
    text_op_positions = _get_text_operator_positions(instructions, page_height)
    
    # Filter to untagged operators only
    untagged_positions = [(idx, x, y) for idx, x, y in text_op_positions 
                          if idx not in tagged_text_indices]
    
    # Build element lookup for cells
    element_lookup = {e.id: e for e in elements if e.page == page_idx}
    
    # For each cell with a bbox, find text operators within it
    for cell in table_cells:
        cell_id = cell['id']
        cell_bbox = cell.get('bbox')  # (x0, y0, x1, y1) in page coords
        
        if not cell_bbox or cell_id not in element_lookup:
            continue
        
        element = element_lookup[cell_id]
        if element.role not in ('TH', 'TD'):
            continue
        
        x0, y0, x1, y1 = cell_bbox
        
        # Find text operators within this cell's bbox
        # Use a small tolerance for position matching
        tolerance = 5.0
        matched_indices = []
        for idx, x, y in untagged_positions:
            if (x0 - tolerance <= x <= x1 + tolerance and 
                y0 - tolerance <= y <= y1 + tolerance):
                matched_indices.append(idx)
        
        # Tag the first matched operator with MCID for this cell
        # (cells might span multiple operators, but we only need one MCID link)
        if matched_indices:
            instr_idx = matched_indices[0]  # Use first operator in cell
            if instr_idx not in tagged_text_indices:
                role_name = Name(f"/{element.role}")
                bdc_dict = Dictionary({"/MCID": current_mcid})
                bdc_instruction = ContentStreamInstruction(
                    [role_name, bdc_dict],
                    Operator("BDC")
                )
                emc_instruction = ContentStreamInstruction([], Operator("EMC"))

                insertions.append((instr_idx, 'before', bdc_instruction))
                insertions.append((instr_idx, 'after', emc_instruction))

                mcid_map[cell_id] = current_mcid
                element.mcid = current_mcid
                current_mcid += 1
                tagged_text_indices.add(instr_idx)
                
                # Remove matched from untagged list
                untagged_positions = [(i, x, y) for i, x, y in untagged_positions 
                                      if i != instr_idx]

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

    # Tag remaining Do operators as Artifacts (decorative images)
    for do_idx in do_indices:
        if do_idx not in tagged_do_indices:
            insertions.append((do_idx, 'before', artifact_bdc))
            insertions.append((do_idx, 'after', artifact_emc))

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


def bbox_contains(outer: List[float], inner: List[float], tolerance: float = 2.0) -> bool:
    """Check if outer bbox contains the center point of inner bbox."""
    # Calculate center of inner bbox
    inner_cx = (inner[0] + inner[2]) / 2
    inner_cy = (inner[1] + inner[3]) / 2

    # Check if center is within outer bbox (with tolerance)
    return (outer[0] - tolerance <= inner_cx <= outer[2] + tolerance and
            outer[1] - tolerance <= inner_cy <= outer[3] + tolerance)


@dataclass
class SemanticBbox:
    """A semantic element defined by bbox (for vision-first workflow)."""
    role: str
    bbox: List[float]  # [x0, y0, x1, y1] from top-left
    text: Optional[str] = None
    children: Optional[List['SemanticBbox']] = None
    # For table cells
    row: Optional[int] = None
    col: Optional[int] = None
    scope: Optional[str] = None  # "Column" or "Row" for TH
    colspan: int = 1
    rowspan: int = 1
    # For figures
    alt: Optional[str] = None
    # For links
    uri: Optional[str] = None
    # Page index (0-based) - default 0 for backwards compatibility
    page: int = 0
    # Assigned during processing
    mcid: Optional[int] = None
    # Link annotation reference (set during link annotation creation)
    link_annot_ref: Optional[Any] = None


def inject_mcids_by_bbox(
    pdf: Pdf,
    page_idx: int,
    semantic_bboxes: List[SemanticBbox],
    words: List[Any],  # List of Word from extraction
) -> Dict[str, int]:
    """
    Inject BDC/EMC marked content operators wrapping ALL operators in each semantic bbox.

    This is the vision-first approach where AI defines semantic boundaries via bboxes,
    and we wrap all content stream operators within each bbox.

    Args:
        pdf: The PDF object
        page_idx: Page index (0-based)
        semantic_bboxes: List of SemanticBbox from AI vision analysis
        words: Flat list of Word objects from extract_words_flat()

    Returns:
        Dict mapping bbox index to MCID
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

    text_indices = set()
    for i, instruction in enumerate(instructions):
        if instruction.operator in text_show_ops:
            text_indices.add(i)

    # Get all image (Do) instruction indices for Figure elements
    do_indices = []
    for i, instruction in enumerate(instructions):
        if instruction.operator == Operator('Do'):
            do_indices.append(i)

    # Track MCIDs and insertions
    mcid_map: Dict[str, int] = {}
    current_mcid = 0
    insertions: List[Tuple[int, str, ContentStreamInstruction]] = []
    tagged_text_indices: set = set()
    tagged_do_indices: set = set()

    # Container roles that should NOT get MCIDs - only their children get MCIDs
    container_roles = {"Table", "L", "TR"}

    def process_bbox(bbox_elem: SemanticBbox, idx_prefix: str = "") -> None:
        """Process a semantic bbox and its children recursively."""
        nonlocal current_mcid

        # Skip MCID assignment for container roles - they don't get marked content
        # Only process their children recursively
        # P with children should also be treated as a container (for paragraphs with embedded links)
        if bbox_elem.role in container_roles or (bbox_elem.role == "P" and bbox_elem.children):
            if bbox_elem.children:
                for child in bbox_elem.children:
                    process_bbox(child, idx_prefix)
            return

        elem_id = f"{idx_prefix}bbox_{current_mcid}"

        # Handle Figure elements - match to Do operators by position
        if bbox_elem.role == "Figure":
            # Find Do operator within this bbox (simplified: use first untagged Do)
            for do_idx in do_indices:
                if do_idx not in tagged_do_indices:
                    role_name = Name("/Figure")
                    bdc_dict = Dictionary({"/MCID": current_mcid})
                    bdc_instruction = ContentStreamInstruction(
                        [role_name, bdc_dict],
                        Operator("BDC")
                    )
                    emc_instruction = ContentStreamInstruction([], Operator("EMC"))

                    insertions.append((do_idx, 'before', bdc_instruction))
                    insertions.append((do_idx, 'after', emc_instruction))

                    tagged_do_indices.add(do_idx)
                    mcid_map[elem_id] = current_mcid
                    bbox_elem.mcid = current_mcid
                    current_mcid += 1
                    break
            return

        # For text elements: find all words within this bbox
        contained_words = [w for w in words if bbox_contains(bbox_elem.bbox, w.bbox)]

        if contained_words:
            # Get all content_stream_indices for words in this bbox
            indices = [w.content_stream_index for w in contained_words
                      if w.content_stream_index is not None]

            if indices:
                min_idx = min(indices)
                max_idx = max(indices)

                # Verify these are text operators
                valid_indices = [i for i in indices if i in text_indices and i not in tagged_text_indices]

                if valid_indices:
                    min_idx = min(valid_indices)
                    max_idx = max(valid_indices)

                    # Create BDC/EMC wrapping the RANGE of operators
                    role_name = Name(f"/{bbox_elem.role}")
                    bdc_dict = Dictionary({"/MCID": current_mcid})
                    bdc_instruction = ContentStreamInstruction(
                        [role_name, bdc_dict],
                        Operator("BDC")
                    )
                    emc_instruction = ContentStreamInstruction([], Operator("EMC"))

                    insertions.append((min_idx, 'before', bdc_instruction))
                    insertions.append((max_idx, 'after', emc_instruction))

                    # Mark all operators in range as tagged
                    for i in valid_indices:
                        tagged_text_indices.add(i)

                    mcid_map[elem_id] = current_mcid
                    bbox_elem.mcid = current_mcid
                    current_mcid += 1

        # Process children (for lists and tables)
        if bbox_elem.children:
            for child in bbox_elem.children:
                process_bbox(child, f"{elem_id}_")

    # Process all top-level semantic bboxes
    for bbox_elem in semantic_bboxes:
        process_bbox(bbox_elem)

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

    # Tag remaining Do operators as Artifacts (decorative images)
    for do_idx in do_indices:
        if do_idx not in tagged_do_indices:
            insertions.append((do_idx, 'before', artifact_bdc))
            insertions.append((do_idx, 'after', artifact_emc))

    # Apply insertions in reverse order of index
    # For the same index, process 'after' first, then 'before'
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


def create_link_annotations(pdf: Pdf, elements: List[AnnotatedElement], struct_parent_start: int = 0) -> Tuple[Dict[str, Any], int]:
    """
    Create PDF link annotations for Link elements that have URIs.

    Returns a tuple of:
    - dict mapping element id to the link annotation reference
    - next available struct parent index
    """
    link_annot_refs: Dict[str, Any] = {}
    struct_parent_idx = struct_parent_start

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

            # Get link text for /Contents (accessibility requirement)
            link_contents = elem.text or elem.uri or "Link"

            # Create link annotation with /StructParent and /Contents for accessibility
            link_annot = Dictionary({
                "/Type": Name("/Annot"),
                "/Subtype": Name("/Link"),
                "/Rect": Array([float(r) for r in rect]),
                "/Border": Array([0, 0, 0]),  # No visible border
                "/A": action,
                "/F": 4,  # Print flag
                "/StructParent": struct_parent_idx,  # Required for link_struct_parent check
                "/Contents": String(link_contents),  # Required for link_contents check
            })

            # Make indirect and add to page
            link_annot_ref = pdf.make_indirect(link_annot)
            annots.append(link_annot_ref)

            # Store reference for structure tree
            link_annot_refs[elem.id] = link_annot_ref
            elem.link_annot_ref = link_annot_ref
            
            struct_parent_idx += 1

        # Update page annotations
        page["/Annots"] = Array(annots)

    return link_annot_refs, struct_parent_idx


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

        # Add required attributes for table header cells (TH)
        if elem.role == "TH":
            # Determine scope - use element's scope if specified, otherwise default to Column
            scope_value = "/Row" if elem.scope == "Row" else "/Column"
            # Create attribute dictionary for Scope and span attributes
            # Always include span attributes (default to 1) per PDF/UA requirements
            attrs = Dictionary({
                "/O": Name("/Table"),  # Owner is Table
                "/Scope": Name(scope_value),
            })
            # Add span based on scope direction - ColSpan for Column scope, RowSpan for Row scope
            if scope_value == "/Column":
                attrs["/ColSpan"] = elem.colspan if elem.colspan > 0 else 1
            else:
                attrs["/RowSpan"] = elem.rowspan if elem.rowspan > 0 else 1
            struct_elem["/A"] = attrs
        
        # Add span attributes for table data cells (TD) if they span multiple rows/cols
        if elem.role == "TD" and (elem.colspan > 1 or elem.rowspan > 1):
            attrs = Dictionary({
                "/O": Name("/Table"),  # Owner is Table
                "/ColSpan": elem.colspan,
                "/RowSpan": elem.rowspan,
            })
            struct_elem["/A"] = attrs

        # Add ListNumbering attribute for List elements (required by list_numbering check)
        if elem.role == "L":
            # Create attribute dictionary for ListNumbering
            # Common values: None (unordered), Disc, Circle, Square, Decimal, etc.
            attrs = Dictionary({
                "/O": Name("/List"),  # Owner is List
                "/ListNumbering": Name("/Disc"),  # Default to unordered list with disc marker
            })
            struct_elem["/A"] = attrs

        return pdf.make_indirect(struct_elem)

    def build_nested_structure(elem_id: str, parent_ref: Any) -> Optional[Any]:
        """Recursively build nested structure elements."""
        elem = next((e for e in elements if e.id == elem_id), None)
        if not elem:
            return None

        # Skip TH/TD cells that don't have MCIDs (empty cells)
        # These shouldn't have structure elements since they have no content to reference
        if elem.role in ("TH", "TD") and elem.mcid is None:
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

                for child_id in child_ids:
                    child_elem = next((e for e in elements if e.id == child_id), None)
                    if child_elem and child_elem.role in ("TH", "TD") and child_elem.row is not None:
                        if child_elem.row not in rows:
                            rows[child_elem.row] = []
                        rows[child_elem.row].append(child_id)
                    else:
                        other_children.append(child_id)

                if rows:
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
                        for cell_id in row_cells_sorted:
                            cell_ref = build_nested_structure(cell_id, tr_ref)
                            if cell_ref:
                                cell_refs.append(cell_ref)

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

    # Helper function to get the minimum MCID for an element or its first descendant
    # This ensures structure tree order matches content stream order (reading order)
    def get_min_mcid(elem_id: str) -> int:
        """Get the minimum MCID for an element or any of its descendants."""
        elem = next((e for e in elements if e.id == elem_id), None)
        if not elem:
            return float('inf')  # type: ignore
        
        # If element has MCID, start with that
        min_mcid = elem.mcid if elem.mcid is not None else float('inf')
        
        # Check children recursively
        for child_id in children_map.get(elem_id, []):
            child_mcid = get_min_mcid(child_id)
            if child_mcid < min_mcid:
                min_mcid = child_mcid
        
        return min_mcid  # type: ignore

    # Get root elements and sort by their minimum MCID (content stream order)
    root_elements_to_process = [
        elem for elem in elements 
        if elem.id in root_element_ids
    ]
    # Sort by minimum MCID to match reading order
    root_elements_to_process.sort(key=lambda e: get_min_mcid(e.id))

    for elem in root_elements_to_process:
        if elem.id not in processed_ids:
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

    # Build ParentTree for reverse MCID lookup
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

    # Get element order - include images, text elements, links, and table cells
    element_order_by_page: Dict[int, List[str]] = {}
    table_cells_by_page: Dict[int, List[Dict]] = {}  # For matching to content stream
    if elements_path and Path(elements_path).exists():
        with open(elements_path, 'r', encoding='utf-8') as f:
            elements_data = json.load(f)
        for page in elements_data.get('pages', []):
            page_num = page['page']
            # Start with images (they appear at top usually)
            page_order = [img['id'] for img in page.get('images', [])]
            # Then add text elements
            page_order.extend([e['id'] for e in page.get('elements', [])])
            # Then add links
            page_order.extend([link['id'] for link in page.get('links', [])])
            # Collect table cells (don't add to page_order - they need special handling)
            for table in page.get('tables', []):
                for cell in table.get('cells', []):
                    if page_num not in table_cells_by_page:
                        table_cells_by_page[page_num] = []
                    table_cells_by_page[page_num].append({
                        'id': cell['id'],
                        'text': cell.get('text', ''),
                        'row': cell.get('row'),
                        'col': cell.get('col'),
                    })
            element_order_by_page[page_num] = page_order
    else:
        for e in elements:
            if e.page not in element_order_by_page:
                element_order_by_page[e.page] = []
            element_order_by_page[e.page].append(e.id)

    # Add cells from row-based table format (generated in load_annotations)
    # These cells have text content but no bbox yet - PyMuPDF will find bboxes
    for e in elements:
        if e.role in ('TH', 'TD') and e.text:
            page_num = e.page
            if page_num not in table_cells_by_page:
                table_cells_by_page[page_num] = []
            # Only add if not already present (from elements file)
            if not any(c['id'] == e.id for c in table_cells_by_page[page_num]):
                table_cells_by_page[page_num].append({
                    'id': e.id,
                    'text': e.text,
                    'row': e.row,
                    'col': e.col,
                })

    # Count by role
    role_counts: Dict[str, int] = {}
    for e in elements:
        role_counts[e.role] = role_counts.get(e.role, 0) + 1

    # Use PyMuPDF to get proper cell bboxes for table cells
    # Match cells by TEXT CONTENT (works with both old cell-id format and new row-based format)
    if HAS_FITZ and table_cells_by_page:
        try:
            fitz_doc = fitz.open(input_path)
            for page_num, cells in table_cells_by_page.items():
                if page_num < len(fitz_doc):
                    fitz_page = fitz_doc[page_num]
                    tables = fitz_page.find_tables()
                    
                    # Build a mapping from text content to cell bbox
                    text_to_bbox: Dict[str, Tuple[float, float, float, float]] = {}
                    for table in tables.tables:
                        for cell_bbox in table.cells:
                            rect = fitz.Rect(cell_bbox)
                            text_in_cell = fitz_page.get_text('text', clip=rect).strip()
                            if text_in_cell:
                                # Use first occurrence of each text (for duplicates like "15%")
                                # Key by text + approximate position to handle duplicates
                                key = text_in_cell
                                if key not in text_to_bbox:
                                    text_to_bbox[key] = cell_bbox
                    
                    # Update cells with bboxes by matching text content
                    used_bboxes = set()  # Track which bboxes we've used
                    for cell in cells:
                        cell_text = cell.get('text', '').strip()
                        if cell_text:
                            # Try exact match first
                            if cell_text in text_to_bbox and id(text_to_bbox[cell_text]) not in used_bboxes:
                                cell['bbox'] = text_to_bbox[cell_text]
                                used_bboxes.add(id(text_to_bbox[cell_text]))
                            else:
                                # For duplicate text, scan all cells
                                for table in tables.tables:
                                    for cell_bbox in table.cells:
                                        if id(cell_bbox) in used_bboxes:
                                            continue
                                        rect = fitz.Rect(cell_bbox)
                                        text_in_cell = fitz_page.get_text('text', clip=rect).strip()
                                        if text_in_cell == cell_text:
                                            cell['bbox'] = cell_bbox
                                            used_bboxes.add(id(cell_bbox))
                                            break
            fitz_doc.close()
        except Exception as e:
            pass  # Fall back to no bboxes

    with Pdf.open(input_path) as pdf:
        pages_with_elements = set(e.page for e in elements)

        all_mcids: Dict[str, int] = {}
        for page_idx in pages_with_elements:
            page_elements = [e for e in elements if e.page == page_idx]
            element_order = element_order_by_page.get(page_idx, [])
            table_cells = table_cells_by_page.get(page_idx, [])
            mcids = inject_mcids_into_page(pdf, page_idx, page_elements, element_order, table_cells)
            all_mcids.update(mcids)

        # Create link annotations for Link elements with URIs
        # This must be done before build_structure_tree so the link_annot_ref is available
        link_annot_refs, _ = create_link_annotations(pdf, elements)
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
