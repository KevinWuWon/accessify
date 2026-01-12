"""MCP tools for PDF accessibility."""

from .extract import extract_elements
from .apply import apply_annotations
from .verify import verify_accessibility_tool

__all__ = [
    "extract_elements",
    "apply_annotations",
    "verify_accessibility_tool",
]
