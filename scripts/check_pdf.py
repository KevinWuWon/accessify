#!/usr/bin/env python3
"""Run all accessibility checks on a PDF and print results."""

import sys
from pathlib import Path

# Add accessify-core to path for standalone execution
sys.path.insert(0, str(Path(__file__).parent.parent / "accessify-core"))

from accessify_core import run_all_checks


def main():
    if len(sys.argv) < 2:
        print("Usage: python check_pdf.py <pdf_path>")
        print("Example: python check_pdf.py outputs/syllabus8.pdf")
        sys.exit(1)

    pdf_path = sys.argv[1]
    
    if not Path(pdf_path).exists():
        print(f"Error: File not found: {pdf_path}")
        sys.exit(1)

    results = run_all_checks(pdf_path)
    
    passed = 0
    failed = 0
    manual = 0
    
    for category, data in results.items():
        print(f"\n=== {category.upper()} ===")
        if "results" in data:
            for rule, status in data["results"].items():
                print(f"  {rule}: {status}")
                if status == "Passed":
                    passed += 1
                elif status == "Failed":
                    failed += 1
                else:
                    manual += 1

    print(f"\n=== SUMMARY ===")
    print(f"Passed: {passed}")
    print(f"Failed: {failed}")
    print(f"Needs manual check: {manual}")
    
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
