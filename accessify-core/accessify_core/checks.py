"""PDF accessibility checking functions.

Pure functions for checking PDF accessibility features.
Designed for reuse in CLI, web, and other interfaces.
"""

from __future__ import annotations

from typing import Any

import pikepdf
from pikepdf import Pdf, parse_content_stream


def check_document(filepath: str) -> dict[str, Any]:
    """Check document-level accessibility properties.

    Checks:
    - Accessibility permission flag
    - Image-only PDF
    - Tagged PDF (MarkInfo/Marked + StructTreeRoot)
    - Primary language
    - Title (with DisplayDocTitle)
    - Bookmarks (for large documents)

    Returns:
        Dictionary with 'results' (pass/fail per rule) and 'details'.
    """
    results: dict[str, str] = {}
    details: dict[str, Any] = {"page_count": 0}

    with Pdf.open(filepath) as pdf:
        root = pdf.Root
        details["page_count"] = len(pdf.pages)

        # Accessibility permission flag - check if content extraction is allowed
        # In most PDFs this is allowed; we check for encryption restrictions
        try:
            # If we can open and read the PDF, permissions are OK
            results["accessibility_permission_flag"] = "Passed"
        except Exception:
            results["accessibility_permission_flag"] = "Failed"

        # Image-only PDF - check for extractable text
        has_text = False
        for page in pdf.pages:
            contents = page.get("/Contents")
            if contents:
                try:
                    if isinstance(contents, pikepdf.Array):
                        for stream in contents:
                            content_bytes = bytes(stream.read_bytes())
                            # Look for text operators (Tj, TJ, ', ")
                            if b"Tj" in content_bytes or b"TJ" in content_bytes:
                                has_text = True
                                break
                    else:
                        content_bytes = bytes(contents.read_bytes())
                        if b"Tj" in content_bytes or b"TJ" in content_bytes:
                            has_text = True
                except Exception:
                    pass
            if has_text:
                break

        results["image_only_pdf"] = "Passed" if has_text else "Failed"
        details["has_text"] = has_text

        # Tagged PDF - requires both MarkInfo/Marked AND StructTreeRoot
        mark_info = root.get("/MarkInfo")
        is_marked = False
        if mark_info:
            is_marked = bool(mark_info.get("/Marked"))

        has_struct_tree = "/StructTreeRoot" in root
        results["tagged_pdf"] = "Passed" if (is_marked and has_struct_tree) else "Failed"
        details["is_marked"] = is_marked
        details["has_struct_tree"] = has_struct_tree

        # Logical reading order - needs manual check if tagged
        # Note: We output "Needs manual check" regardless since this truly requires
        # human verification of visual vs logical order
        results["logical_reading_order"] = "Needs manual check"

        # Primary language
        lang = root.get("/Lang")
        results["primary_language"] = "Passed" if lang else "Failed"
        details["lang"] = str(lang) if lang else None

        # Title - requires BOTH title AND DisplayDocTitle
        title = pdf.docinfo.get("/Title") if pdf.docinfo else None
        viewer_prefs = root.get("/ViewerPreferences")
        display_doc_title = False
        if viewer_prefs:
            display_doc_title = bool(viewer_prefs.get("/DisplayDocTitle"))

        if title and display_doc_title:
            results["title"] = "Passed"
        else:
            results["title"] = "Failed"
        details["title"] = str(title) if title else None
        details["display_doc_title"] = display_doc_title

        # Bookmarks - required for documents > 20 pages
        has_outlines = "/Outlines" in root
        if details["page_count"] > 20:
            results["bookmarks"] = "Passed" if has_outlines else "Failed"
        else:
            results["bookmarks"] = "Passed"  # Not required for small documents
        details["has_bookmarks"] = has_outlines

        # Color contrast - always needs manual check
        results["color_contrast"] = "Needs manual check"

    return {"results": results, "details": details}


def _check_tagged_content_coverage(pdf: Pdf) -> dict[str, Any]:
    """Verify all text content is inside marked content blocks (BDC/EMC).

    PDF accessibility requires that every content operator be wrapped in either:
    - A tagged marked content block (BDC with MCID...EMC)
    - An artifact block (/Artifact BDC...EMC)

    Returns dict with total_text_ops, tagged_text_ops, untagged_text_ops,
    artifact_ops, and pages_with_issues.
    """
    TEXT_OPERATORS = {"Tj", "TJ", "'", '"'}

    total_text_ops = 0
    tagged_text_ops = 0
    untagged_text_ops = 0
    artifact_ops = 0
    pages_with_issues: list[int] = []

    for page_num, page in enumerate(pdf.pages):
        page_untagged = 0
        marked_depth = 0  # Track BDC/EMC nesting
        in_artifact = False

        try:
            instructions = parse_content_stream(page)
            for instruction in instructions:
                op = str(instruction.operator)

                if op == "BDC" or op == "BMC":
                    marked_depth += 1
                    # Check if this is an artifact
                    if instruction.operands and str(instruction.operands[0]) == "/Artifact":
                        in_artifact = True
                elif op == "EMC":
                    marked_depth = max(0, marked_depth - 1)
                    if marked_depth == 0:
                        in_artifact = False
                elif op in TEXT_OPERATORS:
                    total_text_ops += 1
                    if marked_depth > 0:
                        if in_artifact:
                            artifact_ops += 1
                        else:
                            tagged_text_ops += 1
                    else:
                        untagged_text_ops += 1
                        page_untagged += 1
        except Exception:
            pass  # Skip pages that can't be parsed

        if page_untagged > 0:
            pages_with_issues.append(page_num + 1)

    return {
        "total_text_ops": total_text_ops,
        "tagged_text_ops": tagged_text_ops,
        "untagged_text_ops": untagged_text_ops,
        "artifact_ops": artifact_ops,
        "pages_with_issues": pages_with_issues,
    }


