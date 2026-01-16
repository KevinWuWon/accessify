"""Text output formatting for PDF structure tree."""

from __future__ import annotations

import json
from typing import Any


def format_value(value: Any, max_length: int = 200) -> str:
    """Format a value for display, truncating if too long."""
    if value is None:
        return "(none)"
    if isinstance(value, str):
        if len(value) > max_length:
            return f'"{value[:max_length]}..." ({len(value)} chars)'
        return f'"{value}"'
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        if not value:
            return "[]"
        formatted = json.dumps(value, ensure_ascii=False)
        if len(formatted) > max_length:
            return f"{formatted[:max_length]}... ({len(value)} items)"
        return formatted
    if isinstance(value, dict):
        if not value:
            return "{}"
        formatted = json.dumps(value, ensure_ascii=False, indent=2)
        if len(formatted) > max_length:
            return f"{formatted[:max_length]}... ({len(value)} keys)"
        return formatted
    return str(value)


def format_struct_tree_root_metadata(metadata: dict) -> str:
    """Format StructTreeRoot metadata as text."""
    lines = []
    lines.append("--- StructTreeRoot Metadata ---")

    if not metadata:
        lines.append("  (no metadata)")
        return "\n".join(lines)

    # RoleMap
    role_map = metadata.get("roleMap")
    if role_map:
        lines.append("RoleMap:")
        if isinstance(role_map, dict):
            for custom, standard in sorted(role_map.items()):
                lines.append(f"  {custom} -> {standard}")
        else:
            lines.append(f"  {format_value(role_map)}")
    else:
        lines.append("RoleMap: (none)")

    # ClassMap
    class_map = metadata.get("classMap")
    if class_map:
        lines.append("ClassMap:")
        if isinstance(class_map, dict):
            for class_name, attrs in sorted(class_map.items()):
                lines.append(f"  {class_name}: {format_value(attrs)}")
        else:
            lines.append(f"  {format_value(class_map)}")
    else:
        lines.append("ClassMap: (none)")

    # ParentTree
    parent_entries = metadata.get("parentTreeEntries")
    if parent_entries:
        lines.append(f"ParentTree: {parent_entries} entries")
    else:
        lines.append("ParentTree: (none)")

    # IDTree
    id_tree = metadata.get("idTree")
    if id_tree:
        lines.append(f"IDTree: {id_tree}")
    else:
        lines.append("IDTree: (none)")

    # Namespaces
    namespaces = metadata.get("namespaces")
    if namespaces:
        lines.append(f"Namespaces: {format_value(namespaces)}")

    # PronunciationLexicon
    pronunciation = metadata.get("pronunciationLexicon")
    if pronunciation:
        lines.append(f"PronunciationLexicon: {format_value(pronunciation)}")

    # Any raw (unknown) attributes
    for key, value in sorted(metadata.items()):
        if key.startswith("_raw_"):
            attr_name = key[5:]  # Remove "_raw_" prefix
            lines.append(f"{attr_name}: {format_value(value)}")

    return "\n".join(lines)


def format_element(element: dict, indent: str = "", is_last: bool = True) -> list[str]:
    """Format a single structure element and its children."""
    lines = []

    # Determine the connector symbols
    branch = "└── " if is_last else "├── "
    child_indent = indent + ("    " if is_last else "│   ")

    # Get tag name or type
    tag = element.get("tag", element.get("type", "?"))
    mcid = element.get("mcid")

    if element.get("type") == "MCR":
        # Marked content reference (just an MCID)
        lines.append(f"{indent}{branch}[MCR] mcid={mcid}")
        return lines

    if element.get("type") == "OBJR":
        # Object reference (link annotation reference)
        page = element.get("page", "?")
        obj_info = element.get("Obj", {})
        uri = obj_info.get("A", {}).get("URI", "") if isinstance(obj_info, dict) else ""
        if uri:
            lines.append(f"{indent}{branch}[OBJR] page={page} uri={uri}")
        else:
            lines.append(f"{indent}{branch}[OBJR] page={page}")
        return lines

    # Main element line
    lines.append(f"{indent}{branch}{tag}")

    # Collect all attributes to display (excluding children, depth, and tag)
    attrs_to_show = []
    skip_keys = {"tag", "type", "children", "depth"}

    # Priority ordering for common attributes
    priority_keys = ["page", "mcids", "title", "alt", "actualText", "lang", "id",
                     "attributes", "class", "revision", "expanded", "namespace",
                     "associatedFiles", "ref"]

    # Add priority keys first
    for key in priority_keys:
        if key in element and key not in skip_keys:
            attrs_to_show.append((key, element[key]))

    # Add remaining keys (including _raw_ keys)
    for key in sorted(element.keys()):
        if key not in skip_keys and key not in priority_keys:
            attrs_to_show.append((key, element[key]))

    # Format each attribute
    for key, value in attrs_to_show:
        attr_branch = "│   "
        display_key = key[5:] if key.startswith("_raw_") else key  # Remove _raw_ prefix
        formatted_value = format_value(value)

        # Handle multiline values
        if "\n" in formatted_value:
            value_lines = formatted_value.split("\n")
            lines.append(f"{child_indent}{attr_branch}{display_key}: {value_lines[0]}")
            for vline in value_lines[1:]:
                lines.append(f"{child_indent}{attr_branch}  {vline}")
        else:
            lines.append(f"{child_indent}{attr_branch}{display_key}: {formatted_value}")

    # Process children
    children = element.get("children", [])
    if children:
        lines.append(f"{child_indent}│")
        for i, child in enumerate(children):
            is_last_child = (i == len(children) - 1)
            child_lines = format_element(child, child_indent, is_last_child)
            lines.extend(child_lines)

    return lines


def format_structure_tree_text(
    structure_tree: list[dict],
    struct_root_metadata: dict,
    doc_metadata: dict,
    filename: str
) -> str:
    """Format the complete structure tree as text."""
    lines = []

    # Header
    lines.append("=" * 60)
    lines.append("PDF STRUCTURE TREE")
    lines.append("=" * 60)
    lines.append(f"File: {filename}")
    lines.append("")

    # Document metadata
    lines.append("--- Document Metadata ---")
    if doc_metadata:
        for key, value in sorted(doc_metadata.items()):
            lines.append(f"{key}: {format_value(value)}")
    else:
        lines.append("  (no metadata)")
    lines.append("")

    # StructTreeRoot metadata
    lines.append(format_struct_tree_root_metadata(struct_root_metadata))
    lines.append("")

    # Structure tree
    lines.append("--- Structure Tree ---")
    if not structure_tree:
        lines.append("  (no structure tree)")
    else:
        for i, element in enumerate(structure_tree):
            is_last = (i == len(structure_tree) - 1)
            element_lines = format_element(element, "", is_last)
            lines.extend(element_lines)

    lines.append("")
    lines.append("=" * 60)

    return "\n".join(lines)
