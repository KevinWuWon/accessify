"""
Extract PDF elements for accessibility annotation.

Extracts text elements, images, links, and table cells with position,
font, and size information for an AI or human to annotate with semantic roles.
"""

from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import List, Optional, Dict, Any
import pdfplumber
import pikepdf


@dataclass
class TextElement:
    """A text element extracted from a PDF."""
    id: str
    type: str  # 'text', 'image', 'link'
    text: str
    bbox: List[float]  # [x0, y0, x1, y1] from top-left
    font_size: Optional[float] = None
    font_name: Optional[str] = None
    is_bold: bool = False
    line_num: int = 0
    # For images
    alt_text: Optional[str] = None
    # For links
    uri: Optional[str] = None
    # For table cells
    table_id: Optional[str] = None
    row: Optional[int] = None
    col: Optional[int] = None
    is_header: bool = False
    # Content stream position for MCID injection
    content_stream_index: Optional[int] = None


@dataclass
class TableInfo:
    """Table structure information."""
    id: str
    bbox: List[float]
    rows: int
    cols: int
    cells: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class Word:
    """A single word extracted from a PDF (for vision-first workflow)."""
    text: str
    bbox: List[float]  # [x0, y0, x1, y1] from top-left
    content_stream_index: Optional[int] = None
    font_name: Optional[str] = None
    font_size: Optional[float] = None


@dataclass
class PageWords:
    """Flat list of words on a page (for vision-first workflow)."""
    page: int
    width: float
    height: float
    words: List[Word]
    images: List[Dict]
    links: List[Dict]
    tables: List[TableInfo]


@dataclass
class PageElements:
    """All elements on a page."""
    page: int
    width: float
    height: float
    elements: List[TextElement]
    images: List[Dict]
    links: List[Dict]
    tables: List[TableInfo]


def extract_images(pdf_path: str) -> Dict[int, List[Dict]]:
    """
    Extract images with their bounding boxes from each page.
    Returns: {page_num: [{"id": ..., "bbox": [...], "alt": ...}, ...]}
    """
    images_by_page: Dict[int, List[Dict]] = {}

    with pikepdf.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages):
            images = []

            # Check for XObject images
            if "/Resources" in page:
                resources = page["/Resources"]
                if "/XObject" in resources:
                    xobjects = resources["/XObject"]
                    img_count = 0
                    for name, obj in dict(xobjects).items():
                        try:
                            if obj.get("/Subtype") == pikepdf.Name("/Image"):
                                images.append({
                                    "id": f"p{page_num}_img{img_count}",
                                    "type": "image",
                                    "name": str(name),
                                    "bbox": None,  # Position requires parsing content stream
                                })
                                img_count += 1
                        except:
                            pass

            if images:
                images_by_page[page_num] = images

    # Use pdfplumber to get image positions
    with pdfplumber.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages):
            page_images = page.images
            if page_images:
                if page_num not in images_by_page:
                    images_by_page[page_num] = []

                for i, img in enumerate(page_images):
                    img_id = f"p{page_num}_img{i}"
                    # Check if already added
                    existing = [x for x in images_by_page[page_num] if x["id"] == img_id]
                    if not existing:
                        images_by_page[page_num].append({
                            "id": img_id,
                            "type": "image",
                            "bbox": [
                                round(img["x0"], 1),
                                round(img["top"], 1),
                                round(img["x1"], 1),
                                round(img["bottom"], 1)
                            ],
                        })
                    else:
                        # Update bbox
                        existing[0]["bbox"] = [
                            round(img["x0"], 1),
                            round(img["top"], 1),
                            round(img["x1"], 1),
                            round(img["bottom"], 1)
                        ]

    return images_by_page


def extract_links(pdf_path: str) -> Dict[int, List[Dict]]:
    """
    Extract hyperlinks from each page.
    Returns: {page_num: [{"id": ..., "bbox": [...], "uri": ..., "text": ...}, ...]}
    """
    links_by_page: Dict[int, List[Dict]] = {}

    with pikepdf.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages):
            links = []

            # Get annotations
            annots = page.get("/Annots", [])  # type: ignore[arg-type]
            link_count = 0

            for annot in annots:  # type: ignore[union-attr]
                try:
                    if annot.get("/Subtype") == pikepdf.Name("/Link"):
                        rect = annot.get("/Rect", [])
                        if len(rect) >= 4:
                            # Get URI from action
                            uri = None
                            action = annot.get("/A")
                            if action:
                                uri = str(action.get("/URI", ""))

                            # Get displayed text from Contents
                            text = str(annot.get("/Contents", ""))

                            # Convert rect (PDF coords: bottom-left origin)
                            page_height = float(page.MediaBox[3])
                            bbox = [
                                round(float(rect[0]), 1),
                                round(page_height - float(rect[3]), 1),  # top
                                round(float(rect[2]), 1),
                                round(page_height - float(rect[1]), 1),  # bottom
                            ]

                            links.append({
                                "id": f"p{page_num}_link{link_count}",
                                "type": "link",
                                "bbox": bbox,
                                "uri": uri,
                                "text": text or None,
                            })
                            link_count += 1
                except Exception:
                    pass

            if links:
                links_by_page[page_num] = links

    return links_by_page


