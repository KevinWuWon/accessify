#!/usr/bin/env python3
"""Deep analysis of PDF accessibility features using pikepdf and pdfplumber."""

import json
from pathlib import Path
from typing import Any
from dataclasses import dataclass, field

import pikepdf
import pdfplumber


def get_object_value(obj) -> Any:
    """Recursively extract Python values from pikepdf objects."""
    if obj is None:
        return None
    if isinstance(obj, pikepdf.String):
        return str(obj)
    if isinstance(obj, pikepdf.Name):
        return str(obj)
    if isinstance(obj, (int, float, bool)):
        return obj
    if isinstance(obj, pikepdf.Array):
        return [get_object_value(item) for item in obj]
    if isinstance(obj, pikepdf.Dictionary):
        return {str(k): get_object_value(v) for k, v in obj.items()}
    if isinstance(obj, pikepdf.Stream):
        return f"<Stream: {len(obj.read_bytes())} bytes>"
    try:
        return str(obj)
    except:
        return f"<{type(obj).__name__}>"


def extract_structure_tree(pdf: pikepdf.Pdf) -> list[dict]:
    """Extract the complete structure tree with all attributes."""
    struct_tree_root = pdf.Root.get("/StructTreeRoot")
    if not struct_tree_root:
        return []

    def extract_element(obj, depth=0, path="") -> dict | None:
        if depth > 100:  # Safety limit
            return {"error": "max depth exceeded"}

        if not isinstance(obj, pikepdf.Dictionary):
            # Could be a marked content reference (integer) or other
            if isinstance(obj, int):
                return {"type": "MCR", "mcid": obj, "path": path}
            return None

        element: dict[str, Any] = {"path": path, "depth": depth}

        # Structure type (the tag name)
        if "/S" in obj:
            element["tag"] = str(obj["/S"])

        # Title (often used for alt text on figures, headings, etc.)
        if "/T" in obj:
            element["title"] = str(obj["/T"])

        # Alt text (alternative text for figures)
        if "/Alt" in obj:
            element["alt"] = str(obj["/Alt"])

        # Actual text (replacement text)
        if "/ActualText" in obj:
            element["actual_text"] = str(obj["/ActualText"])

        # Language
        if "/Lang" in obj:
            element["lang"] = str(obj["/Lang"])

        # ID
        if "/ID" in obj:
            element["id"] = get_object_value(obj["/ID"])

        # Class (for CSS-like styling)
        if "/C" in obj:
            element["class"] = get_object_value(obj["/C"])

        # Attributes (table attributes, layout attributes, etc.)
        if "/A" in obj:
            attrs = obj["/A"]
            if isinstance(attrs, pikepdf.Array):
                element["attributes"] = [get_object_value(a) for a in attrs]
            else:
                element["attributes"] = get_object_value(attrs)

        # Page reference
        if "/Pg" in obj:
            try:
                page_obj = obj["/Pg"]
                # Find page number
                for i, page in enumerate(pdf.pages):
                    if page.obj == page_obj:
                        element["page"] = i + 1
                        break
            except:
                pass

        # Children
        kids = obj.get("/K")
        if kids is not None:
            element["children"] = []
            if isinstance(kids, pikepdf.Array):
                for i, kid in enumerate(kids):
                    child_path = f"{path}/{i}"
                    try:
                        if isinstance(kid, pikepdf.Object) and not isinstance(kid, (pikepdf.Dictionary, pikepdf.Array, int)):
                            kid = pdf.get_object(kid)
                        child = extract_element(kid, depth + 1, child_path)
                        if child:
                            element["children"].append(child)
                    except Exception as e:
                        element["children"].append({"error": str(e), "path": child_path})
            elif isinstance(kids, pikepdf.Dictionary):
                child = extract_element(kids, depth + 1, f"{path}/0")
                if child:
                    element["children"].append(child)
            elif isinstance(kids, int):
                # Direct MCID reference
                element["children"].append({"type": "MCR", "mcid": kids, "path": f"{path}/0"})
            else:
                try:
                    resolved = pdf.get_object(kids)
                    child = extract_element(resolved, depth + 1, f"{path}/0")
                    if child:
                        element["children"].append(child)
                except:
                    pass

        return element

    # Get the root element(s)
    root_kids = struct_tree_root.get("/K")
    if root_kids is None:
        return []

    elements = []
    if isinstance(root_kids, pikepdf.Array):
        for i, kid in enumerate(root_kids):
            try:
                if isinstance(kid, pikepdf.Object) and not isinstance(kid, (pikepdf.Dictionary, pikepdf.Array)):
                    kid = pdf.get_object(kid)
                elem = extract_element(kid, 0, f"/{i}")
                if elem:
                    elements.append(elem)
            except Exception as e:
                elements.append({"error": str(e), "path": f"/{i}"})
    else:
        try:
            if isinstance(root_kids, pikepdf.Object) and not isinstance(root_kids, (pikepdf.Dictionary, pikepdf.Array)):
                root_kids = pdf.get_object(root_kids)
            elem = extract_element(root_kids, 0, "/0")
            if elem:
                elements.append(elem)
        except Exception as e:
            elements.append({"error": str(e)})

    return elements


