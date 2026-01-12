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
)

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
]
