# accessify-core

Core PDF accessibility processing library for extracting, annotating, verifying, and checking PDF accessibility features.

## Development

Dependent packages (`accessify-agent`, `accessify-check-cli`, etc.) use editable installs, so changes to this library are picked up immediately—no reinstall needed.

### Running Tests

After making changes, test with the full workflow:

```bash
# Generate accessible PDF
cd accessify-agent
uv run python main.py ../samples/syllabus.pdf ../outputs/test.pdf

# Check accessibility
cd ../accessify-check-cli
uv run python main.py ../outputs/test.pdf 2>/dev/null
```

The check CLI should report **0 Failed** for a fully accessible PDF.