def extract_outlines(pdf: pikepdf.Pdf) -> list[dict]:
    """Extract the complete outline/bookmark tree."""
    outlines_root = pdf.Root.get("/Outlines")
    if not outlines_root:
        return []

    def extract_outline(obj, depth=0) -> dict | None:
        if not obj or not isinstance(obj, pikepdf.Dictionary):
            return None
        if depth > 100:
            return {"error": "max depth"}

        outline: dict[str, Any] = {"depth": depth}

        # Title
        if "/Title" in obj:
            outline["title"] = str(obj["/Title"])

        # Destination
        if "/Dest" in obj:
            outline["dest"] = get_object_value(obj["/Dest"])

        # Action (alternative to Dest)
        if "/A" in obj:
            outline["action"] = get_object_value(obj["/A"])

        # Color
        if "/C" in obj:
            outline["color"] = get_object_value(obj["/C"])

        # Flags (italic, bold)
        if "/F" in obj:
            outline["flags"] = int(obj["/F"])

        # Count of children
        if "/Count" in obj:
            outline["count"] = int(obj["/Count"])

        # Children (First/Last)
        first = obj.get("/First")
        if first:
            outline["children"] = []
            current = first
            seen = set()
            while current and id(current) not in seen:
                seen.add(id(current))
                try:
                    if isinstance(current, pikepdf.Object) and not isinstance(current, pikepdf.Dictionary):
                        current = pdf.get_object(current)
                    child = extract_outline(current, depth + 1)
                    if child:
                        outline["children"].append(child)
                    current = current.get("/Next") if isinstance(current, pikepdf.Dictionary) else None
                except:
                    break

        return outline

    return [extract_outline(outlines_root)]


def extract_annotations(pdf: pikepdf.Pdf) -> list[dict]:
    """Extract all annotations from all pages."""
    all_annotations = []

    for page_num, page in enumerate(pdf.pages, 1):
        annots = page.get("/Annots")
        if not annots:
            continue

        for i, annot_ref in enumerate(annots):
            try:
                annot = annot_ref if isinstance(annot_ref, pikepdf.Dictionary) else pdf.get_object(annot_ref)
                annot_info: dict[str, Any] = {
                    "page": page_num,
                    "index": i,
                }

                # Subtype (Link, Widget, etc.)
                if "/Subtype" in annot:
                    annot_info["subtype"] = str(annot["/Subtype"])

                # Rectangle (position)
                if "/Rect" in annot:
                    annot_info["rect"] = get_object_value(annot["/Rect"])

                # Contents
                if "/Contents" in annot:
                    annot_info["contents"] = str(annot["/Contents"])

                # Border
                if "/Border" in annot:
                    annot_info["border"] = get_object_value(annot["/Border"])

                # Color
                if "/C" in annot:
                    annot_info["color"] = get_object_value(annot["/C"])

                # Action (for links)
                if "/A" in annot:
                    annot_info["action"] = get_object_value(annot["/A"])

                # Destination (for links)
                if "/Dest" in annot:
                    annot_info["dest"] = get_object_value(annot["/Dest"])

                # Flags
                if "/F" in annot:
                    annot_info["flags"] = int(annot["/F"])

                # Structure parent (link to structure tree)
                if "/StructParent" in annot:
                    annot_info["struct_parent"] = int(annot["/StructParent"])

                all_annotations.append(annot_info)
            except Exception as e:
                all_annotations.append({"page": page_num, "index": i, "error": str(e)})

    return all_annotations


