# Accessify Check CLI

A Claude Agent SDK CLI for evaluating PDF accessibility. The agent analyzes PDFs for accessibility compliance and generates detailed markdown reports.

## Requirements

- Python 3.10+
- [uv](https://docs.astral.sh/uv/) package manager
- `ANTHROPIC_API_KEY` environment variable (or `.env` file)

## Usage

```bash
cd accessify-check-cli

# Run with output to stdout (agent progress goes to stderr)
uv run python main.py input.pdf 2> /dev/null > report.md
```

The agent will:
1. Run automated accessibility checks on the PDF
2. Visually examine the PDF for manual check items (e.g., color contrast)
3. Generate a comprehensive markdown report

### Output

- **stdout**: The accessibility report (markdown format)
- **stderr**: Agent progress (tool usage, status updates)

This allows you to pipe the report to a file while watching progress:

```bash
uv run python main.py document.pdf > accessibility-report.md
```

## Updating Local Dependencies

If you've modified `accessify-core`, you must reinstall it in this project's virtualenv:

```bash
cd accessify-check-cli
uv pip install -e ../accessify-core
```

## Accessibility Checks

The tool evaluates:

- **Document**: Tagged PDF, language, title, bookmarks, permissions
- **Page Content**: Tagged content, annotations, tab order, scripts
- **Forms**: Tagged fields, field descriptions
- **Alternate Text**: Figures, nested alt text, associations
- **Tables**: Structure, headers, regularity, summaries
- **Lists**: Proper nesting of list items
- **Headings**: Appropriate heading hierarchy

## Report Format

The generated report includes:
- Summary with pass/fail/manual check counts
- Detailed tables for each accessibility category
- Status values: Passed, Failed, or Needs manual check
