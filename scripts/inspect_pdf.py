#!/usr/bin/env python3
"""Inspect PDF structure for debugging accessibility issues."""

import sys
from pathlib import Path

import pikepdf


def main():
    if len(sys.argv) < 2:
        print("Usage: python inspect_pdf.py <pdf_path>")
        print("Example: python inspect_pdf.py outputs/syllabus8.pdf")
        sys.exit(1)

    pdf_path = sys.argv[1]
    
    if not Path(pdf_path).exists():
        print(f"Error: File not found: {pdf_path}")
        sys.exit(1)

    pdf = pikepdf.open(pdf_path)
    root = pdf.Root

    print("=== DOCUMENT INFO ===")
    print(f"Pages: {len(pdf.pages)}")
    print(f"Language: {root.get('/Lang')}")
    
    # MarkInfo
    mark_info = root.get("/MarkInfo")
    print(f"MarkInfo: {mark_info}")
    
    # ViewerPreferences
    vp = root.get("/ViewerPreferences")
    print(f"ViewerPreferences: {vp}")
    
    # Title
    if pdf.docinfo:
        print(f"Title: {pdf.docinfo.get('/Title')}")

    print("\n=== STRUCTURE TREE ===")
    struct_tree = root.get("/StructTreeRoot")
    if struct_tree:
        print(f"Has StructTreeRoot: Yes")
        print(f"RoleMap keys: {list(struct_tree.get('/RoleMap', {}).keys())}")
        
        # Count structure elements
        def count_elements(obj, counts=None):
            if counts is None:
                counts = {}
            if obj is None or isinstance(obj, int):
                return counts
            if isinstance(obj, (pikepdf.Array, list)):
                for item in obj:
                    count_elements(item, counts)
                return counts
            try:
                s = obj.get("/S")
                if s:
                    tag = str(s)
                    counts[tag] = counts.get(tag, 0) + 1
                k = obj.get("/K")
                if k:
                    count_elements(k, counts)
            except:
                pass
            return counts
        
        counts = count_elements(struct_tree.get("/K"))
        print(f"Element counts: {counts}")
    else:
        print("Has StructTreeRoot: No")

    print("\n=== ANNOTATIONS ===")
    for i, page in enumerate(pdf.pages):
        annots = page.get("/Annots")
        if annots:
            print(f"Page {i}: {len(annots)} annotations")
            for j, annot in enumerate(annots):
                subtype = annot.get("/Subtype")
                if subtype and str(subtype) == "/Link":
                    struct_parent = annot.get("/StructParent")
                    contents = annot.get("/Contents")
                    print(f"  Link {j}: StructParent={struct_parent}, Contents={contents}")


if __name__ == "__main__":
    main()
