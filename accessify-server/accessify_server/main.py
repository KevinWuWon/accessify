"""FastAPI application entry point."""

from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import router
from .config import settings
from .jobs import JobManager
from .jobs.processor import create_processor
from .storage import TempStorage
from .convex_client import ConvexClient
from .blob_storage import BlobStorage

# Load environment variables
load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager.

    Sets up storage, Convex client, blob storage, job manager,
    and background processor on startup. Cleans up on shutdown.
    """
    # Initialize temp storage
    temp_path = Path(settings.temp_dir).resolve()
    storage = TempStorage(temp_path)
    app.state.storage = storage
    app.state.settings = settings

    # Initialize Convex client
    convex = ConvexClient(settings.convex_url, settings.convex_deploy_key)
    app.state.convex = convex

    # Initialize blob storage
    blob_storage = BlobStorage(settings.blob_read_write_token)
    app.state.blob_storage = blob_storage

    # Initialize job manager
    job_manager = JobManager(max_concurrent=settings.max_concurrent_jobs)
    app.state.job_manager = job_manager

    # Set up the job processor
    agent_path = Path(settings.agent_path).resolve()
    processor = create_processor(
        convex=convex,
        blob_storage=blob_storage,
        agent_path=agent_path,
        timeout_seconds=settings.job_timeout_seconds,
    )
    job_manager.set_processor(processor)

    # Start background queue processor
    await job_manager.start_queue_processor()

    print(f"Accessify Server started")
    print(f"  Temp storage: {temp_path}")
    print(f"  Agent: {agent_path}")
    print(f"  Max concurrent jobs: {settings.max_concurrent_jobs}")
    print(f"  Convex URL: {settings.convex_url}")

    yield

    # Cleanup
    await job_manager.stop_queue_processor()
    await convex.close()
    await blob_storage.close()
    print("Accessify Server stopped")


# Create FastAPI application
app = FastAPI(
    title="Accessify Server",
    description="API for converting PDFs to accessible PDFs",
    version="0.1.0",
    lifespan=lifespan,
)

# Add CORS middleware for web frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include API routes
app.include_router(router)


def main():
    """Run the server using uvicorn."""
    import uvicorn

    uvicorn.run(
        "accessify_server.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
    )


if __name__ == "__main__":
    main()
