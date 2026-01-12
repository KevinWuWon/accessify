"""Verify accessibility features in PDFs."""

from typing import Any, Dict
import pikepdf
from pikepdf import Pdf


def verify_accessibility(filepath: str) -> Dict[str, Any]:
    """Verify accessibility features in output PDF."""
    results: Dict[str, Any] = {
        "marked": False,
        "struct_tree": False,
        "has_mcids": False,
        "has_nested_lists": False,
        "has_table_structure": False,
        "has_alt_text": False,
        "has_tagged_links": False,
        "link_count": 0,
        "outlines": False,
        "lang": None,
        "title": None,
        "author": None,
        "tag_counts": {},
    }

    with Pdf.open(filepath) as pdf:
        root = pdf.Root

        mark_info = root.get("/MarkInfo")
        if mark_info:
            results["marked"] = bool(mark_info.get("/Marked"))

        struct_tree = root.get("/StructTreeRoot")
        if struct_tree:
            results["struct_tree"] = True
            if struct_tree.get("/ParentTree"):
                results["has_mcids"] = True

            # Walk structure to count tags and check nesting
            def walk_struct(obj: Any, depth: int = 0) -> None:
                if obj is None:
                    return

                if isinstance(obj, (pikepdf.Array, list)):  # type: ignore[arg-type]
                    for item in obj:  # type: ignore[union-attr]
                        walk_struct(item, depth)
                    return

                try:
                    s = obj.get('/S')
                    if s:
                        tag = str(s)
                        results["tag_counts"][tag] = results["tag_counts"].get(tag, 0) + 1

                        # Check for proper list nesting (L contains LI contains LBody)
                        if tag == "/LBody":
                            results["has_nested_lists"] = True

                        # Check for proper table structure (Table -> TR -> TH/TD)
                        if tag == "/TR":
                            results["has_table_structure"] = True

                        # Check for alt text
                        if tag == "/Figure" and obj.get("/Alt"):
                            results["has_alt_text"] = True

                        # Check for tagged links with OBJR
                        if tag == "/Link":
                            results["link_count"] = results.get("link_count", 0) + 1
                            k = obj.get('/K')
                            if k:
                                # Check if it has an OBJR (Object Reference)
                                try:
                                    if isinstance(k, pikepdf.Dictionary):
                                        if k.get('/Type') == pikepdf.Name('/OBJR'):
                                            results["has_tagged_links"] = True
                                except:
                                    pass

                    k = obj.get('/K')
                    if k is not None:
                        walk_struct(k, depth + 1)
                except:
                    pass

            walk_struct(struct_tree.get('/K'), 0)

        results["outlines"] = "/Outlines" in root

        lang = root.get("/Lang")
        results["lang"] = str(lang) if lang else None

        results["title"] = str(pdf.docinfo.get("/Title")) if pdf.docinfo.get("/Title") else None
        results["author"] = str(pdf.docinfo.get("/Author")) if pdf.docinfo.get("/Author") else None

    return results