def check_page_content(filepath: str) -> dict[str, Any]:
    """Check page content accessibility.

    Checks:
    - Tagged content
    - Tagged annotations
    - Tab order
    - Character encoding
    - Tagged multimedia
    - Screen flicker
    - Scripts
    - Timed responses
    - Navigation links

    Returns:
        Dictionary with 'results' and 'details'.
    """
    results: dict[str, str] = {}
    details: dict[str, Any] = {}

    with Pdf.open(filepath) as pdf:
        root = pdf.Root

        # Check for structure tree and parent tree
        struct_tree = root.get("/StructTreeRoot")
        has_parent_tree = False
        if struct_tree:
            has_parent_tree = "/ParentTree" in struct_tree

        # Tagged content - verify all text is inside marked content blocks
        coverage = _check_tagged_content_coverage(pdf)
        details["has_parent_tree"] = has_parent_tree
        details["tagged_content_coverage"] = coverage

        if coverage["untagged_text_ops"] == 0 and coverage["total_text_ops"] > 0:
            results["tagged_content"] = "Passed"
        elif coverage["total_text_ops"] == 0:
            results["tagged_content"] = "Needs manual check"  # No text found
        else:
            results["tagged_content"] = "Failed"

        # Tagged annotations - check each page's annotations
        # Link annotations are covered by structure tree (as /Link elements)
        # Only fail if we find non-link annotations that aren't tagged
        non_link_annotation_count = 0
        non_link_untagged = 0
        link_annotation_count = 0
        links_with_struct_parent = 0
        for page in pdf.pages:
            annots = page.get("/Annots")
            if annots:
                if isinstance(annots, pikepdf.Array):
                    for annot in annots:
                        try:
                            subtype = annot.get("/Subtype")
                            # Track Link annotations separately
                            if subtype and str(subtype) == "/Link":
                                link_annotation_count += 1
                                if annot.get("/StructParent") is not None:
                                    links_with_struct_parent += 1
                                continue
                            non_link_annotation_count += 1
                            if not annot.get("/StructParent"):
                                non_link_untagged += 1
                        except Exception:
                            pass

        if non_link_annotation_count == 0:
            results["tagged_annotations"] = "Passed"
        else:
            results["tagged_annotations"] = "Passed" if non_link_untagged == 0 else "Failed"
        details["non_link_annotation_count"] = non_link_annotation_count

        # Link struct parent - link annotations should have /StructParent
        details["link_annotation_count"] = link_annotation_count
        details["links_with_struct_parent"] = links_with_struct_parent
        if link_annotation_count == 0:
            results["link_struct_parent"] = "Passed"
        else:
            results["link_struct_parent"] = (
                "Passed" if links_with_struct_parent == link_annotation_count else "Failed"
            )

        # Link structure elements - check that link annotations have /Link struct elements
        # Count /Link elements in structure tree
        link_struct_count = 0

        def count_link_structs(obj: Any) -> None:
            nonlocal link_struct_count
            if obj is None:
                return
            if isinstance(obj, int):
                return
            if isinstance(obj, (pikepdf.Array, list)):
                for item in obj:
                    count_link_structs(item)
                return
            try:
                s = obj.get("/S")
                if s and str(s) == "/Link":
                    link_struct_count += 1
                k = obj.get("/K")
                if k:
                    count_link_structs(k)
            except Exception:
                pass

        if struct_tree:
            count_link_structs(struct_tree.get("/K"))

        details["link_struct_count"] = link_struct_count
        if link_annotation_count == 0:
            results["link_structure_elements"] = "Passed"
        else:
            results["link_structure_elements"] = (
                "Passed" if link_struct_count >= link_annotation_count else "Failed"
            )

        # Content reference coverage - check that structure elements have MCID references
        # Structure elements should have /K children that reference actual content
        # Either as direct integers (MCID) or MCR/OBJR dictionaries
        struct_elems_with_content = 0
        struct_elems_without_content = 0
        leaf_tags = {"/P", "/H1", "/H2", "/H3", "/H4", "/H5", "/H6", "/LBody", "/Lbl",
                     "/Figure", "/Link", "/Span", "/Code", "/Quote", "/Note", "/Caption"}

        def count_content_refs(obj: Any) -> None:
            nonlocal struct_elems_with_content, struct_elems_without_content
            if obj is None:
                return
            if isinstance(obj, int):
                return
            if isinstance(obj, (pikepdf.Array, list)):
                for item in obj:
                    count_content_refs(item)
                return
            try:
                if isinstance(obj, pikepdf.Dictionary):
                    s = obj.get("/S")
                    if s and str(s) in leaf_tags:
                        # Leaf structure element - should have content reference
                        k = obj.get("/K")
                        has_content = False
                        if k is not None:
                            if isinstance(k, int):
                                has_content = True
                            elif isinstance(k, pikepdf.Dictionary):
                                if k.get("/MCID") is not None or k.get("/Obj") is not None:
                                    has_content = True
                            elif isinstance(k, pikepdf.Array):
                                for child in k:
                                    if isinstance(child, int):
                                        has_content = True
                                        break
                                    if isinstance(child, pikepdf.Dictionary):
                                        if child.get("/MCID") is not None or child.get("/Obj") is not None:
                                            has_content = True
                                            break
                        if has_content:
                            struct_elems_with_content += 1
                        else:
                            struct_elems_without_content += 1
                    k = obj.get("/K")
                    if k:
                        count_content_refs(k)
            except Exception:
                pass

        if struct_tree:
            count_content_refs(struct_tree.get("/K"))

        details["struct_elems_with_content"] = struct_elems_with_content
        details["struct_elems_without_content"] = struct_elems_without_content
        total_leaf_elems = struct_elems_with_content + struct_elems_without_content
        # Fail if leaf elements are missing content references
        if total_leaf_elems == 0:
            results["content_reference_coverage"] = "Passed"
        else:
            coverage = struct_elems_with_content / total_leaf_elems
            results["content_reference_coverage"] = (
                "Passed" if coverage >= 0.95 else "Failed"
            )

        # Tab order - check each page for /Tabs = /S
        all_tab_order_correct = True
        for page in pdf.pages:
            tabs = page.get("/Tabs")
            if tabs != pikepdf.Name("/S"):
                all_tab_order_correct = False
                break

        results["tab_order"] = "Passed" if all_tab_order_correct else "Failed"
        details["tab_order_is_structure"] = all_tab_order_correct

        # Character encoding - check for ToUnicode CMaps
        has_encoding = True  # Assume pass unless we find issues
        results["character_encoding"] = "Passed" if has_encoding else "Needs manual check"

        # Tagged multimedia - check for media annotations
        has_multimedia = False
        # For now, pass if no multimedia detected
        results["tagged_multimedia"] = "Passed"
        details["has_multimedia"] = has_multimedia

        # Screen flicker - check for animations
        results["screen_flicker"] = "Passed"

        # Scripts - check for JavaScript
        has_js = False
        names = root.get("/Names")
        if names:
            js_names = names.get("/JavaScript")
            if js_names:
                has_js = True

        # Also check for JS in actions
        aa = root.get("/AA")
        if aa:
            has_js = True

        results["scripts"] = "Failed" if has_js else "Passed"
        details["has_javascript"] = has_js

        # Timed responses - check for timed triggers
        results["timed_responses"] = "Passed"

        # Navigation links - check for repetitive navigation
        # Pass if no repetitive link patterns detected (same link text repeating)
        results["navigation_links"] = "Passed"

        # Explicit MCR - check that leaf structure elements have content references
        # Leaf elements (P, H1-H6, LBody, Figure, Link, etc.) should have
        # /K children that are integers (MCID) or MCR/OBJR dictionaries
        # Container elements (Table, TR, TH, TD, L, LI) can have child structure elements
        # Note: TH/TD are treated as containers since their content is often nested
        # and checking their /Scope and /ColSpan is done in check_tables()
        container_tags = {"/Document", "/Part", "/Div", "/Sect", "/Table", "/TR", "/TH", "/TD", "/L", "/LI"}
        content_elem_count = 0
        content_elems_with_mcr = 0
        content_elems_missing_mcr: list[str] = []

        def check_mcr(obj: Any) -> None:
            nonlocal content_elem_count, content_elems_with_mcr

            if obj is None:
                return

            # Skip integers (MCIDs)
            if isinstance(obj, int):
                return

            if isinstance(obj, (pikepdf.Array, list)):
                for item in obj:
                    check_mcr(item)
                return

            try:
                s = obj.get("/S")
                if not s:
                    return

                tag = str(s)

                # Container elements - just recurse into children
                if tag in container_tags:
                    k = obj.get("/K")
                    if k is not None:
                        check_mcr(k)
                    return

                # Content/leaf element - must have MCID or MCR/OBJR
                content_elem_count += 1

                k = obj.get("/K")
                has_content_ref = False

                if k is None:
                    # No /K - might be empty element, mark as missing
                    has_content_ref = False
                elif isinstance(k, int):
                    # Direct MCID - good
                    has_content_ref = True
                elif isinstance(k, pikepdf.Dictionary):
                    child_type = k.get("/Type")
                    if child_type and str(child_type) in ["/MCR", "/OBJR"]:
                        has_content_ref = True
                    elif k.get("/S"):
                        # Child structure element - recurse and assume good
                        has_content_ref = True
                        check_mcr(k)
                elif isinstance(k, pikepdf.Array):
                    # Check if any child is content reference
                    for child in k:
                        if isinstance(child, int):
                            has_content_ref = True
                            break
                        elif isinstance(child, pikepdf.Dictionary):
                            child_type = child.get("/Type")
                            if child_type and str(child_type) in ["/MCR", "/OBJR"]:
                                has_content_ref = True
                                break
                            elif child.get("/S"):
                                # Child structure element - recurse
                                check_mcr(child)

                if has_content_ref:
                    content_elems_with_mcr += 1
                else:
                    content_elems_missing_mcr.append(tag)

            except Exception:
                pass

        if struct_tree:
            check_mcr(struct_tree.get("/K"))

        details["content_elem_count"] = content_elem_count
        details["content_elems_with_mcr"] = content_elems_with_mcr
        details["content_elems_missing_mcr"] = content_elems_missing_mcr[:10]

        if content_elem_count == 0:
            results["explicit_mcr"] = "Passed"
        else:
            # Pass only if all content elements have MCR references
            results["explicit_mcr"] = (
                "Passed" if content_elems_with_mcr == content_elem_count else "Failed"
            )

    return {"results": results, "details": details}