def extract_tables_with_cells(pdf_path: str) -> Dict[int, List[TableInfo]]:
    """
    Extract tables - just detect table locations and IDs.
    The agent should describe table structure visually using the Read tool.
    Returns: {page_num: [TableInfo, ...]}
    """
    tables_by_page: Dict[int, List[TableInfo]] = {}

    with pdfplumber.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages):
            tables = page.find_tables()

            if tables:
                tables_by_page[page_num] = []

                for t_idx, table in enumerate(tables):
                    table_id = f"p{page_num}_table{t_idx}"
                    
                    # Just provide table location - agent describes structure visually
                    tables_by_page[page_num].append(TableInfo(
                        id=table_id,
                        bbox=[round(x, 1) for x in table.bbox],
                        rows=0,  # Agent determines from visual
                        cols=0,  # Agent determines from visual
                        cells=[],  # Agent describes cells using row-based format
                    ))

    return tables_by_page


def extract_text_elements(pdf_path: str) -> List[PageElements]:
    """
    Extract text elements from each page of the PDF.
    Groups characters into lines, then into logical text blocks.
    """
    all_pages = []

    # Get additional element types
    images_by_page = extract_images(pdf_path)
    links_by_page = extract_links(pdf_path)
    tables_by_page = extract_tables_with_cells(pdf_path)

    with pdfplumber.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages):
            page_width = float(page.width)
            page_height = float(page.height)

            elements = []
            element_counter = 0

            # Get table bboxes to exclude table text from regular text extraction
            table_bboxes = []
            if page_num in tables_by_page:
                table_bboxes = [t.bbox for t in tables_by_page[page_num]]

            def is_in_table(x: float, y: float) -> bool:
                """Check if point is inside any table bbox."""
                for bbox in table_bboxes:
                    if bbox[0] <= x <= bbox[2] and bbox[1] <= y <= bbox[3]:
                        return True
                return False

            # Extract words with font information and content stream index
            words = page.extract_words(
                keep_blank_chars=False,
                extra_attrs=['fontname', 'size', 'content_stream_index']
            )

            # Filter out words inside tables (they'll be handled separately)
            words = [w for w in words if not is_in_table(w['x0'], w['top'])]

            if words:
                # Group words into lines by y-position (top)
                lines: Dict[float, List] = {}
                for word in words:
                    y_key = round(word['top'], 1)
                    if y_key not in lines:
                        lines[y_key] = []
                    lines[y_key].append(word)

                # Sort lines by y position (top to bottom)
                sorted_y = sorted(lines.keys())

                # Process each line
                line_num = 0
                for y in sorted_y:
                    line_words = sorted(lines[y], key=lambda w: w['x0'])

                    # Group words into text blocks
                    blocks = []
                    current_block = None

                    for word in line_words:
                        word_index = word.get('content_stream_index')
                        if current_block is None:
                            current_block = {
                                'words': [word],
                                'x0': word['x0'],
                                'x1': word['x1'],
                                'top': word['top'],
                                'bottom': word['bottom'],
                                'content_stream_index': word_index,
                            }
                        else:
                            gap = word['x0'] - current_block['x1']
                            avg_char_width = (word['x1'] - word['x0']) / max(len(word['text']), 1)

                            if gap > avg_char_width * 3:
                                blocks.append(current_block)
                                current_block = {
                                    'words': [word],
                                    'x0': word['x0'],
                                    'x1': word['x1'],
                                    'top': word['top'],
                                    'bottom': word['bottom'],
                                    'content_stream_index': word_index,
                                }
                            else:
                                current_block['words'].append(word)
                                current_block['x1'] = max(current_block['x1'], word['x1'])
                                current_block['top'] = min(current_block['top'], word['top'])
                                current_block['bottom'] = max(current_block['bottom'], word['bottom'])
                                # Track min content_stream_index across all words in block
                                if word_index is not None:
                                    if current_block['content_stream_index'] is None:
                                        current_block['content_stream_index'] = word_index
                                    else:
                                        current_block['content_stream_index'] = min(
                                            current_block['content_stream_index'], word_index
                                        )

                    if current_block:
                        blocks.append(current_block)

                    # Convert blocks to elements
                    for block in blocks:
                        text = ' '.join(w['text'] for w in block['words'])

                        first_word = block['words'][0]
                        font_name = first_word.get('fontname', '')
                        font_size = first_word.get('size')

                        is_bold = any(b in font_name.lower() for b in ['bold', 'black', 'heavy'])

                        if font_size:
                            font_size = round(float(font_size), 1)

                        element = TextElement(
                            id=f"p{page_num}_e{element_counter}",
                            type="text",
                            text=text.strip(),
                            bbox=[
                                round(block['x0'], 1),
                                round(block['top'], 1),
                                round(block['x1'], 1),
                                round(block['bottom'], 1)
                            ],
                            font_size=font_size,
                            font_name=font_name if font_name else None,
                            is_bold=is_bold,
                            line_num=line_num,
                            content_stream_index=block.get('content_stream_index')
                        )

                        if element.text:
                            elements.append(element)
                            element_counter += 1

                    line_num += 1

            # Add images as elements
            images = images_by_page.get(page_num, [])

            # Add links as elements
            links = links_by_page.get(page_num, [])

            # Add tables
            tables = tables_by_page.get(page_num, [])

            all_pages.append(PageElements(
                page=page_num,
                width=page_width,
                height=page_height,
                elements=elements,
                images=images,
                links=links,
                tables=tables,
            ))

    return all_pages


