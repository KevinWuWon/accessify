"""PDF data extraction for visualization."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import pikepdf
import pdfplumber


def get_object_value(obj: Any) -> Any:
    """Recursively extract Python values from pikepdf objects."""
    if obj is None:
        return None
    if isinstance(obj, pikepdf.String):
        return str(obj)
    if isinstance(obj, pikepdf.Name):
        return str(obj).lstrip("/")
    if isinstance(obj, (int, float, bool)):
        return obj
    if isinstance(obj, pikepdf.Array):
        return [get_object_value(item) for item in obj]
    if isinstance(obj, pikepdf.Dictionary):
        return {str(k).lstrip("/"): get_object_value(v) for k, v in obj.items()}
    if isinstance(obj, pikepdf.Stream):
        return f"<Stream: {len(obj.read_bytes())} bytes>"
    try:
        return str(obj)
    except Exception:
        return f"<{type(obj).__name__}>"


def extract_structure_tree(pdf: pikepdf.Pdf) -> list[dict]:
    """Extract the complete structure tree with all attributes."""
    struct_tree_root = pdf.Root.get("/StructTreeRoot")
    if not struct_tree_root:
        return []

    def extract_element(obj: Any, depth: int = 0) -> dict | None:
        if depth > 100:
            return {"error": "max depth exceeded"}

        # Handle direct MCID (integer)
        if isinstance(obj, int):
            return {"type": "MCR", "mcid": obj}

        if not isinstance(obj, pikepdf.Dictionary):
            return None

        # Handle MCR dictionary (has /MCID but no /S tag)
        if "/MCID" in obj and "/S" not in obj:
            return {"type": "MCR", "mcid": int(obj["/MCID"])}

        # Handle OBJR dictionary (Object Reference, used for link annotations)
        if "/Type" in obj and str(obj["/Type"]) == "/OBJR":
            result: dict[str, Any] = {"type": "OBJR"}
            if "/Obj" in obj:
                annot = obj["/Obj"]
                result["Obj"] = get_object_value(annot)
            if "/Pg" in obj:
                try:
                    page_obj = obj["/Pg"]
                    for i, page in enumerate(pdf.pages):
                        if page.obj == page_obj:
                            result["page"] = i + 1
                            break
                except Exception:
                    pass
            return result

        element: dict[str, Any] = {"depth": depth}

        # Structure type (tag name)
        if "/S" in obj:
            element["tag"] = str(obj["/S"]).lstrip("/")

        # Title
        if "/T" in obj:
            element["title"] = str(obj["/T"])

        # Alt text
        if "/Alt" in obj:
            element["alt"] = str(obj["/Alt"])

        # Actual text
        if "/ActualText" in obj:
            element["actualText"] = str(obj["/ActualText"])

        # Language
        if "/Lang" in obj:
            element["lang"] = str(obj["/Lang"])

        # ID
        if "/ID" in obj:
            element["id"] = get_object_value(obj["/ID"])

        # Attributes
        if "/A" in obj:
            attrs = obj["/A"]
            if isinstance(attrs, pikepdf.Array):
                element["attributes"] = [get_object_value(a) for a in attrs]
            else:
                element["attributes"] = get_object_value(attrs)

        # Class
        if "/C" in obj:
            element["class"] = get_object_value(obj["/C"])

        # Revision number
        if "/R" in obj:
            element["revision"] = int(obj["/R"])

        # Expanded form (abbreviation)
        if "/E" in obj:
            element["expanded"] = str(obj["/E"])

        # Namespace
        if "/NS" in obj:
            element["namespace"] = get_object_value(obj["/NS"])

        # Associated files
        if "/AF" in obj:
            element["associatedFiles"] = get_object_value(obj["/AF"])

        # Reference to another element
        if "/Ref" in obj:
            element["ref"] = get_object_value(obj["/Ref"])

        # Page reference
        if "/Pg" in obj:
            try:
                page_obj = obj["/Pg"]
                for i, page in enumerate(pdf.pages):
                    if page.obj == page_obj:
                        element["page"] = i + 1
                        break
            except Exception:
                pass

        # Capture any other attributes not explicitly handled
        known_keys = {"/S", "/T", "/Alt", "/ActualText", "/Lang", "/ID", "/A", "/C",
                      "/R", "/E", "/NS", "/AF", "/Ref", "/Pg", "/K", "/P", "/Type"}
        for key in obj.keys():
            key_str = str(key)
            if key_str not in known_keys:
                element[f"_raw_{key_str.lstrip('/')}"] = get_object_value(obj[key])

        # Extract MCIDs from K
        kids = obj.get("/K")
        mcids = []
        if kids is not None:
            if isinstance(kids, int):
                mcids.append(kids)
            elif isinstance(kids, pikepdf.Dictionary):
                mcid = kids.get("/MCID")
                if mcid is not None:
                    mcids.append(int(mcid))
            elif isinstance(kids, pikepdf.Array):
                for item in kids:
                    if isinstance(item, int):
                        mcids.append(item)
                    elif isinstance(item, pikepdf.Dictionary):
                        mcid = item.get("/MCID")
                        if mcid is not None:
                            mcids.append(int(mcid))
        if mcids:
            element["mcids"] = mcids

        # Children
        if kids is not None:
            element["children"] = []
            if isinstance(kids, pikepdf.Array):
                for kid in kids:
                    try:
                        if isinstance(kid, pikepdf.Object) and not isinstance(
                            kid, (pikepdf.Dictionary, pikepdf.Array, int)
                        ):
                            kid = pdf.get_object(kid)
                        child = extract_element(kid, depth + 1)
                        if child:
                            element["children"].append(child)
                    except Exception:
                        pass
            elif isinstance(kids, pikepdf.Dictionary):
                child = extract_element(kids, depth + 1)
                if child:
                    element["children"].append(child)
            elif isinstance(kids, int):
                element["children"].append({"type": "MCR", "mcid": kids})
            else:
                try:
                    resolved = pdf.get_object(kids)
                    child = extract_element(resolved, depth + 1)
                    if child:
                        element["children"].append(child)
                except Exception:
                    pass

            # Remove empty children list
            if not element["children"]:
                del element["children"]

        return element

    # Get root element(s)
    root_kids = struct_tree_root.get("/K")
    if root_kids is None:
        return []

    elements = []
    if isinstance(root_kids, pikepdf.Array):
        for kid in root_kids:
            try:
                if isinstance(kid, pikepdf.Object) and not isinstance(
                    kid, (pikepdf.Dictionary, pikepdf.Array)
                ):
                    kid = pdf.get_object(kid)
                elem = extract_element(kid, 0)
                if elem:
                    elements.append(elem)
            except Exception:
                pass
    else:
        try:
            if isinstance(root_kids, pikepdf.Object) and not isinstance(
                root_kids, (pikepdf.Dictionary, pikepdf.Array)
            ):
                root_kids = pdf.get_object(root_kids)
            elem = extract_element(root_kids, 0)
            if elem:
                elements.append(elem)
        except Exception:
            pass

    return elements


def extract_struct_tree_root_metadata(pdf: pikepdf.Pdf) -> dict:
    """Extract metadata from StructTreeRoot (RoleMap, ClassMap, etc.)."""
    struct_tree_root = pdf.Root.get("/StructTreeRoot")
    if not struct_tree_root:
        return {}

    metadata: dict[str, Any] = {}

    # RoleMap - custom tag to standard tag mappings
    role_map = struct_tree_root.get("/RoleMap")
    if role_map:
        metadata["roleMap"] = get_object_value(role_map)

    # ClassMap - class definitions
    class_map = struct_tree_root.get("/ClassMap")
    if class_map:
        metadata["classMap"] = get_object_value(class_map)

    # ParentTree - maps structure parent indices to structure elements
    parent_tree = struct_tree_root.get("/ParentTree")
    if parent_tree:
        # Just count entries, don't dump the whole tree
        nums = parent_tree.get("/Nums")
        if nums and isinstance(nums, pikepdf.Array):
            metadata["parentTreeEntries"] = len(nums) // 2
        else:
            metadata["parentTreeEntries"] = "present"

    # IDTree - maps element IDs to structure elements
    id_tree = struct_tree_root.get("/IDTree")
    if id_tree:
        metadata["idTree"] = "present"

    # Namespaces
    namespaces = struct_tree_root.get("/Namespaces")
    if namespaces:
        metadata["namespaces"] = get_object_value(namespaces)

    # Pronunciation lexicons
    pronunciation_lexicon = struct_tree_root.get("/PronunciationLexicon")
    if pronunciation_lexicon:
        metadata["pronunciationLexicon"] = get_object_value(pronunciation_lexicon)

    # Capture any other keys
    known_keys = {"/Type", "/K", "/RoleMap", "/ClassMap", "/ParentTree", "/IDTree",
                  "/Namespaces", "/PronunciationLexicon", "/ParentTreeNextKey"}
    for key in struct_tree_root.keys():
        key_str = str(key)
        if key_str not in known_keys:
            metadata[f"_raw_{key_str.lstrip('/')}"] = get_object_value(struct_tree_root[key])

    return metadata


def extract_bookmarks(pdf: pikepdf.Pdf) -> list[dict]:
    """Extract the bookmark/outline tree."""
    outlines_root = pdf.Root.get("/Outlines")
    if not outlines_root:
        return []

    def extract_outline(obj: Any, depth: int = 0) -> dict | None:
        if not obj or not isinstance(obj, pikepdf.Dictionary):
            return None
        if depth > 100:
            return {"error": "max depth"}

        outline: dict[str, Any] = {"depth": depth}

        if "/Title" in obj:
            outline["title"] = str(obj["/Title"])

        if "/Dest" in obj:
            dest = get_object_value(obj["/Dest"])
            outline["dest"] = dest

        if "/A" in obj:
            action = get_object_value(obj["/A"])
            outline["action"] = action

        if "/C" in obj:
            outline["color"] = get_object_value(obj["/C"])

        if "/F" in obj:
            flags = int(obj["/F"])
            outline["italic"] = bool(flags & 1)
            outline["bold"] = bool(flags & 2)

        # Children
        first = obj.get("/First")
        if first:
            outline["children"] = []
            current = first
            seen = set()
            while current and id(current) not in seen:
                seen.add(id(current))
                try:
                    if isinstance(current, pikepdf.Object) and not isinstance(
                        current, pikepdf.Dictionary
                    ):
                        current = pdf.get_object(current)
                    child = extract_outline(current, depth + 1)
                    if child:
                        outline["children"].append(child)
                    current = (
                        current.get("/Next")
                        if isinstance(current, pikepdf.Dictionary)
                        else None
                    )
                except Exception:
                    break

        return outline

    result = extract_outline(outlines_root)
    # Return children of root (skip the /Outlines container itself)
    if result and "children" in result:
        return result["children"]
    return []


def extract_article_threads(pdf: pikepdf.Pdf) -> list[dict]:
    """Extract article threads (reading order beads for multi-column layouts).

    Article Threads define reading order sequences across pages, commonly used
    for multi-column magazine-style layouts. Each thread contains beads that
    specify rectangular regions to read in sequence.
    """
    threads_root = pdf.Root.get("/Threads")
    if not threads_root:
        return []

    threads = []

    try:
        threads_array = (
            threads_root
            if isinstance(threads_root, pikepdf.Array)
            else pdf.get_object(threads_root)
        )

        for thread_ref in threads_array:
            try:
                thread_dict = (
                    thread_ref
                    if isinstance(thread_ref, pikepdf.Dictionary)
                    else pdf.get_object(thread_ref)
                )

                thread_info: dict[str, Any] = {}

                # Thread info (/I dictionary with Title, Author, Subject, etc.)
                if "/I" in thread_dict:
                    info = thread_dict["/I"]
                    if isinstance(info, pikepdf.Dictionary):
                        if "/Title" in info:
                            thread_info["title"] = str(info["/Title"])
                        if "/Author" in info:
                            thread_info["author"] = str(info["/Author"])
                        if "/Subject" in info:
                            thread_info["subject"] = str(info["/Subject"])
                        if "/Keywords" in info:
                            thread_info["keywords"] = str(info["/Keywords"])
                        if "/CreationDate" in info:
                            thread_info["creationDate"] = str(info["/CreationDate"])
                        if "/ModDate" in info:
                            thread_info["modDate"] = str(info["/ModDate"])

                # Extract beads (linked list starting at /F)
                beads = []
                first_bead = thread_dict.get("/F")
                if first_bead:
                    current = (
                        first_bead
                        if isinstance(first_bead, pikepdf.Dictionary)
                        else pdf.get_object(first_bead)
                    )
                    seen_beads = set()
                    max_beads = 1000  # Safety limit

                    while current and len(beads) < max_beads:
                        # Avoid infinite loops in circular bead lists
                        bead_id = id(current)
                        if bead_id in seen_beads:
                            break
                        seen_beads.add(bead_id)

                        bead_info: dict[str, Any] = {}

                        # Page reference
                        if "/P" in current:
                            try:
                                page_obj = current["/P"]
                                for i, page in enumerate(pdf.pages):
                                    if page.obj == page_obj:
                                        bead_info["page"] = i + 1
                                        break
                            except Exception:
                                pass

                        # Bead rectangle (reading region)
                        if "/R" in current:
                            rect = get_object_value(current["/R"])
                            if rect and len(rect) == 4:
                                bead_info["rect"] = [float(v) for v in rect]

                        if bead_info:
                            beads.append(bead_info)

                        # Move to next bead in linked list
                        next_bead = current.get("/N")
                        if not next_bead or next_bead == first_bead:
                            break  # End of list or circular back to first
                        current = (
                            next_bead
                            if isinstance(next_bead, pikepdf.Dictionary)
                            else pdf.get_object(next_bead)
                        )

                thread_info["beads"] = beads
                thread_info["beadCount"] = len(beads)
                threads.append(thread_info)

            except Exception:
                pass

    except Exception:
        pass

    return threads


def extract_annotations(pdf: pikepdf.Pdf) -> list[dict]:
    """Extract all annotations with their positions."""
    annotations = []

    for page_num, page in enumerate(pdf.pages, 1):
        annots = page.get("/Annots")
        if not annots:
            continue

        for annot_ref in annots:
            try:
                annot = (
                    annot_ref
                    if isinstance(annot_ref, pikepdf.Dictionary)
                    else pdf.get_object(annot_ref)
                )
                annot_info: dict[str, Any] = {"page": page_num}

                if "/Subtype" in annot:
                    annot_info["subtype"] = str(annot["/Subtype"]).lstrip("/")

                if "/Rect" in annot:
                    rect = get_object_value(annot["/Rect"])
                    if rect and len(rect) == 4:
                        annot_info["rect"] = rect

                if "/Contents" in annot:
                    annot_info["contents"] = str(annot["/Contents"])

                if "/A" in annot:
                    action = get_object_value(annot["/A"])
                    if isinstance(action, dict) and "URI" in action:
                        annot_info["uri"] = action["URI"]

                if "/StructParent" in annot:
                    annot_info["structParent"] = int(annot["/StructParent"])

                annotations.append(annot_info)
            except Exception:
                pass

    return annotations


def extract_images_with_positions(pdf_path: str) -> list[dict]:
    """Extract image positions using pdfplumber."""
    images = []

    with pdfplumber.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages, 1):
            page_images = page.images
            for img in page_images:
                images.append(
                    {
                        "page": page_num,
                        "name": img.get("name", ""),
                        "rect": [
                            img.get("x0", 0),
                            img.get("top", 0),
                            img.get("x1", 0),
                            img.get("bottom", 0),
                        ],
                        "width": img.get("width", 0),
                        "height": img.get("height", 0),
                    }
                )

    return images


def extract_page_info(pdf: pikepdf.Pdf) -> list[dict]:
    """Extract page dimensions and properties."""
    pages = []

    for i, page in enumerate(pdf.pages, 1):
        page_info: dict[str, Any] = {"pageNum": i}

        # MediaBox defines page size
        media_box = page.get("/MediaBox")
        if media_box:
            box = get_object_value(media_box)
            if box and len(box) == 4:
                box = [float(v) for v in box]
                page_info["width"] = box[2] - box[0]
                page_info["height"] = box[3] - box[1]

        # CropBox may define visible area
        crop_box = page.get("/CropBox")
        if crop_box:
            box = get_object_value(crop_box)
            if box and len(box) == 4:
                box = [float(v) for v in box]
                page_info["cropBox"] = box

        # Rotation
        rotate = page.get("/Rotate")
        if rotate:
            page_info["rotate"] = int(rotate)

        pages.append(page_info)

    return pages


def extract_metadata(pdf: pikepdf.Pdf) -> dict:
    """Extract document metadata."""
    metadata: dict[str, Any] = {}

    # Title
    if pdf.docinfo and "/Title" in pdf.docinfo:
        metadata["title"] = str(pdf.docinfo["/Title"])

    # Language
    if "/Lang" in pdf.Root:
        metadata["lang"] = str(pdf.Root["/Lang"])

    # Check if tagged
    mark_info = pdf.Root.get("/MarkInfo")
    if mark_info:
        marked = mark_info.get("/Marked")
        metadata["tagged"] = bool(marked) if marked else False

    # Page count
    metadata["pageCount"] = len(pdf.pages)

    return metadata


def extract_mcid_positions(pdf: pikepdf.Pdf, pdf_path: str) -> dict[int, list[dict]]:
    """Extract positions of marked content (MCID) from pdfplumber's char data.

    pdfplumber already parses content streams and provides MCID on each character.
    We simply group characters by MCID and compute bounding boxes.

    Returns a mapping of page_number -> list of {mcid, rect, text, tag} dicts.
    """
    mcid_positions: dict[int, list[dict]] = {}

    with pdfplumber.open(pdf_path) as plumber_pdf:
        for page_num, page in enumerate(plumber_pdf.pages, 1):
            # Group characters by MCID
            mcid_chars: dict[int, list[dict]] = {}
            
            for char in page.chars:
                mcid = char.get('mcid')
                if mcid is not None:
                    if mcid not in mcid_chars:
                        mcid_chars[mcid] = []
                    mcid_chars[mcid].append(char)
            
            # Also check images for MCIDs
            for img in page.images:
                mcid = img.get('mcid')
                if mcid is not None:
                    if mcid not in mcid_chars:
                        mcid_chars[mcid] = []
                    # Store image with position info
                    mcid_chars[mcid].append({
                        'x0': img.get('x0', 0),
                        'x1': img.get('x1', 0),
                        'top': img.get('top', 0),
                        'bottom': img.get('bottom', 0),
                        'text': '',
                        'tag': 'Figure',
                        '_is_image': True
                    })
            
            # Build MCID info list for this page
            page_mcids = []
            for mcid, chars in sorted(mcid_chars.items()):
                if not chars:
                    continue
                
                # Compute bounding box
                x0 = min(c['x0'] for c in chars)
                y0 = min(c['top'] for c in chars)
                x1 = max(c['x1'] for c in chars)
                y1 = max(c['bottom'] for c in chars)
                
                # Extract text (skip images)
                text_chars = [c.get('text', '') for c in chars if not c.get('_is_image')]
                text = ''.join(text_chars).strip()
                
                # Get tag from first char (all chars in same MCID have same tag)
                tag = chars[0].get('tag', '')
                
                # Check if this is an image-only MCID
                is_image = any(c.get('_is_image') for c in chars)
                
                page_mcids.append({
                    'mcid': mcid,
                    'rect': [x0, y0, x1, y1],
                    'text': text[:50] if text else ('<Image>' if is_image else ''),
                    'tag': tag
                })
            
            if page_mcids:
                mcid_positions[page_num] = page_mcids

    return mcid_positions


def extract_artifacts(pdf_path: str) -> list[dict]:
    """Extract artifacts (non-content items marked as excluded from reading order).

    Artifacts are marked content with tag='Artifact' and no MCID. They include
    page numbers, headers/footers, decorative elements, etc.

    Returns a list of artifact dicts with page, rect, text, and artifactType.
    """
    artifacts = []

    with pdfplumber.open(pdf_path) as plumber_pdf:
        for page_num, page in enumerate(plumber_pdf.pages, 1):
            # Group artifact chars by contiguous runs (since they have no MCID)
            # We'll create one artifact entry per line of artifact text
            artifact_chars = [c for c in page.chars if c.get('tag') == 'Artifact']

            if not artifact_chars:
                continue

            # Group by approximate Y position (same line = same artifact block)
            # Use a tolerance for grouping chars on same line
            y_tolerance = 3.0
            current_group: list[dict] = []
            groups: list[list[dict]] = []

            for char in sorted(artifact_chars, key=lambda c: (c['top'], c['x0'])):
                if not current_group:
                    current_group.append(char)
                elif abs(char['top'] - current_group[-1]['top']) <= y_tolerance:
                    current_group.append(char)
                else:
                    groups.append(current_group)
                    current_group = [char]

            if current_group:
                groups.append(current_group)

            # Convert groups to artifact entries
            for chars in groups:
                x0 = min(c['x0'] for c in chars)
                y0 = min(c['top'] for c in chars)
                x1 = max(c['x1'] for c in chars)
                y1 = max(c['bottom'] for c in chars)
                text = ''.join(c.get('text', '') for c in chars).strip()

                artifacts.append({
                    'page': page_num,
                    'rect': [x0, y0, x1, y1],
                    'text': text[:100] if text else '',
                    'artifactType': 'Text',
                })

            # Also check images marked as artifacts
            artifact_images = [img for img in page.images if img.get('tag') == 'Artifact']
            for img in artifact_images:
                artifacts.append({
                    'page': page_num,
                    'rect': [
                        img.get('x0', 0),
                        img.get('top', 0),
                        img.get('x1', 0),
                        img.get('bottom', 0),
                    ],
                    'text': '',
                    'artifactType': 'Image',
                })

    return artifacts


def extract_for_visualization(pdf_path: str) -> dict:
    """Extract all data needed for visualization."""
    result: dict[str, Any] = {
        "filename": Path(pdf_path).name,
    }

    with pikepdf.Pdf.open(pdf_path) as pdf:
        result["metadata"] = extract_metadata(pdf)
        result["structureTree"] = extract_structure_tree(pdf)
        result["structTreeRootMetadata"] = extract_struct_tree_root_metadata(pdf)
        result["bookmarks"] = extract_bookmarks(pdf)
        result["pages"] = extract_page_info(pdf)
        result["annotations"] = extract_annotations(pdf)
        result["articleThreads"] = extract_article_threads(pdf)

        # Extract MCID positions
        result["mcidPositions"] = extract_mcid_positions(pdf, pdf_path)

    # Extract images with positions using pdfplumber
    result["images"] = extract_images_with_positions(pdf_path)

    # Extract artifacts (non-content items)
    result["artifacts"] = extract_artifacts(pdf_path)

    # Encode PDF as base64 for embedding
    pdf_bytes = Path(pdf_path).read_bytes()
    result["pdfBase64"] = base64.b64encode(pdf_bytes).decode("ascii")

    return result