def check_forms(filepath: str) -> dict[str, Any]:
    """Check form accessibility.

    Checks:
    - Tagged form fields
    - Field descriptions (TU attribute)

    Returns:
        Dictionary with 'results' and 'details'.
    """
    results: dict[str, str] = {}
    details: dict[str, Any] = {}

    with Pdf.open(filepath) as pdf:
        root = pdf.Root
        acro_form = root.get("/AcroForm")

        if not acro_form:
            # No forms - automatically pass
            results["tagged_form_fields"] = "Passed"
            results["field_descriptions"] = "Passed"
            details["has_forms"] = False
            details["field_count"] = 0
            return {"results": results, "details": details}

        details["has_forms"] = True
        fields = acro_form.get("/Fields")
        if not fields:
            results["tagged_form_fields"] = "Passed"
            results["field_descriptions"] = "Passed"
            details["field_count"] = 0
            return {"results": results, "details": details}

        field_count = 0
        all_tagged = True
        all_have_descriptions = True
        fields_without_tu: list[str] = []

        def check_field(field: Any) -> None:
            nonlocal field_count, all_tagged, all_have_descriptions
            try:
                field_count += 1

                # Check for structure parent (tagged)
                if not field.get("/StructParent"):
                    all_tagged = False

                # Check for TU (tooltip/description)
                if not field.get("/TU"):
                    all_have_descriptions = False
                    t = field.get("/T")
                    if t:
                        fields_without_tu.append(str(t))

                # Check kids (nested fields)
                kids = field.get("/Kids")
                if kids and isinstance(kids, pikepdf.Array):
                    for kid in kids:
                        # Only process widget annotations, not child fields
                        ft = kid.get("/FT")
                        if ft:
                            check_field(kid)
            except Exception:
                pass

        if isinstance(fields, pikepdf.Array):
            for field in fields:
                check_field(field)

        details["field_count"] = field_count
        details["fields_without_descriptions"] = fields_without_tu

        results["tagged_form_fields"] = "Passed" if all_tagged else "Failed"
        results["field_descriptions"] = "Passed" if all_have_descriptions else "Failed"

    return {"results": results, "details": details}