def extract_xobjects(pdf: pikepdf.Pdf) -> list[dict]:
    """Extract all XObjects (images, forms) from all pages."""
    all_xobjects = []

    for page_num, page in enumerate(pdf.pages, 1):
        resources = page.get("/Resources")
        if not resources:
            continue

        xobjects = resources.get("/XObject")
        if not xobjects:
            continue

        for name, xobj_ref in xobjects.items():
            try:
                xobj = xobj_ref if isinstance(xobj_ref, pikepdf.Dictionary) else pdf.get_object(xobj_ref)
                xobj_info: dict[str, Any] = {
                    "page": page_num,
                    "name": str(name),
                }

                # Subtype (Image, Form)
                if "/Subtype" in xobj:
                    xobj_info["subtype"] = str(xobj["/Subtype"])

                # For images
                if "/Width" in xobj:
                    xobj_info["width"] = int(xobj["/Width"])
                if "/Height" in xobj:
                    xobj_info["height"] = int(xobj["/Height"])
                if "/ColorSpace" in xobj:
                    xobj_info["colorspace"] = get_object_value(xobj["/ColorSpace"])
                if "/BitsPerComponent" in xobj:
                    xobj_info["bits_per_component"] = int(xobj["/BitsPerComponent"])
                if "/Filter" in xobj:
                    xobj_info["filter"] = get_object_value(xobj["/Filter"])

                # For forms
                if "/BBox" in xobj:
                    xobj_info["bbox"] = get_object_value(xobj["/BBox"])
                if "/Matrix" in xobj:
                    xobj_info["matrix"] = get_object_value(xobj["/Matrix"])

                # Structure parent (link to structure tree for alt text)
                if "/StructParent" in xobj:
                    xobj_info["struct_parent"] = int(xobj["/StructParent"])

                all_xobjects.append(xobj_info)
            except Exception as e:
                all_xobjects.append({"page": page_num, "name": str(name), "error": str(e)})

    return all_xobjects


def extract_metadata(pdf: pikepdf.Pdf) -> dict:
    """Extract all metadata."""
    metadata: dict[str, Any] = {}

    # DocInfo
    if pdf.docinfo:
        metadata["docinfo"] = {str(k): str(v) for k, v in pdf.docinfo.items()}

    # XMP Metadata
    if pdf.Root.get("/Metadata"):
        try:
            xmp_bytes = pdf.Root.Metadata.read_bytes()
            metadata["xmp_raw"] = xmp_bytes.decode("utf-8", errors="ignore")
        except Exception as e:
            metadata["xmp_error"] = str(e)

    return metadata