def extract_words_flat(pdf_path: str) -> List[PageWords]:
    """
    Extract flat list of words from each page (for vision-first workflow).

    Unlike extract_text_elements(), this does NOT group words into blocks.
    The AI will define semantic groupings via bboxes instead.

    Returns: List of PageWords, one per page, with flat word lists.
    """
    all_pages = []

    # Get additional element types (unchanged from old flow)
    images_by_page = extract_images(pdf_path)
    links_by_page = extract_links(pdf_path)
    tables_by_page = extract_tables_with_cells(pdf_path)

    with pdfplumber.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages):
            page_width = float(page.width)
            page_height = float(page.height)

            # Extract words with content_stream_index - NO GROUPING
            raw_words = page.extract_words(
                keep_blank_chars=False,
                extra_attrs=['fontname', 'size', 'content_stream_index']
            )

            # Convert to Word dataclass
            words = []
            for w in raw_words:
                font_size = w.get('size')
                if font_size:
                    font_size = round(float(font_size), 1)

                words.append(Word(
                    text=w['text'],
                    bbox=[
                        round(w['x0'], 1),
                        round(w['top'], 1),
                        round(w['x1'], 1),
                        round(w['bottom'], 1)
                    ],
                    content_stream_index=w.get('content_stream_index'),
                    font_name=w.get('fontname'),
                    font_size=font_size,
                ))

            all_pages.append(PageWords(
                page=page_num,
                width=page_width,
                height=page_height,
                words=words,
                images=images_by_page.get(page_num, []),
                links=links_by_page.get(page_num, []),
                tables=tables_by_page.get(page_num, []),
            ))

    return all_pages


def extract_for_annotation(pdf_path: str) -> dict:
    """
    Main extraction function.
    Returns complete structure ready for JSON output.
    """
    pages = extract_text_elements(pdf_path)

    result = {
        "source": str(Path(pdf_path).name),
        "pages": []
    }

    total_elements = 0
    total_images = 0
    total_links = 0
    total_tables = 0
    total_cells = 0

    for page_data in pages:
        page_dict = {
            "page": page_data.page,
            "width": page_data.width,
            "height": page_data.height,
            "elements": [asdict(e) for e in page_data.elements],
        }

        # Add images
        if page_data.images:
            page_dict["images"] = page_data.images
            total_images += len(page_data.images)

        # Add links
        if page_data.links:
            page_dict["links"] = page_data.links
            total_links += len(page_data.links)

        # Add tables with cells
        if page_data.tables:
            page_dict["tables"] = [asdict(t) for t in page_data.tables]
            total_tables += len(page_data.tables)
            total_cells += sum(len(t.cells) for t in page_data.tables)

        total_elements += len(page_data.elements)
        result["pages"].append(page_dict)

    # Add summary stats
    result["summary"] = {
        "total_pages": len(pages),
        "total_elements": total_elements,
        "total_images": total_images,
        "total_links": total_links,
        "total_tables": total_tables,
        "total_table_cells": total_cells,
    }

    return result
