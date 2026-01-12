"""
Accessify Core - PDF accessibility processing library.

This library provides functions for extracting, annotating, and verifying
accessibility features in PDF documents.
"""

from .extraction import (
    TextElement,
    TableInfo,
    PageElements,
    extract_for_annotation,
    extract_images,
    extract_links,
    extract_tables_with_cells,
    extract_text_elements,
)

from .annotation import (
    AnnotatedElement,
    load_annotations,
    apply_accessibility,
)

from .verification import (
    verify_accessibility,
)

__all__ = [
    # Extraction
    "TextElement",
    "TableInfo",
    "PageElements",
    "extract_for_annotation",
    "extract_images",
    "extract_links",
    "extract_tables_with_cells",
    "extract_text_elements",
    # Annotation
    "AnnotatedElement",
    "load_annotations",
    "apply_accessibility",
    # Verification
    "verify_accessibility",
]

__version__ = "0.1.0"
