"""MCP tools for PDF accessibility checking."""

from .check import (
    check_pdf_document,
    check_pdf_page_content,
    check_pdf_forms,
    check_pdf_alt_text,
    check_pdf_tables,
    check_pdf_lists,
    check_pdf_headings,
    check_pdf_reading_order,
    check_pdf_all,
    check_pdf_link_urls,
)
from .check_table_spans import get_table_spans_tool
from .check_visual_reading_order import verify_visual_reading_order

__all__ = [
    "check_pdf_document",
    "check_pdf_page_content",
    "check_pdf_forms",
    "check_pdf_alt_text",
    "check_pdf_tables",
    "check_pdf_lists",
    "check_pdf_headings",
    "check_pdf_reading_order",
    "check_pdf_all",
    "check_pdf_link_urls",
    "get_table_spans_tool",
    "verify_visual_reading_order",
]
