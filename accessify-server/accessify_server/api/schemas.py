"""Pydantic schemas for API request/response models."""

from datetime import datetime
from typing import Optional, Dict, Any

from pydantic import BaseModel


class JobCreateResponse(BaseModel):
    """Response when a job is created."""

    run_id: str
    status: str
    created_at: datetime
    original_filename: str
    message: str


class JobProgress(BaseModel):
    """Progress information for a running job."""

    stage: str
    message: str


class JobResult(BaseModel):
    """Result information for a completed job."""

    title: Optional[str] = None
    elements_processed: int = 0
    mcids_created: int = 0
    links_created: int = 0
    bookmarks_added: int = 0
    verification: Dict[str, Any] = {}


class JobError(BaseModel):
    """Error information for a failed job."""

    code: str
    message: str
    details: Optional[str] = None


class JobStatusResponse(BaseModel):
    """Response for job status queries."""

    run_id: str
    status: str
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    failed_at: Optional[datetime] = None
    progress: Optional[JobProgress] = None
    result: Optional[JobResult] = None
    error: Optional[JobError] = None
    download_url: Optional[str] = None


class HealthResponse(BaseModel):
    """Response for health check endpoint."""

    status: str
    version: str
    active_jobs: int
    queue_length: int


class ErrorResponse(BaseModel):
    """Standard error response."""

    detail: str
    error_code: str
