"""API routes for the accessify server."""

from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse

from .schemas import (
    JobCreateResponse,
    JobStatusResponse,
    JobProgress,
    JobResult,
    HealthResponse,
)
from ..jobs import JobStatus

router = APIRouter()


@router.post("/jobs", response_model=JobCreateResponse, status_code=201)
async def create_job(request: Request, file: UploadFile = File(...)) -> JobCreateResponse:
    """Upload a PDF and create a new accessibility processing job.

    Args:
        request: FastAPI request object (contains app state).
        file: The uploaded PDF file.

    Returns:
        Job creation response with run_id.
    """
    # Validate file type
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=400,
            detail={"detail": "File must be a PDF", "error_code": "INVALID_FILE_TYPE"},
        )

    # Validate file size
    max_size = request.app.state.settings.max_upload_size_mb * 1024 * 1024
    content = await file.read()

    if len(content) > max_size:
        raise HTTPException(
            status_code=413,
            detail={
                "detail": f"File too large. Maximum size is {request.app.state.settings.max_upload_size_mb}MB",
                "error_code": "FILE_TOO_LARGE",
            },
        )

    # Save the file
    storage = request.app.state.storage
    job_manager = request.app.state.job_manager

    # Create job first to get run_id
    temp_job = await job_manager.create_job(
        filename=file.filename,
        input_path="",  # Will be updated
        output_path="",  # Will be updated
    )

    # Save file and update paths
    input_path = storage.save_upload(temp_job.run_id, content, file.filename)
    output_path = storage.get_output_path(temp_job.run_id)

    # Update job with actual paths
    temp_job.input_path = str(input_path)
    temp_job.output_path = str(output_path)

    return JobCreateResponse(
        run_id=temp_job.run_id,
        status=temp_job.status.value,
        created_at=temp_job.created_at,
        original_filename=file.filename,
        message="Job queued for processing",
    )


@router.get("/jobs/{run_id}", response_model=JobStatusResponse)
async def get_job_status(request: Request, run_id: str) -> JobStatusResponse:
    """Get the status of a job.

    Args:
        request: FastAPI request object.
        run_id: The job identifier.

    Returns:
        Job status response.
    """
    job_manager = request.app.state.job_manager
    job = await job_manager.get_job(run_id)

    if not job:
        raise HTTPException(
            status_code=404,
            detail={"detail": "Job not found", "error_code": "JOB_NOT_FOUND"},
        )

    # Build response
    response = JobStatusResponse(
        run_id=job.run_id,
        status=job.status.value,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
        failed_at=job.failed_at,
    )

    # Add progress if processing
    if job.progress:
        response.progress = JobProgress(
            stage=job.progress.stage,
            message=job.progress.message,
        )

    # Add result if completed
    if job.status == JobStatus.COMPLETED and job.result:
        response.result = JobResult(
            title=job.result.title,
            elements_processed=job.result.elements_processed,
            mcids_created=job.result.mcids_created,
            links_created=job.result.links_created,
            bookmarks_added=job.result.bookmarks_added,
            verification=job.result.verification,
        )
        response.download_url = f"/jobs/{run_id}/download"

    # Add error if failed
    if job.status == JobStatus.FAILED and job.error:
        from .schemas import JobError

        response.error = JobError(
            code=job.error.code,
            message=job.error.message,
            details=job.error.details,
        )

    return response


@router.get("/jobs/{run_id}/download")
async def download_job_result(request: Request, run_id: str) -> FileResponse:
    """Download the processed accessible PDF.

    Args:
        request: FastAPI request object.
        run_id: The job identifier.

    Returns:
        The accessible PDF file.
    """
    job_manager = request.app.state.job_manager
    storage = request.app.state.storage

    job = await job_manager.get_job(run_id)

    if not job:
        raise HTTPException(
            status_code=404,
            detail={"detail": "Job not found", "error_code": "JOB_NOT_FOUND"},
        )

    if job.status != JobStatus.COMPLETED:
        raise HTTPException(
            status_code=400,
            detail={"detail": "Job is not complete", "error_code": "JOB_NOT_COMPLETE"},
        )

    output_path = storage.get_output_path(run_id)
    if not output_path.exists():
        raise HTTPException(
            status_code=404,
            detail={"detail": "Output file not found", "error_code": "OUTPUT_NOT_FOUND"},
        )

    # Generate download filename
    original = storage.get_original_filename(run_id) or "document.pdf"
    download_name = Path(original).stem + "_accessible.pdf"

    return FileResponse(
        path=output_path,
        media_type="application/pdf",
        filename=download_name,
    )


@router.get("/health", response_model=HealthResponse)
async def health_check(request: Request) -> HealthResponse:
    """Health check endpoint.

    Args:
        request: FastAPI request object.

    Returns:
        Health status response.
    """
    job_manager = request.app.state.job_manager
    stats = job_manager.stats

    return HealthResponse(
        status="healthy",
        version="0.1.0",
        active_jobs=stats["active_jobs"],
        queue_length=stats["queue_length"],
    )
