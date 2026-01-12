# Accessify Server

A FastAPI web server that converts PDFs to accessible PDFs using the Accessify Agent. Submit a PDF via the API, monitor processing status, and download the accessible result.

## Installation

```bash
cd accessify-server
uv sync
uv pip install -e ../accessify-core
```

## Configuration

Configuration via environment variables or `.env` file:

| Variable | Default | Description |
|----------|---------|-------------|
| `ACCESSIFY_HOST` | `0.0.0.0` | Server host |
| `ACCESSIFY_PORT` | `8000` | Server port |
| `ACCESSIFY_STORAGE_PATH` | `./storage` | Directory for uploads and outputs |
| `ACCESSIFY_MAX_UPLOAD_SIZE_MB` | `50` | Maximum upload file size |
| `ACCESSIFY_MAX_CONCURRENT_JOBS` | `3` | Maximum parallel jobs |
| `ACCESSIFY_JOB_TIMEOUT_SECONDS` | `600` | Job timeout (10 minutes) |
| `ACCESSIFY_AGENT_PATH` | `../accessify-agent` | Path to the agent directory |

The server also requires `ANTHROPIC_API_KEY` to be set for the agent to work.

## Usage

### Start the server

```bash
uv run uvicorn accessify_server.main:app --port 8000
```

### API Endpoints

#### Upload a PDF

```bash
curl -X POST http://localhost:8000/jobs \
  -F "file=@document.pdf"
```

Response:
```json
{
  "run_id": "job_7513f1c1a16b",
  "status": "pending",
  "created_at": "2026-01-12T11:21:44.908496Z",
  "original_filename": "document.pdf",
  "message": "Job queued for processing"
}
```

#### Check job status

```bash
curl http://localhost:8000/jobs/job_7513f1c1a16b
```

Response (processing):
```json
{
  "run_id": "job_7513f1c1a16b",
  "status": "processing",
  "created_at": "2026-01-12T11:21:44.908496Z",
  "started_at": "2026-01-12T11:21:44.913622Z",
  "progress": {
    "stage": "agent",
    "message": "Running accessibility agent..."
  }
}
```

Response (completed):
```json
{
  "run_id": "job_7513f1c1a16b",
  "status": "completed",
  "created_at": "2026-01-12T11:21:44.908496Z",
  "started_at": "2026-01-12T11:21:44.913622Z",
  "completed_at": "2026-01-12T11:24:47.933532Z",
  "result": {
    "title": "Document Title",
    "verification": {
      "marked": true,
      "struct_tree": true,
      "has_mcids": true,
      "has_nested_lists": true,
      "has_table_structure": true,
      "has_alt_text": true,
      "has_tagged_links": true,
      "outlines": true,
      "lang": "en-US"
    }
  },
  "download_url": "/jobs/job_7513f1c1a16b/download"
}
```

#### Download the accessible PDF

```bash
curl http://localhost:8000/jobs/job_7513f1c1a16b/download \
  -o accessible.pdf
```

#### Health check

```bash
curl http://localhost:8000/health
```

Response:
```json
{
  "status": "healthy",
  "version": "0.1.0",
  "active_jobs": 1,
  "queue_length": 2
}
```

## Job Status Lifecycle

```
pending → processing → completed
                    ↘ failed
```

- **pending**: Job created, waiting in queue
- **processing**: Agent is analyzing and converting the PDF
- **completed**: Accessible PDF ready for download
- **failed**: Error occurred (check `error` field for details)

## Project Structure

```
accessify_server/
├── main.py           # FastAPI app entry point
├── config.py         # Configuration settings
├── api/
│   ├── routes.py     # API endpoint handlers
│   └── schemas.py    # Request/response models
├── jobs/
│   ├── manager.py    # Job queue and lifecycle
│   └── processor.py  # Agent subprocess invocation
└── storage/
    └── filesystem.py # File storage management
```

## Development

Run with auto-reload:

```bash
ACCESSIFY_DEBUG=true uv run uvicorn accessify_server.main:app --reload
```

API documentation available at:
- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc
