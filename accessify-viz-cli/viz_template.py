"""HTML template generation for PDF accessibility visualization."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader


def render_viz_html(data: dict[str, Any], pdf_path: str) -> str:
    """Generate the standalone HTML visualization using Jinja2."""

    # Set up Jinja2 environment with custom delimiters to avoid conflicts with Vue
    template_dir = Path(__file__).parent
    env = Environment(
        loader=FileSystemLoader(template_dir),
        variable_start_string='{$',
        variable_end_string='$}',
    )

    # Load template
    template = env.get_template('viz_template.html.j2')

    # Serialize data for embedding in JavaScript
    json_data = json.dumps(data, ensure_ascii=False)

    # Render template
    return template.render(
        filename=data.get("filename", "Unknown"),
        json_data=json_data,
    )