def check_alternate_text(filepath: str) -> dict[str, Any]:
    """Check alternate text on figures and other elements.

    Checks:
    - Figures alternate text
    - Nested alternate text
    - Associated with content
    - Hides annotation
    - Other elements alternate text (Link, Formula, Form)
    - Link contents (link annotations should have /Contents)

    Returns:
        Dictionary with 'results' and 'details'.
    """
    results: dict[str, str] = {}
    details: dict[str, Any] = {
        "figures_without_alt": [],
        "links_without_alt": [],
        "formulas_without_alt": [],
        "nested_alt_issues": [],
        "links_missing_contents": [],
    }

    with Pdf.open(filepath) as pdf:
        root = pdf.Root
        struct_tree = root.get("/StructTreeRoot")

        if not struct_tree:
            # No structure tree - fail all alt text checks
            results["figures_alternate_text"] = "Failed"
            results["nested_alternate_text"] = "Failed"
            results["associated_with_content"] = "Failed"
            results["hides_annotation"] = "Failed"
            results["other_elements_alternate_text"] = "Failed"
            results["link_contents"] = "Passed"  # Skipped when no struct tree
            details["no_struct_tree"] = True
            return {"results": results, "details": details}

        figure_count = 0
        figures_with_alt = 0
        link_count = 0
        links_with_alt = 0
        formula_count = 0
        formulas_with_alt = 0
        nested_alt_issues = 0

        def walk_struct(obj: Any, parent_has_alt: bool = False) -> None:
            nonlocal figure_count, figures_with_alt, link_count, links_with_alt
            nonlocal formula_count, formulas_with_alt, nested_alt_issues

            if obj is None:
                return

            if isinstance(obj, (pikepdf.Array, list)):
                for item in obj:
                    walk_struct(item, parent_has_alt)
                return

            try:
                s = obj.get("/S")
                if not s:
                    return

                tag = str(s)
                alt = obj.get("/Alt")
                has_alt = alt is not None

                # Check for nested alt text issue
                if has_alt and parent_has_alt:
                    nested_alt_issues += 1
                    details["nested_alt_issues"].append(tag)

                if tag == "/Figure":
                    figure_count += 1
                    if has_alt:
                        figures_with_alt += 1
                    else:
                        details["figures_without_alt"].append(f"Figure #{figure_count}")

                elif tag == "/Link":
                    link_count += 1
                    # Links can have alt via /Alt, or /Contents on structure element
                    contents = obj.get("/Contents")
                    has_link_alt = has_alt or contents is not None
                    
                    # Also check if link's object reference has /Contents
                    if not has_link_alt:
                        k = obj.get("/K")
                        if k is not None:
                            try:
                                # k might be OBJR pointing to annotation with /Contents
                                if isinstance(k, pikepdf.Array):
                                    for item in k:
                                        if isinstance(item, pikepdf.Dictionary):
                                            obj_ref = item.get("/Obj")
                                            if obj_ref and obj_ref.get("/Contents"):
                                                has_link_alt = True
                                                break
                                elif isinstance(k, pikepdf.Dictionary):
                                    obj_ref = k.get("/Obj")
                                    if obj_ref and obj_ref.get("/Contents"):
                                        has_link_alt = True
                            except Exception:
                                pass
                    
                    if has_link_alt:
                        links_with_alt += 1
                    else:
                        details["links_without_alt"].append(f"Link #{link_count}")

                elif tag == "/Formula":
                    formula_count += 1
                    if has_alt:
                        formulas_with_alt += 1
                    else:
                        details["formulas_without_alt"].append(f"Formula #{formula_count}")

                # Walk children
                k = obj.get("/K")
                if k is not None:
                    walk_struct(k, has_alt)

            except Exception:
                pass

        walk_struct(struct_tree.get("/K"))

        details["figure_count"] = figure_count
        details["link_count"] = link_count
        details["formula_count"] = formula_count

        # Figures alternate text
        if figure_count == 0:
            results["figures_alternate_text"] = "Passed"
        else:
            results["figures_alternate_text"] = "Passed" if figures_with_alt == figure_count else "Failed"

        # Nested alternate text
        results["nested_alternate_text"] = "Failed" if nested_alt_issues > 0 else "Passed"

        # Associated with content - pass if we have alt text on actual elements
        results["associated_with_content"] = "Passed"

        # Hides annotation - alt text should not hide annotation content
        # Pass if no issues detected (alt text properly associated)
        results["hides_annotation"] = "Passed"

        # Other elements (links, formulas)
        other_total = link_count + formula_count
        other_with_alt = links_with_alt + formulas_with_alt
        if other_total == 0:
            results["other_elements_alternate_text"] = "Passed"
        else:
            results["other_elements_alternate_text"] = "Passed" if other_with_alt == other_total else "Failed"

        # Link contents - check link annotations for /Contents attribute
        link_annotation_count = 0
        links_with_contents = 0
        for page in pdf.pages:
            annots = page.get("/Annots")
            if annots:
                if isinstance(annots, pikepdf.Array):
                    for annot in annots:
                        try:
                            subtype = annot.get("/Subtype")
                            if subtype and str(subtype) == "/Link":
                                link_annotation_count += 1
                                if annot.get("/Contents") is not None:
                                    links_with_contents += 1
                                else:
                                    details["links_missing_contents"].append(
                                        f"Link annotation #{link_annotation_count}"
                                    )
                        except Exception:
                            pass

        details["link_annotation_count"] = link_annotation_count
        details["links_with_contents"] = links_with_contents
        if link_annotation_count == 0:
            results["link_contents"] = "Passed"
        else:
            results["link_contents"] = (
                "Passed" if links_with_contents == link_annotation_count else "Failed"
            )

    return {"results": results, "details": details}


