# Accessify Agent

A Claude Agent SDK application that converts non-accessible PDFs into fully accessible PDFs with proper structure tree linking, semantic annotations, and metadata.

## Features

- Extracts text, images, links, and tables from PDFs
- Uses Claude's vision to understand document structure
- Creates proper accessibility annotations (headings, lists, tables, figures)
- Generates accessible PDFs with:
  - Structure tree with MCIDs
  - Properly nested lists (L → LI → LBody)
  - Table structure (Table → TR → TH/TD)
  - Alt text for figures
  - Tagged links with URIs
  - Bookmarks for navigation
  - Document metadata (title, author, language)

## Requirements

- Python 3.10 or higher
- Claude API key from [console.anthropic.com](https://console.anthropic.com/)

## Setup

1. Install dependencies with uv:
   ```bash
   uv sync
   ```

   Or with pip:
   ```bash
   pip install -e .
   ```

2. Configure your API key:
   ```bash
   cp .env.example .env
   # Edit .env and add your ANTHROPIC_API_KEY
   ```

## Usage

```bash
uv run python main.py input.pdf [output.pdf]
```

If `output.pdf` is not specified, creates `input_accessible.pdf`.

## Updating Local Dependencies

If you've modified `accessify-core`, the changes won't be picked up automatically due to uv's aggressive caching. You must clear the cache and recreate the virtual environment:

```bash
# Clear the uv cache
uv cache clean

# Recreate the venv
rm -rf .venv && uv sync
```

**Why this is necessary:**
- `uv sync` and `uv pip install -e` cache built wheels
- Simply re-running these commands uses the cached (stale) version
- The cache persists across venv recreations unless explicitly cleared

To verify your changes are applied:

```bash
uv run python -c "
import inspect
from accessify_core.annotation import some_function
print('expected_change' in inspect.getsource(some_function))
"
```

## How It Works

The agent follows a 5-step workflow:

1. **Extract** - Extracts all text elements, images, links, and tables from the PDF
2. **Analyze** - Uses Claude's vision to understand the document's visual structure
3. **Annotate** - Creates semantic annotations (headings, lists, tables, figures)
4. **Apply** - Applies annotations to create the accessible PDF
5. **Verify** - Confirms all accessibility checks pass

## Architecture

```
accessify-agent/
├── main.py          # Agent entry point
└── tools/           # MCP tools + PDF processing
    ├── extract.py   # extract_elements tool
    ├── apply.py     # apply_annotations tool
    ├── verify.py    # verify_accessibility tool
    ├── extract_for_annotation.py      # PDF extraction logic
    └── apply_accessibility_annotations.py  # PDF tagging logic
```

## Development

Run type checking:
```bash
uv run pyright
```

## License

MIT
