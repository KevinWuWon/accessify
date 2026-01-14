"""MCP tools for PDF accessibility.

Iterative bbox annotation tools for building accessible PDFs:
- preview_bbox: See what content is captured in a bbox
- snap_bbox: Tighten a bbox to exactly fit its contents
- apply_bbox: Stage an annotation for a leaf element
- group_elements: Group IDs together to form containers
- finalize_document: Build structure tree and save PDF
"""

from .bbox_tools import (
    list_page_text,
    preview_bbox,
    snap_bbox,
    apply_bbox,
    group_elements,
    finalize_document,
)

__all__ = [
    "list_page_text",
    "preview_bbox",
    "snap_bbox",
    "apply_bbox",
    "group_elements",
    "finalize_document",
]
