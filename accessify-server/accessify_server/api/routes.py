"""API routes for the accessify server."""

from fastapi import APIRouter, File, HTTPException, UploadFile, Request

from .schemas import JobCreateResponse, HealthResponse

router = APIRouter()


@router.post("/jobs", response_model=JobCreateResponse, status_code=201)
async def create_job(request: Request, file: UploadFile = File(...)) -> JobCreateResponse:
    """Upload a PDF and create a new accessibility processing job.

    This endpoint:
    1. Validates the uploaded PDF
    2. Creates a job in Convex with status "pending"
    3. Queues the job for background processing
    4. Returns the job ID immediately

    The background processor will:
    - Update Convex status to "processing"
    - Run the accessibility agent
    - Upload output to Vercel Blob
    - Update Convex with completion status and output URL

    Args:
        request: FastAPI request object (contains app state).
        file: The uploaded PDF file.

    Returns:
        Job creation response with job_id (Convex document ID).
    """
    # Validate file type
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=400,
            detail="File must be a PDF",
        )

    # Validate file size
    max_size = request.app.state.settings.max_upload_size_mb * 1024 * 1024
    content = await file.read()

    if len(content) > max_size:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Maximum size is {request.app.state.settings.max_upload_size_mb}MB",
        )

    storage = request.app.state.storage
    job_manager = request.app.state.job_manager
    convex = request.app.state.convex

    # Create job in Convex first to get the job ID
    try:
        job_id = await convex.mutation("jobs:create", {
            "originalFilename": file.filename,
        })
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to create job: {str(e)}",
        )

    # Save file to temp storage
    input_path = storage.save_upload(job_id, content, file.filename)
    output_path = storage.get_output_path(job_id)

    # Queue for background processing
    await job_manager.queue_job(
        job_id=job_id,
        input_path=str(input_path),
        output_path=str(output_path),
        original_filename=file.filename,
    )

    return JobCreateResponse(
        job_id=job_id,
        message="Job created and queued for processing",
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
