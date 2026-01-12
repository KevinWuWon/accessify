"""Pydantic schemas for API request/response models."""

from pydantic import BaseModel


class JobCreateResponse(BaseModel):
    """Response when a job is created."""

    job_id: str
    message: str


class HealthResponse(BaseModel):
    """Response for health check endpoint."""

    status: str
    version: str
    active_jobs: int
    queue_length: int