def extract_root_properties(pdf: pikepdf.Pdf) -> dict:
    """Extract relevant properties from the document root."""
    root = pdf.Root
    props: dict[str, Any] = {}

    # Basic info
    props["pdf_version"] = str(pdf.pdf_version)
    props["num_pages"] = len(pdf.pages)

    # Language
    if "/Lang" in root:
        props["lang"] = str(root["/Lang"])

    # MarkInfo
    mark_info = root.get("/MarkInfo")
    if mark_info:
        props["mark_info"] = get_object_value(mark_info)

    # ViewerPreferences
    viewer_prefs = root.get("/ViewerPreferences")
    if viewer_prefs:
        props["viewer_preferences"] = get_object_value(viewer_prefs)

    # StructTreeRoot properties (not the tree itself)
    struct_tree = root.get("/StructTreeRoot")
    if struct_tree:
        props["struct_tree_root"] = {}
        if "/Type" in struct_tree:
            props["struct_tree_root"]["type"] = str(struct_tree["/Type"])
        if "/RoleMap" in struct_tree:
            props["struct_tree_root"]["role_map"] = get_object_value(struct_tree["/RoleMap"])
        if "/ClassMap" in struct_tree:
            props["struct_tree_root"]["class_map"] = get_object_value(struct_tree["/ClassMap"])
        if "/ParentTree" in struct_tree:
            props["struct_tree_root"]["has_parent_tree"] = True
        if "/IDTree" in struct_tree:
            props["struct_tree_root"]["has_id_tree"] = True

    # PageLayout
    if "/PageLayout" in root:
        props["page_layout"] = str(root["/PageLayout"])

    # PageMode
    if "/PageMode" in root:
        props["page_mode"] = str(root["/PageMode"])

    return props


def extract_page_properties(pdf: pikepdf.Pdf) -> list[dict]:
    """Extract properties for each page."""
    pages = []

    for i, page in enumerate(pdf.pages, 1):
        page_info: dict[str, Any] = {"page_num": i}

        # MediaBox
        if "/MediaBox" in page:
            page_info["media_box"] = get_object_value(page["/MediaBox"])

        # CropBox
        if "/CropBox" in page:
            page_info["crop_box"] = get_object_value(page["/CropBox"])

        # Rotate
        if "/Rotate" in page:
            page_info["rotate"] = int(page["/Rotate"])

        # Tabs (reading order)
        if "/Tabs" in page:
            page_info["tabs"] = str(page["/Tabs"])

        # StructParents
        if "/StructParents" in page:
            page_info["struct_parents"] = int(page["/StructParents"])

        # Resources summary
        resources = page.get("/Resources")
        if resources:
            res_summary = {}
            if "/Font" in resources:
                res_summary["fonts"] = list(resources["/Font"].keys()) if isinstance(resources["/Font"], pikepdf.Dictionary) else "present"
            if "/XObject" in resources:
                res_summary["xobjects"] = list(resources["/XObject"].keys()) if isinstance(resources["/XObject"], pikepdf.Dictionary) else "present"
            if "/ExtGState" in resources:
                res_summary["ext_gstate"] = list(resources["/ExtGState"].keys()) if isinstance(resources["/ExtGState"], pikepdf.Dictionary) else "present"
            page_info["resources"] = res_summary

        pages.append(page_info)

    return pages


def extract_fonts(pdf: pikepdf.Pdf) -> list[dict]:
    """Extract font information from all pages."""
    fonts = {}

    for page_num, page in enumerate(pdf.pages, 1):
        resources = page.get("/Resources")
        if not resources or "/Font" not in resources:
            continue

        page_fonts = resources["/Font"]
        if not isinstance(page_fonts, pikepdf.Dictionary):
            continue

        for name, font_ref in page_fonts.items():
            font_key = str(name)
            if font_key in fonts:
                fonts[font_key]["pages"].append(page_num)
                continue

            try:
                font = font_ref if isinstance(font_ref, pikepdf.Dictionary) else pdf.get_object(font_ref)
                font_info: dict[str, Any] = {
                    "name": font_key,
                    "pages": [page_num],
                }

                if "/BaseFont" in font:
                    font_info["base_font"] = str(font["/BaseFont"])
                if "/Subtype" in font:
                    font_info["subtype"] = str(font["/Subtype"])
                if "/Encoding" in font:
                    enc = font["/Encoding"]
                    font_info["encoding"] = str(enc) if isinstance(enc, pikepdf.Name) else "custom"

                # Font descriptor
                if "/FontDescriptor" in font:
                    desc = font["/FontDescriptor"]
                    if isinstance(desc, pikepdf.Object) and not isinstance(desc, pikepdf.Dictionary):
                        desc = pdf.get_object(desc)
                    if isinstance(desc, pikepdf.Dictionary):
                        font_info["descriptor"] = {}
                        if "/FontName" in desc:
                            font_info["descriptor"]["font_name"] = str(desc["/FontName"])
                        if "/Flags" in desc:
                            font_info["descriptor"]["flags"] = int(desc["/Flags"])
                        if "/FontBBox" in desc:
                            font_info["descriptor"]["bbox"] = get_object_value(desc["/FontBBox"])
                        if "/FontFile" in desc or "/FontFile2" in desc or "/FontFile3" in desc:
                            font_info["descriptor"]["embedded"] = True

                fonts[font_key] = font_info
            except Exception as e:
                fonts[font_key] = {"name": font_key, "pages": [page_num], "error": str(e)}

    return list(fonts.values())


