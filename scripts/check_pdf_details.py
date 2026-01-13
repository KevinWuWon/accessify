#!/usr/bin/env python3
"""Run accessibility checks and show details for failures."""

import sys
from pathlib import Path

# Add accessify-core to path for standalone execution
sys.path.insert(0, str(Path(__file__).parent.parent / "accessify-core"))

from accessify_core import run_all_checks


def main():
    if len(sys.argv) < 2:
        print("Usage: python check_pdf_details.py <pdf_path>")
        print("Example: python check_pdf_details.py outputs/syllabus8.pdf")
        sys.exit(1)

    pdf_path = sys.argv[1]
    
    if not Path(pdf_path).exists():
        print(f"Error: File not found: {pdf_path}")
        sys.exit(1)

    results = run_all_checks(pdf_path)
    
    passed = 0
    failed = 0
    manual = 0
    
    for cat, data in results.items():
        for rule, status in data.get("results", {}).items():
            if status == "Passed":
                passed += 1
            elif status == "Failed":
                failed += 1
                print(f"FAILED: {cat}.{rule}")
                # Show relevant details
                details = data.get("details", {})
                for k, v in details.items():
                    if "missing" in k.lower() or "without" in k.lower() or "issues" in k.lower():
                        if v:
                            v_str = str(v)
                            if len(v_str) > 100:
                                v_str = v_str[:100] + "..."
                            print(f"  {k}: {v_str}")
            else:
                manual += 1

    print(f"\n=== SUMMARY ===")
    print(f"Passed: {passed}")
    print(f"Failed: {failed}")
    print(f"Needs manual check: {manual}")
    
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