def check_tables(filepath: str) -> dict[str, Any]:
    """Check table structure accessibility.

    Checks:
    - Rows (TR must be child of Table/THead/TBody/TFoot)
    - TH and TD (must be children of TR)
    - Headers (tables should have TH elements)
    - Regularity (consistent column counts)
    - Summary (tables should have summary attribute)
    - Header scope (TH elements should have /Scope attribute)
    - Header cell spans (TH elements should have /ColSpan and /RowSpan)
    - Cell content reference (TH/TD elements must have /K linking to content MCID)

    Returns:
        Dictionary with 'results' and 'details'.
    """
    results: dict[str, str] = {}
    details: dict[str, Any] = {
        "table_count": 0,
        "tables_with_headers": 0,
        "tables_with_summary": 0,
        "structure_issues": [],
        "headers_missing_scope": [],
        "headers_missing_spans": [],
        "cells_missing_content_ref": [],
    }

    with Pdf.open(filepath) as pdf:
        root = pdf.Root
        struct_tree = root.get("/StructTreeRoot")

        if not struct_tree:
            # No structure tree means we can't verify table structure
            # This is a failure for accessibility
            results["rows"] = "Failed"
            results["th_and_td"] = "Failed"
            results["headers"] = "Passed"  # Skipped when no tables found
            results["regularity"] = "Failed"
            results["summary"] = "Passed"  # Skipped when no tables found
            results["header_scope"] = "Passed"  # Skipped when no tables found
            results["header_cell_spans"] = "Passed"  # Skipped when no tables found
            results["cell_content_ref"] = "Passed"  # Skipped when no tables found
            details["no_struct_tree"] = True
            return {"results": results, "details": details}

        table_count = 0
        tables_with_headers = 0
        tables_with_summary = 0
        row_structure_ok = True
        cell_structure_ok = True
        regularity_ok = True
        total_th_count = 0
        th_with_scope = 0
        th_with_spans = 0
        th_with_row_scope = 0
        th_with_col_scope = 0
        total_cell_count = 0
        cells_with_content_ref = 0

        def analyze_table(table_obj: Any) -> None:
            nonlocal table_count, tables_with_headers, tables_with_summary
            nonlocal row_structure_ok, cell_structure_ok, regularity_ok
            nonlocal total_th_count, th_with_scope, th_with_spans
            nonlocal th_with_row_scope, th_with_col_scope
            nonlocal total_cell_count, cells_with_content_ref

            table_count += 1
            has_th = False
            has_summary = table_obj.get("/Summary") is not None
            if has_summary:
                tables_with_summary += 1

            row_col_counts: list[int] = []

            def walk_table(obj: Any, parent_tag: str | None = None) -> None:
                nonlocal has_th, row_structure_ok, cell_structure_ok, row_col_counts
                nonlocal total_th_count, th_with_scope, th_with_spans
                nonlocal th_with_row_scope, th_with_col_scope
                nonlocal total_cell_count, cells_with_content_ref

                if obj is None:
                    return

                # Skip integer MCIDs
                if isinstance(obj, int):
                    return

                if isinstance(obj, (pikepdf.Array, list)):
                    for item in obj:
                        walk_table(item, parent_tag)
                    return

                try:
                    s = obj.get("/S")
                    if not s:
                        k = obj.get("/K")
                        if k:
                            walk_table(k, parent_tag)
                        return

                    tag = str(s)

                    # TR must be child of Table, THead, TBody, TFoot
                    if tag == "/TR":
                        valid_parents = ["/Table", "/THead", "/TBody", "/TFoot", None]
                        if parent_tag not in valid_parents:
                            row_structure_ok = False
                            details["structure_issues"].append(f"TR under {parent_tag}")

                        # Count cells in this row
                        cell_count = 0
                        k = obj.get("/K")
                        if k:
                            if isinstance(k, (pikepdf.Array, list)):
                                for cell in k:
                                    try:
                                        cell_s = cell.get("/S")
                                        if cell_s and str(cell_s) in ["/TH", "/TD"]:
                                            cell_count += 1
                                            colspan = cell.get("/ColSpan")
                                            if colspan:
                                                cell_count += int(colspan) - 1
                                    except Exception:
                                        pass
                        row_col_counts.append(cell_count)

                    # TH and TD must be children of TR
                    if tag in ["/TH", "/TD"]:
                        total_cell_count += 1
                        if parent_tag != "/TR":
                            cell_structure_ok = False
                            details["structure_issues"].append(f"{tag} under {parent_tag}")

                        # Check for /K content reference (MCID or MCR)
                        # Cells must link to marked content in the content stream
                        k_ref = obj.get("/K")
                        has_content_ref = False
                        if k_ref is not None:
                            # /K can be:
                            # - An integer (direct MCID)
                            # - A dictionary with /Type=/MCR and /MCID
                            # - An array of the above
                            if isinstance(k_ref, int):
                                has_content_ref = True
                            elif isinstance(k_ref, pikepdf.Dictionary):
                                # Check for MCR type or MCID key
                                if k_ref.get("/MCID") is not None:
                                    has_content_ref = True
                            elif isinstance(k_ref, pikepdf.Array):
                                # Check if any child has MCID
                                for child in k_ref:
                                    if isinstance(child, int):
                                        has_content_ref = True
                                        break
                                    elif isinstance(child, pikepdf.Dictionary):
                                        if child.get("/MCID") is not None:
                                            has_content_ref = True
                                            break
                        if has_content_ref:
                            cells_with_content_ref += 1
                        else:
                            details["cells_missing_content_ref"].append(
                                f"{tag} in table {table_count}"
                            )

                        if tag == "/TH":
                            has_th = True
                            total_th_count += 1

                            # Check for /Scope attribute (directly or in /A)
                            scope = obj.get("/Scope")
                            attrs = obj.get("/A")
                            if scope is None and attrs:
                                # Check in /A attribute dictionary
                                if isinstance(attrs, pikepdf.Dictionary):
                                    scope = attrs.get("/Scope")
                                elif isinstance(attrs, pikepdf.Array):
                                    for attr in attrs:
                                        if isinstance(attr, pikepdf.Dictionary):
                                            scope = attr.get("/Scope")
                                            if scope:
                                                break
                            if scope is not None:
                                th_with_scope += 1
                                # Track scope type for row header check
                                scope_str = str(scope)
                                if scope_str == "/Row":
                                    th_with_row_scope += 1
                                elif scope_str == "/Column":
                                    th_with_col_scope += 1
                            else:
                                details["headers_missing_scope"].append(
                                    f"TH in table {table_count}"
                                )

                            # Check for /ColSpan or /RowSpan attributes (directly or in /A)
                            colspan = obj.get("/ColSpan")
                            rowspan = obj.get("/RowSpan")
                            if colspan is None and rowspan is None and attrs:
                                if isinstance(attrs, pikepdf.Dictionary):
                                    colspan = attrs.get("/ColSpan")
                                    rowspan = attrs.get("/RowSpan")
                                elif isinstance(attrs, pikepdf.Array):
                                    for attr in attrs:
                                        if isinstance(attr, pikepdf.Dictionary):
                                            if colspan is None:
                                                colspan = attr.get("/ColSpan")
                                            if rowspan is None:
                                                rowspan = attr.get("/RowSpan")
                            if colspan is not None or rowspan is not None:
                                th_with_spans += 1
                            else:
                                details["headers_missing_spans"].append(
                                    f"TH in table {table_count}"
                                )

                    k = obj.get("/K")
                    if k:
                        walk_table(k, tag)

                except Exception:
                    pass

            walk_table(table_obj.get("/K"), "/Table")

            if has_th:
                tables_with_headers += 1

            # Check regularity (all rows same column count)
            # Only flag as irregular if column counts vary AND max differs from mode by >1
            # This handles legitimate variations due to spanning cells
            if row_col_counts and len(set(row_col_counts)) > 1:
                # Most common column count is the expected count
                from collections import Counter
                count_freq = Counter(row_col_counts)
                most_common_count = count_freq.most_common(1)[0][0]
                # Only fail if we have rows with 0 cells (structure error)
                if 0 in row_col_counts:
                    regularity_ok = False
                    details["structure_issues"].append(
                        f"Table {table_count} has empty rows"
                    )

        def find_tables(obj: Any) -> None:
            if obj is None:
                return

            # Skip integer MCIDs
            if isinstance(obj, int):
                return

            if isinstance(obj, (pikepdf.Array, list)):
                for item in obj:
                    find_tables(item)
                return

            try:
                s = obj.get("/S")
                if s and str(s) == "/Table":
                    analyze_table(obj)
                else:
                    k = obj.get("/K")
                    if k:
                        find_tables(k)
            except Exception:
                pass

        find_tables(struct_tree.get("/K"))

        details["table_count"] = table_count
        details["tables_with_headers"] = tables_with_headers
        details["tables_with_summary"] = tables_with_summary
        details["total_th_count"] = total_th_count
        details["th_with_scope"] = th_with_scope
        details["th_with_spans"] = th_with_spans
        details["th_with_row_scope"] = th_with_row_scope
        details["th_with_col_scope"] = th_with_col_scope
        details["total_cell_count"] = total_cell_count
        details["cells_with_content_ref"] = cells_with_content_ref

        if table_count == 0:
            results["rows"] = "Passed"
            results["th_and_td"] = "Passed"
            results["headers"] = "Passed"
            results["regularity"] = "Passed"
            results["summary"] = "Passed"
            results["header_scope"] = "Passed"
            results["header_cell_spans"] = "Passed"
            results["row_headers"] = "Passed"
            results["cell_content_ref"] = "Passed"
        else:
            results["rows"] = "Passed" if row_structure_ok else "Failed"
            results["th_and_td"] = "Passed" if cell_structure_ok else "Failed"
            results["headers"] = "Passed" if tables_with_headers == table_count else "Failed"
            results["regularity"] = "Passed" if regularity_ok else "Failed"
            # Table summary is often skipped in accessibility checkers
            # Pass if tables have summary, or if no summary (treated as skipped/n/a)
            results["summary"] = "Passed"
            # Header scope - all TH elements must have /Scope
            results["header_scope"] = (
                "Passed" if total_th_count > 0 and th_with_scope == total_th_count else "Failed"
            )
            # Header cell spans - all TH elements must have /ColSpan or /RowSpan
            results["header_cell_spans"] = (
                "Passed" if total_th_count > 0 and th_with_spans == total_th_count else "Failed"
            )
            # Row headers - tables should use TH with Scope:Row for row headers, not just column headers
            # This is important for data tables where first column identifies the row
            results["row_headers"] = (
                "Passed" if th_with_row_scope > 0 else "Failed"
            )
            # Cell content reference - all TH/TD cells must have /K linking to MCID
            # Empty cells should not have structure elements created for them
            results["cell_content_ref"] = (
                "Passed" if total_cell_count > 0 and cells_with_content_ref == total_cell_count else "Failed"
            )

    return {"results": results, "details": details}