def full_analysis(pdf_path: str) -> dict:
    """Perform complete PDF analysis."""
    result: dict[str, Any] = {"file": pdf_path}

    with pikepdf.open(pdf_path) as pdf:
        result["root_properties"] = extract_root_properties(pdf)
        result["metadata"] = extract_metadata(pdf)
        result["structure_tree"] = extract_structure_tree(pdf)
        result["outlines"] = extract_outlines(pdf)
        result["annotations"] = extract_annotations(pdf)
        result["xobjects"] = extract_xobjects(pdf)
        result["pages"] = extract_page_properties(pdf)
        result["fonts"] = extract_fonts(pdf)

    return result


def print_tree(elements: list[dict], indent: str = "", prefix: str = "") -> list[str]:
    """Format structure tree as indented text."""
    lines = []
    for i, elem in enumerate(elements):
        is_last = (i == len(elements) - 1)
        connector = "└── " if is_last else "├── "
        child_prefix = "    " if is_last else "│   "

        # Build the element line
        tag = elem.get("tag", elem.get("type", "?"))
        parts = [tag]

        if elem.get("alt"):
            parts.append(f'alt="{elem["alt"]}"')
        if elem.get("actual_text"):
            parts.append(f'actualText="{elem["actual_text"][:50]}"')
        if elem.get("title"):
            parts.append(f'title="{elem["title"]}"')
        if elem.get("lang"):
            parts.append(f'lang="{elem["lang"]}"')
        if elem.get("id"):
            parts.append(f'id="{elem["id"]}"')
        if elem.get("attributes"):
            attrs = elem["attributes"]
            if isinstance(attrs, dict):
                attr_str = ", ".join(f"{k}={v}" for k, v in attrs.items() if k != "/O")
                if attr_str:
                    parts.append(f"[{attr_str}]")
            elif isinstance(attrs, list):
                for attr in attrs:
                    if isinstance(attr, dict):
                        attr_str = ", ".join(f"{k}={v}" for k, v in attr.items() if k != "/O")
                        if attr_str:
                            parts.append(f"[{attr_str}]")
        if elem.get("mcid") is not None:
            parts.append(f"mcid={elem['mcid']}")

        lines.append(f"{indent}{prefix}{connector}{' '.join(parts)}")

        # Recurse into children
        children = elem.get("children", [])
        if children:
            child_lines = print_tree(children, indent + prefix + child_prefix, "")
            lines.extend(child_lines)

    return lines


