"""MCP tools for PDF accessibility."""

from .extract import extract_elements
from .extract_reference_links import extract_reference_links
from .apply import apply_annotations
from .apply_by_bbox import apply_annotations_by_bbox
from .verify import verify_accessibility_tool
from .check_table_spans import get_table_spans_tool
from .check_reading_order import verify_reading_order_tool

__all__ = [
    "extract_elements",
    "extract_reference_links",
    "apply_annotations",
    "apply_annotations_by_bbox",
    "verify_accessibility_tool",
    "get_table_spans_tool",
    "verify_reading_order_tool",
]