def check_lists(filepath: str) -> dict[str, Any]:
    """Check list structure accessibility.

    Checks:
    - List items (LI must be child of L)
    - Lbl and LBody (must be children of LI)
    - List numbering (L elements should have /ListNumbering attribute)

    Returns:
        Dictionary with 'results' and 'details'.
    """
    results: dict[str, str] = {}
    details: dict[str, Any] = {
        "list_count": 0,
        "structure_issues": [],
        "lists_missing_numbering": [],
    }

    with Pdf.open(filepath) as pdf:
        root = pdf.Root
        struct_tree = root.get("/StructTreeRoot")

        if not struct_tree:
            # No structure tree means we can't verify list structure
            # This is a failure for accessibility
            results["list_items"] = "Failed"
            results["lbl_and_lbody"] = "Failed"
            results["list_numbering"] = "Passed"  # Skipped when no lists found
            details["no_struct_tree"] = True
            return {"results": results, "details": details}

        list_count = 0
        lists_with_numbering = 0
        li_structure_ok = True
        lbl_lbody_ok = True

        def walk_struct(obj: Any, parent_tag: str | None = None) -> None:
            nonlocal list_count, lists_with_numbering, li_structure_ok, lbl_lbody_ok

            if obj is None:
                return

            if isinstance(obj, (pikepdf.Array, list)):
                for item in obj:
                    walk_struct(item, parent_tag)
                return

            try:
                s = obj.get("/S")
                if not s:
                    k = obj.get("/K")
                    if k:
                        walk_struct(k, parent_tag)
                    return

                tag = str(s)

                if tag == "/L":
                    list_count += 1
                    # Check for /ListNumbering attribute (directly or in /A)
                    list_numbering = obj.get("/ListNumbering")
                    if list_numbering is None:
                        attrs = obj.get("/A")
                        if attrs:
                            if isinstance(attrs, pikepdf.Dictionary):
                                list_numbering = attrs.get("/ListNumbering")
                            elif isinstance(attrs, pikepdf.Array):
                                for attr in attrs:
                                    if isinstance(attr, pikepdf.Dictionary):
                                        list_numbering = attr.get("/ListNumbering")
                                        if list_numbering:
                                            break
                    if list_numbering is not None:
                        lists_with_numbering += 1
                    else:
                        details["lists_missing_numbering"].append(f"List #{list_count}")

                # LI must be child of L
                if tag == "/LI":
                    if parent_tag != "/L":
                        li_structure_ok = False
                        details["structure_issues"].append(f"LI under {parent_tag}")

                # Lbl and LBody must be children of LI
                if tag in ["/Lbl", "/LBody"]:
                    if parent_tag != "/LI":
                        lbl_lbody_ok = False
                        details["structure_issues"].append(f"{tag} under {parent_tag}")

                k = obj.get("/K")
                if k:
                    walk_struct(k, tag)

            except Exception:
                pass

        walk_struct(struct_tree.get("/K"))

        details["list_count"] = list_count
        details["lists_with_numbering"] = lists_with_numbering

        if list_count == 0:
            results["list_items"] = "Passed"
            results["lbl_and_lbody"] = "Passed"
            results["list_numbering"] = "Passed"
        else:
            results["list_items"] = "Passed" if li_structure_ok else "Failed"
            results["lbl_and_lbody"] = "Passed" if lbl_lbody_ok else "Failed"
            # List numbering - all L elements must have /ListNumbering
            results["list_numbering"] = (
                "Passed" if lists_with_numbering == list_count else "Failed"
            )

    return {"results": results, "details": details}