def deep_compare(analysis1: dict, analysis2: dict, label1: str, label2: str):
    """Perform deep comparison of two PDF analyses."""

    print("=" * 100)
    print("DEEP PDF ACCESSIBILITY COMPARISON")
    print("=" * 100)
    print(f"\nPDF 1: {label1}")
    print(f"PDF 2: {label2}")

    # === ROOT PROPERTIES ===
    print("\n" + "=" * 100)
    print("ROOT PROPERTIES")
    print("=" * 100)

    r1 = analysis1["root_properties"]
    r2 = analysis2["root_properties"]

    print(f"\n{'Property':<30} {label1:<35} {label2:<35}")
    print("-" * 100)

    all_keys = set(r1.keys()) | set(r2.keys())
    for key in sorted(all_keys):
        v1 = r1.get(key, "<missing>")
        v2 = r2.get(key, "<missing>")
        if isinstance(v1, dict):
            v1 = json.dumps(v1, indent=None)[:32] + "..."
        if isinstance(v2, dict):
            v2 = json.dumps(v2, indent=None)[:32] + "..."
        match = "✓" if v1 == v2 else "✗"
        print(f"{key:<30} {str(v1):<35} {str(v2):<35} {match}")

    # === MARK INFO ===
    print("\n" + "-" * 50)
    print("MarkInfo (detailed)")
    print("-" * 50)
    m1 = r1.get("mark_info", {})
    m2 = r2.get("mark_info", {})
    print(f"\n{label1}: {json.dumps(m1, indent=2)}")
    print(f"\n{label2}: {json.dumps(m2, indent=2)}")

    # === VIEWER PREFERENCES ===
    print("\n" + "-" * 50)
    print("ViewerPreferences (detailed)")
    print("-" * 50)
    vp1 = r1.get("viewer_preferences", {})
    vp2 = r2.get("viewer_preferences", {})
    print(f"\n{label1}: {json.dumps(vp1, indent=2)}")
    print(f"\n{label2}: {json.dumps(vp2, indent=2)}")

    # === ROLE MAP ===
    print("\n" + "-" * 50)
    print("RoleMap (structure element mappings)")
    print("-" * 50)
    rm1 = r1.get("struct_tree_root", {}).get("role_map", {})
    rm2 = r2.get("struct_tree_root", {}).get("role_map", {})

    all_roles = set(rm1.keys()) | set(rm2.keys())
    print(f"\n{'Custom Tag':<25} {label1:<25} {label2:<25}")
    print("-" * 75)
    for role in sorted(all_roles):
        v1 = rm1.get(role, "<not defined>")
        v2 = rm2.get(role, "<not defined>")
        match = "✓" if v1 == v2 else "✗"
        print(f"{role:<25} {str(v1):<25} {str(v2):<25} {match}")

    # === METADATA ===
    print("\n" + "=" * 100)
    print("DOCUMENT METADATA")
    print("=" * 100)

    print("\n--- DocInfo ---")
    di1 = analysis1["metadata"].get("docinfo", {})
    di2 = analysis2["metadata"].get("docinfo", {})
    all_di_keys = set(di1.keys()) | set(di2.keys())
    print(f"\n{'Field':<20} {label1:<40} {label2:<40}")
    print("-" * 100)
    for key in sorted(all_di_keys):
        v1 = di1.get(key, "<missing>")[:38] if di1.get(key) else "<missing>"
        v2 = di2.get(key, "<missing>")[:38] if di2.get(key) else "<missing>"
        match = "✓" if di1.get(key) == di2.get(key) else "✗"
        print(f"{key:<20} {v1:<40} {v2:<40} {match}")

    # === STRUCTURE TREE ===
    print("\n" + "=" * 100)
    print("STRUCTURE TREE (Tag Structure)")
    print("=" * 100)

    print(f"\n--- {label1} Structure Tree ---\n")
    tree1_lines = print_tree(analysis1["structure_tree"])
    for line in tree1_lines:
        print(line)

    print(f"\n--- {label2} Structure Tree ---\n")
    tree2_lines = print_tree(analysis2["structure_tree"])
    for line in tree2_lines:
        print(line)

    # === STRUCTURE TREE DIFF ===
    print("\n" + "-" * 50)
    print("Structure Tree Line-by-Line Comparison")
    print("-" * 50)

    max_lines = max(len(tree1_lines), len(tree2_lines))
    diff_count = 0
    for i in range(max_lines):
        l1 = tree1_lines[i] if i < len(tree1_lines) else "<missing>"
        l2 = tree2_lines[i] if i < len(tree2_lines) else "<missing>"
        if l1 != l2:
            diff_count += 1
            print(f"\nLine {i+1} DIFFERS:")
            print(f"  {label1}: {l1}")
            print(f"  {label2}: {l2}")

    if diff_count == 0:
        print("\nStructure trees are IDENTICAL")
    else:
        print(f"\nTotal differences: {diff_count} lines")

    # === OUTLINES/BOOKMARKS ===
    print("\n" + "=" * 100)
    print("OUTLINES / BOOKMARKS")
    print("=" * 100)

    def print_outlines(outlines: list, indent: str = "") -> list[str]:
        lines = []
        for outline in outlines:
            if not outline:
                continue
            title = outline.get("title", "<no title>")
            dest = outline.get("dest") or outline.get("action", {}).get("/D", "<no dest>")
            lines.append(f"{indent}{title} -> {dest}")
            children = outline.get("children", [])
            if children:
                lines.extend(print_outlines(children, indent + "  "))
        return lines

    print(f"\n--- {label1} Outlines ---")
    out1_lines = print_outlines(analysis1["outlines"])
    for line in out1_lines:
        print(line)

    print(f"\n--- {label2} Outlines ---")
    out2_lines = print_outlines(analysis2["outlines"])
    for line in out2_lines:
        print(line)

    # === ANNOTATIONS ===
    print("\n" + "=" * 100)
    print("ANNOTATIONS")
    print("=" * 100)

    print(f"\n--- {label1} Annotations ---")
    for annot in analysis1["annotations"]:
        print(json.dumps(annot, indent=2))

    print(f"\n--- {label2} Annotations ---")
    for annot in analysis2["annotations"]:
        print(json.dumps(annot, indent=2))

    # === XOBJECTS ===
    print("\n" + "=" * 100)
    print("XOBJECTS (Images, Forms)")
    print("=" * 100)

    print(f"\n--- {label1} XObjects ---")
    for xobj in analysis1["xobjects"]:
        print(json.dumps(xobj, indent=2))

    print(f"\n--- {label2} XObjects ---")
    for xobj in analysis2["xobjects"]:
        print(json.dumps(xobj, indent=2))

    # === FONTS ===
    print("\n" + "=" * 100)
    print("FONTS")
    print("=" * 100)

    print(f"\n--- {label1} Fonts ---")
    for font in analysis1["fonts"]:
        print(json.dumps(font, indent=2))

    print(f"\n--- {label2} Fonts ---")
    for font in analysis2["fonts"]:
        print(json.dumps(font, indent=2))

    # === PAGE PROPERTIES ===
    print("\n" + "=" * 100)
    print("PAGE PROPERTIES")
    print("=" * 100)

    for p1, p2 in zip(analysis1["pages"], analysis2["pages"]):
        page_num = p1["page_num"]
        print(f"\n--- Page {page_num} ---")
        all_page_keys = set(p1.keys()) | set(p2.keys())
        for key in sorted(all_page_keys):
            v1 = p1.get(key)
            v2 = p2.get(key)
            if v1 != v2:
                print(f"  {key}: {label1}={v1}, {label2}={v2} ✗")
            else:
                print(f"  {key}: {v1} ✓")


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 3:
        print("Usage: python analyze_accessibility.py <pdf1> <pdf2>")
        print("Example: python analyze_accessibility.py outputs/syllabus8.pdf samples/syllabus_accessible.pdf")
        sys.exit(1)
    
    pdf1 = sys.argv[1]
    pdf2 = sys.argv[2]

    print("Analyzing PDFs...\n")
    analysis1 = full_analysis(pdf1)
    analysis2 = full_analysis(pdf2)

    deep_compare(analysis1, analysis2, Path(pdf1).name, Path(pdf2).name)
