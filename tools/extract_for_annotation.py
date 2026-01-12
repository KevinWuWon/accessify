#!/usr/bin/env python3
"""
Extract PDF elements for accessibility annotation.

Extracts text elements, images, links, and table cells with position,
font, and size information for an AI or human to annotate with semantic roles.

Usage:
    python extract_for_annotation.py input.pdf output.json

Output format:
    {
        "source": "input.pdf",
        "pages": [
            {
                "page": 0,
                "width": 612.0,
                "height": 792.0,
                "elements": [...],
                "images": [...],
                "links": [...],
                "tables": [...]
            }
        ]
    }
"""

import json
import sys
from pathlib import Path
from dataclasses import dataclass, asdict, field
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


@dataclass
class TableInfo:
    """Table structure information."""
    id: str
    bbox: List[float]
    rows: int
    cols: int
    cells: List[Dict[str, Any]] = field(default_factory=list)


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
    images_by_page = {}
    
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
    links_by_page = {}
    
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
                except Exception as e:
                    pass
            
            if links:
                links_by_page[page_num] = links
    
    return links_by_page


def extract_tables_with_cells(pdf_path: str) -> Dict[int, List[TableInfo]]:
    """
    Extract tables with their cell structure.
    Returns: {page_num: [TableInfo, ...]}
    """
    tables_by_page = {}
    
    with pdfplumber.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages):
            tables = page.find_tables()
            
            if tables:
                tables_by_page[page_num] = []
                
                for t_idx, table in enumerate(tables):
                    table_id = f"p{page_num}_table{t_idx}"
                    extracted = table.extract()
                    
                    cells = []
                    if extracted:
                        num_rows = len(extracted)
                        num_cols = max(len(row) for row in extracted) if extracted else 0
                        
                        # Determine header row (usually first row)
                        for row_idx, row in enumerate(extracted):
                            is_header_row = (row_idx == 0)
                            
                            for col_idx, cell_text in enumerate(row):
                                cell_id = f"{table_id}_r{row_idx}c{col_idx}"
                                cells.append({
                                    "id": cell_id,
                                    "text": cell_text or "",
                                    "row": row_idx,
                                    "col": col_idx,
                                    "is_header": is_header_row,
                                })
                    else:
                        num_rows = 0
                        num_cols = 0
                    
                    tables_by_page[page_num].append(TableInfo(
                        id=table_id,
                        bbox=[round(x, 1) for x in table.bbox],
                        rows=num_rows,
                        cols=num_cols,
                        cells=cells,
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
            
            def is_in_table(x, y):
                """Check if point is inside any table bbox."""
                for bbox in table_bboxes:
                    if bbox[0] <= x <= bbox[2] and bbox[1] <= y <= bbox[3]:
                        return True
                return False
            
            # Extract words with font information
            words = page.extract_words(
                keep_blank_chars=False,
                extra_attrs=['fontname', 'size']
            )
            
            # Filter out words inside tables (they'll be handled separately)
            words = [w for w in words if not is_in_table(w['x0'], w['top'])]
            
            if words:
                # Group words into lines by y-position (top)
                lines = {}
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
                        if current_block is None:
                            current_block = {
                                'words': [word],
                                'x0': word['x0'],
                                'x1': word['x1'],
                                'top': word['top'],
                                'bottom': word['bottom'],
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
                                }
                            else:
                                current_block['words'].append(word)
                                current_block['x1'] = max(current_block['x1'], word['x1'])
                                current_block['top'] = min(current_block['top'], word['top'])
                                current_block['bottom'] = max(current_block['bottom'], word['bottom'])
                    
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
                            line_num=line_num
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


def main():
    if len(sys.argv) < 3:
        print("Usage: python extract_for_annotation.py input.pdf output.json")
        print("\nExtracts text elements, images, links, and tables for accessibility annotation.")
        sys.exit(1)
    
    input_path = sys.argv[1]
    output_path = sys.argv[2]
    
    if not Path(input_path).exists():
        print(f"Error: Input file not found: {input_path}")
        sys.exit(1)
    
    print(f"Extracting elements from: {input_path}")
    
    result = extract_for_annotation(input_path)
    
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    
    print(f"Output: {output_path}")
    print(f"  Pages: {result['summary']['total_pages']}")
    print(f"  Text elements: {result['summary']['total_elements']}")
    print(f"  Images: {result['summary']['total_images']}")
    print(f"  Links: {result['summary']['total_links']}")
    print(f"  Tables: {result['summary']['total_tables']} ({result['summary']['total_table_cells']} cells)")


if __name__ == "__main__":
    main()