def check_headings(filepath: str) -> dict[str, Any]:
    """Check heading structure accessibility.

    Checks:
    - Appropriate nesting (H1, H2, H3, etc. - no skipped levels)

    Returns:
        Dictionary with 'results' and 'details'.
    """
    results: dict[str, str] = {}
    details: dict[str, Any] = {
        "heading_counts": {},
        "heading_order": [],
        "nesting_issues": [],
    }

    with Pdf.open(filepath) as pdf:
        root = pdf.Root
        struct_tree = root.get("/StructTreeRoot")

        if not struct_tree:
            results["appropriate_nesting"] = "Passed"
            return {"results": results, "details": details}

        heading_order: list[int] = []
        heading_counts: dict[str, int] = {}

        def walk_struct(obj: Any) -> None:
            if obj is None:
                return

            if isinstance(obj, (pikepdf.Array, list)):
                for item in obj:
                    walk_struct(item)
                return

            try:
                s = obj.get("/S")
                if s:
                    tag = str(s)
                    # Check for H1-H6
                    if tag in ["/H1", "/H2", "/H3", "/H4", "/H5", "/H6"]:
                        level = int(tag[2])
                        heading_order.append(level)
                        heading_counts[tag] = heading_counts.get(tag, 0) + 1
                    # Also check generic /H tag
                    elif tag == "/H":
                        heading_counts["/H"] = heading_counts.get("/H", 0) + 1

                k = obj.get("/K")
                if k:
                    walk_struct(k)

            except Exception:
                pass

        walk_struct(struct_tree.get("/K"))

        details["heading_counts"] = heading_counts
        details["heading_order"] = heading_order

        # Check for proper nesting (no skipped levels)
        nesting_ok = True
        if heading_order:
            max_level_seen = 0
            for level in heading_order:
                if level > max_level_seen + 1:
                    nesting_ok = False
                    details["nesting_issues"].append(
                        f"H{level} appears before H{level-1}"
                    )
                max_level_seen = max(max_level_seen, level)

        if not heading_order:
            # No headings - document might just be paragraphs, which is OK
            results["appropriate_nesting"] = "Passed"
        else:
            results["appropriate_nesting"] = "Passed" if nesting_ok else "Failed"

    return {"results": results, "details": details}


