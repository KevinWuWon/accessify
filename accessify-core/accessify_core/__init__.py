"""
Accessify Core - PDF accessibility processing library.

This library provides functions for extracting, annotating, and verifying
accessibility features in PDF documents.
"""

from .extraction import (
    TextElement,
    TableInfo,
    PageElements,
    Word,
    PageWords,
    extract_for_annotation,
    extract_images,
    extract_links,
    extract_tables_with_cells,
    extract_text_elements,
    extract_words_flat,
)

from .annotation import (
    AnnotatedElement,
    SemanticBbox,
    load_annotations,
    apply_accessibility,
    inject_mcids_by_bbox,
    bbox_contains,
)

from .verification import (
    verify_accessibility,
)

from .checks import (
    check_document,
    check_page_content,
    check_forms,
    check_alternate_text,
    check_tables,
    check_lists,
    check_headings,
    check_reading_order,
    check_link_urls,
    run_all_checks,
)

__all__ = [
    # Extraction
    "TextElement",
    "TableInfo",
    "PageElements",
    "Word",
    "PageWords",
    "extract_for_annotation",
    "extract_images",
    "extract_links",
    "extract_tables_with_cells",
    "extract_text_elements",
    "extract_words_flat",
    # Annotation
    "AnnotatedElement",
    "SemanticBbox",
    "load_annotations",
    "apply_accessibility",
    "inject_mcids_by_bbox",
    "bbox_contains",
    # Verification
    "verify_accessibility",
    # Checks
    "check_document",
    "check_page_content",
    "check_forms",
    "check_alternate_text",
    "check_tables",
    "check_lists",
    "check_headings",
    "check_reading_order",
    "check_link_urls",
    "run_all_checks",
]

__version__ = "0.1.0"
