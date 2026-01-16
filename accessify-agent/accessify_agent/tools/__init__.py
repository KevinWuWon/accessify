"""MCP tools for PDF accessibility.

Efficient batch annotation tools for building accessible PDFs:
- list_page_text: List all text on a page with bboxes
- list_existing_links: List existing link annotations (pre-staged for grouping)
- detect_tables: Auto-detect tables and get cell bboxes
- apply_bbox: Stage an annotation for a single leaf element
- batch_apply_bboxes: Stage multiple annotations at once (preferred)
- group_elements: Group IDs together to form a container
- batch_group_elements: Create multiple groups at once (preferred)
- finalize_document: Build structure tree and save PDF
"""

from .bbox_tools import (
    list_page_text,
    list_existing_links,
    detect_tables,
    apply_bbox,
    batch_apply_bboxes,
    group_elements,
    batch_group_elements,
    finalize_document,
)

__all__ = [
    "list_page_text",
    "list_existing_links",
    "detect_tables",
    "apply_bbox",
    "batch_apply_bboxes",
    "group_elements",
    "batch_group_elements",
    "finalize_document",
]
