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

If you've modified `accessify-core`, you must reinstall it in this project's virtualenv:

```bash
cd accessify-check-cli
uv pip install -e ../accessify-core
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
