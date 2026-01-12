"""FastAPI application entry point."""

from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI

from .api import router
from .config import settings
from .jobs import JobManager
from .jobs.processor import create_processor
from .storage import FileStorage

# Load environment variables
load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager.

    Sets up storage, job manager, and background processor on startup.
    Cleans up on shutdown.
    """
    # Initialize storage
    storage = FileStorage(Path(settings.storage_path).resolve())
    app.state.storage = storage
    app.state.settings = settings

    # Initialize job manager
    job_manager = JobManager(max_concurrent=settings.max_concurrent_jobs)
    app.state.job_manager = job_manager

    # Set up the job processor
    agent_path = Path(settings.agent_path).resolve()
    processor = create_processor(
        job_manager=job_manager,
        agent_path=agent_path,
        timeout_seconds=settings.job_timeout_seconds,
    )
    job_manager.set_processor(processor)

    # Start background queue processor
    await job_manager.start_queue_processor()

    print(f"Accessify Server started")
    print(f"  Storage: {storage.base}")
    print(f"  Agent: {agent_path}")
    print(f"  Max concurrent jobs: {settings.max_concurrent_jobs}")

    yield

    # Cleanup
    await job_manager.stop_queue_processor()
    print("Accessify Server stopped")


# Create FastAPI application
app = FastAPI(
    title="Accessify Server",
    description="API for converting PDFs to accessible PDFs",
    version="0.1.0",
    lifespan=lifespan,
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
