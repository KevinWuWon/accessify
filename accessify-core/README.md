# accessify-core

Core PDF accessibility processing library for extracting, annotating, verifying, and checking PDF accessibility features.

## Development

### Updating Dependent Projects

When you modify `accessify-core`, dependent projects (`accessify-agent`, `accessify-check-cli`) won't automatically pick up changes due to uv's aggressive caching. You must clear the cache and recreate virtual environments:

```bash
# Clear the uv cache for this package
uv cache clean

# In each dependent project, recreate the venv
cd ../accessify-agent
rm -rf .venv && uv sync

cd ../accessify-check-cli
rm -rf .venv && uv sync
```

**Why this is necessary:**
- `uv sync` and `uv pip install -e` cache built wheels
- Simply re-running these commands uses the cached (stale) version
- The cache persists across venv recreations unless explicitly cleared

### Verifying Changes Are Applied

To confirm your changes are being used:

```bash
uv run python -c "
import inspect
from accessify_core.annotation import add_metadata  # or whatever function you changed
print('expected_string' in inspect.getsource(add_metadata))
"
```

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
