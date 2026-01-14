# AGENTS.md - Accessify Development Guide

## Project Structure

This is a monorepo with multiple Python packages:

```
accessify/
├── accessify-core/       # Core library (extraction, annotation, verification, checks)
├── accessify-agent/      # Claude Agent SDK app for PDF conversion
├── accessify-check-cli/  # Claude Agent SDK app for accessibility checking
├── accessify-server/     # Web server (if applicable)
├── accessify-web/        # Frontend (if applicable)
├── samples/              # Input PDFs for testing. foo.pdf is an input; foo_accessible.pdf is a ground truth accessible version of it.
├── outputs/              # Generated accessible PDFs and reports. Should be numbered in ascending order.
├── scripts/              # Helper scripts to do analysis
├── pdfplumber/           # A git repo that holds a dependency we customise for our needs
```

## Package Management

All packages use **uv** for dependency management.

### Running Commands

```bash
# Run any Python command in a package
cd accessify-agent
uv run python main.py ../samples/syllabus.pdf ../outputs/output.pdf

# Run ad-hoc Python with the package's dependencies
uv run python -c "from accessify_core import run_all_checks; print(run_all_checks('file.pdf'))"
```

### CRITICAL: Reinstalling Core After Changes

When you modify `accessify-core`, dependent packages cache the old version. **You must reinstall**:

```bash
cd accessify-agent  # or accessify-check-cli
uv sync --reinstall-package accessify-core
```

Without this, your core changes won't be picked up!

## Running Accessibility Checks

### Quick Check (No Agent API Needed)

Run checks directly using the core library - no Claude API credits required:

```bash
cd accessify-core
uv run python -c "
from accessify_core import run_all_checks
results = run_all_checks('../outputs/syllabus8.pdf')
for category, data in results.items():
    print(f'\n=== {category.upper()} ===')
    if 'results' in data:
        for rule, status in data['results'].items():
            print(f'  {rule}: {status}')
"
```

### Individual Check Functions

```python
from accessify_core import (
    check_document,        # Document-level: permission, tagged, language, title, bookmarks
    check_page_content,    # Page content: tagged content, annotations, tab order
    check_forms,           # Form fields and descriptions
    check_alternate_text,  # Figures, links, formulas alt text
    check_tables,          # Table structure, headers, scope, spans
    check_lists,           # List structure, numbering
    check_headings,        # Heading hierarchy
    check_reading_order,   # Reading order (always manual check)
)
```

### Summary with Failure Details

```bash
uv run python -c "
from accessify_core import run_all_checks
results = run_all_checks('../outputs/file.pdf')
passed = failed = manual = 0
for cat, data in results.items():
    for rule, status in data.get('results', {}).items():
        if status == 'Passed': passed += 1
        elif status == 'Failed':
            failed += 1
            print(f'FAILED: {cat}.{rule}')
            # Show details
            details = data.get('details', {})
            for k, v in details.items():
                if 'missing' in k.lower() or 'without' in k.lower():
                    if v: print(f'  {k}: {v[:5]}...' if len(str(v)) > 50 else f'  {k}: {v}')
        else: manual += 1
print(f'\nPassed: {passed}, Failed: {failed}, Manual: {manual}')
"
```

## Deep PDF Analysis

Use the `analyze_accessibility.py` script to compare PDFs in detail:

```bash
# Compare your output to a known-good accessible PDF
python scripts/analyze_accessibility.py

# Edit the script to change which files to compare (bottom of file)
```

This shows:
- Root properties (MarkInfo, ViewerPreferences)
- Complete structure tree with attributes
- Outlines/bookmarks
- Annotations (links, etc.)
- XObjects (images)

### Inspecting PDF Structure Manually

```python
import pikepdf
pdf = pikepdf.open('file.pdf')

# Check if tagged
print(pdf.Root.get('/MarkInfo'))  # Should have /Marked = true

# Check structure tree
struct_tree = pdf.Root.get('/StructTreeRoot')
print(struct_tree.keys())

# Check annotations on page 0
annots = pdf.pages[0].get('/Annots')
for a in annots:
    print(a.get('/Subtype'), a.get('/StructParent'), a.get('/Contents'))
```

## Key Accessibility Requirements

### What Makes Checks Pass

| Check | Requirement |
|-------|-------------|
| `link_struct_parent` | Link annotations need `/StructParent` attribute |
| `link_contents` | Link annotations need `/Contents` attribute |
| `explicit_mcr` | Content elements (P, H1-H6, TH, TD, Figure) need MCID references |
| `header_scope` | TH elements need `/Scope` in `/A` attribute dict |
| `header_cell_spans` | TH elements need `/ColSpan` and `/RowSpan` in `/A` |
| `list_numbering` | L elements need `/ListNumbering` in `/A` attribute dict |

### Structure Element Attributes

```python
# For TH cells - add to create_struct_elem in annotation.py
attrs = Dictionary({
    "/O": Name("/Table"),
    "/Scope": Name("/Column"),  # or /Row
    "/ColSpan": 1,
    "/RowSpan": 1,
})
struct_elem["/A"] = attrs

# For L (list) elements
attrs = Dictionary({
    "/O": Name("/List"),
    "/ListNumbering": Name("/Disc"),  # or /Decimal, /Circle, etc.
})

# For Link annotations
link_annot["/StructParent"] = struct_parent_idx
link_annot["/Contents"] = String(link_text)
```

## Running the Agent

### Generate Accessible PDF

```bash
cd accessify-agent
uv run python main.py ../samples/syllabus.pdf ../outputs/syllabus_out.pdf
```

### Generate Accessibility Report

```bash
cd accessify-check-cli
uv run python main.py ../outputs/syllabus_out.pdf > report.md
```

## Content Stream Operations

The `inject_mcids_into_page` function in `annotation.py` wraps content operators:

- **Text operators**: `Tj`, `TJ`, `'`, `"` - wrap with BDC/EMC for text elements
- **Image operators**: `Do` - wrap for Figure elements
- **Unmarked content**: Wrapped as `/Artifact`

## Common Issues

### "API rate limit hit"
The agent uses Claude API. Use direct core library calls for testing.

### "Changes not taking effect"
Run `uv sync --reinstall-package accessify-core` in the dependent package.

### "No MCIDs on table cells"
Table cells (TH/TD) extracted separately don't get MCIDs automatically. 
Need to match cell text to content stream text operators.

### "Figure has no content reference"
Figures need the `Do` operator wrapped with BDC/EMC containing MCID.

## Testing Workflow

1. Make changes to `accessify-core`
2. Reinstall in agent: `cd accessify-agent && uv sync --reinstall-package accessify-core`
3. Test directly: `uv run python -c "..."`  
4. If working, run full agent: `uv run python main.py ...`
5. Verify with checks: `cd accessify-core && uv run python -c "from accessify_core import run_all_checks..."`