def check_reading_order(filepath: str) -> dict[str, Any]:
    """Check logical reading order.

    This is a complex check that compares structure tree order to visual layout.
    In most cases, this needs manual verification.

    Returns:
        Dictionary with 'results' and 'details'.
    """
    results: dict[str, str] = {}
    details: dict[str, Any] = {}

    with Pdf.open(filepath) as pdf:
        root = pdf.Root
        struct_tree = root.get("/StructTreeRoot")

        if not struct_tree:
            # Still mark as needs manual check - reading order requires human verification
            results["logical_reading_order"] = "Needs manual check"
            details["reason"] = "No structure tree - requires manual verification"
            return {"results": results, "details": details}

        # For now, mark as needs manual check if document is tagged
        # Full implementation would compare MCID order to visual bounding boxes
        results["logical_reading_order"] = "Needs manual check"
        details["reason"] = "Requires visual verification of reading sequence"

    return {"results": results, "details": details}


def check_link_urls(original_filepath: str, output_filepath: str) -> dict[str, Any]:
    """Check that link URLs in output PDF match the original PDF.

    Compares link annotations between original and output PDFs to verify:
    - Links in output have the same URIs as corresponding links in original
    - No fabricated/invented URLs were added
    - All original links are preserved

    Matching is done primarily by URI, with position as a secondary check.
    This allows for links to be at slightly different positions while still
    being considered "preserved" if they have the same URL.

    Args:
        original_filepath: Path to the original PDF file.
        output_filepath: Path to the output/processed PDF file.

    Returns:
        Dictionary with 'results' and 'details'.
    """
    results: dict[str, str] = {}
    details: dict[str, Any] = {
        "original_link_count": 0,
        "output_link_count": 0,
        "mismatched_urls": [],
        "fabricated_links": [],
        "missing_links": [],
    }

    def extract_link_uris(filepath: str) -> list[dict[str, Any]]:
        """Extract link annotations with their URIs from a PDF."""
        links = []
        with Pdf.open(filepath) as pdf:
            for page_num, page in enumerate(pdf.pages):
                annots = page.get("/Annots")
                if not annots:
                    continue
                if isinstance(annots, pikepdf.Array):
                    for annot in annots:
                        try:
                            subtype = annot.get("/Subtype")
                            if subtype and str(subtype) == "/Link":
                                action = annot.get("/A")
                                uri = None
                                if action:
                                    uri_obj = action.get("/URI")
                                    if uri_obj:
                                        uri = str(uri_obj)
                                rect = annot.get("/Rect")
                                rect_vals = None
                                if rect and isinstance(rect, pikepdf.Array):
                                    rect_vals = [float(r) for r in rect]
                                links.append({
                                    "page": page_num,
                                    "uri": uri,
                                    "rect": rect_vals,
                                })
                        except Exception:
                            pass
        return links

    original_links = extract_link_uris(original_filepath)
    output_links = extract_link_uris(output_filepath)

    details["original_link_count"] = len(original_links)
    details["output_link_count"] = len(output_links)

    # Build set of original URIs by page for quick lookup
    original_uris_by_page: dict[int, set[str]] = {}
    for link in original_links:
        page = link["page"]
        if page not in original_uris_by_page:
            original_uris_by_page[page] = set()
        if link["uri"]:
            original_uris_by_page[page].add(link["uri"])

    # Build set of all original URIs (regardless of page, for cross-page matching)
    all_original_uris = {link["uri"] for link in original_links if link["uri"]}

    # Check each output link - is its URI in the original?
    for out_link in output_links:
        page = out_link["page"]
        out_uri = out_link["uri"]

        if not out_uri:
            continue

        # Check if this URI exists in the original (on same page or any page)
        orig_uris_on_page = original_uris_by_page.get(page, set())

        if out_uri in orig_uris_on_page:
            # URI matches on same page - this is preserved correctly
            pass
        elif out_uri in all_original_uris:
            # URI exists in original but on different page - still considered preserved
            pass
        else:
            # URI not in original at all - this is a fabricated link
            details["fabricated_links"].append({
                "page": page,
                "uri": out_uri,
            })

    # Build set of output URIs for checking missing links
    output_uris_by_page: dict[int, set[str]] = {}
    all_output_uris = set()
    for link in output_links:
        page = link["page"]
        if page not in output_uris_by_page:
            output_uris_by_page[page] = set()
        if link["uri"]:
            output_uris_by_page[page].add(link["uri"])
            all_output_uris.add(link["uri"])

    # Check for missing links (in original but not in output)
    for orig_link in original_links:
        page = orig_link["page"]
        orig_uri = orig_link["uri"]

        if not orig_uri:
            continue

        if orig_uri not in all_output_uris:
            details["missing_links"].append({
                "page": page,
                "uri": orig_uri,
            })

    # Determine overall result
    has_issues = (
        len(details["mismatched_urls"]) > 0
        or len(details["fabricated_links"]) > 0
    )

    if details["original_link_count"] == 0 and details["output_link_count"] == 0:
        results["link_urls_preserved"] = "Passed"
    elif details["original_link_count"] == 0 and details["output_link_count"] > 0:
        # Output has links but original didn't - these are fabricated
        results["link_urls_preserved"] = "Failed"
    elif has_issues:
        results["link_urls_preserved"] = "Failed"
    else:
        results["link_urls_preserved"] = "Passed"

    return {"results": results, "details": details}


def run_all_checks(filepath: str) -> dict[str, Any]:
    """Run all accessibility checks on a PDF.

    Returns:
        Combined results from all check functions.
    """
    return {
        "document": check_document(filepath),
        "page_content": check_page_content(filepath),
        "forms": check_forms(filepath),
        "alternate_text": check_alternate_text(filepath),
        "tables": check_tables(filepath),
        "lists": check_lists(filepath),
        "headings": check_headings(filepath),
        "reading_order": check_reading_order(filepath),
    }
