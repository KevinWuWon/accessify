"""Job lifecycle management."""

import asyncio
import uuid
from collections import deque
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, Optional, Any

from pydantic import BaseModel


class JobStatus(str, Enum):
    """Job status states."""

    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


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


class Job(BaseModel):
    """Represents a PDF processing job."""

    run_id: str
    status: JobStatus
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    failed_at: Optional[datetime] = None
    progress: Optional[JobProgress] = None
    original_filename: str
    input_path: str
    output_path: Optional[str] = None
    result: Optional[JobResult] = None
    error: Optional[JobError] = None


class JobManager:
    """Manages job lifecycle and queue processing."""

    def __init__(self, max_concurrent: int = 3):
        """Initialize job manager.

        Args:
            max_concurrent: Maximum number of jobs to process concurrently.
        """
        self.jobs: Dict[str, Job] = {}
        self.queue: deque[str] = deque()
        self.max_concurrent = max_concurrent
        self.active_count = 0
        self._lock = asyncio.Lock()
        self._processor_task: Optional[asyncio.Task] = None
        self._process_job_callback: Optional[Any] = None

    def set_processor(self, callback: Any) -> None:
        """Set the callback function for processing jobs.

        Args:
            callback: Async function that takes (job, storage) and processes the PDF.
        """
        self._process_job_callback = callback

    async def create_job(self, filename: str, input_path: str, output_path: str) -> Job:
        """Create a new job and add to queue.

        Args:
            filename: Original filename of the uploaded PDF.
            input_path: Path to the uploaded PDF.
            output_path: Path where the output should be saved.

        Returns:
            The created Job object.
        """
        run_id = f"job_{uuid.uuid4().hex[:12]}"

        job = Job(
            run_id=run_id,
            status=JobStatus.PENDING,
            created_at=datetime.now(timezone.utc),
            original_filename=filename,
            input_path=input_path,
            output_path=output_path,
        )

        async with self._lock:
            self.jobs[run_id] = job
            self.queue.append(run_id)

        return job

    async def get_job(self, run_id: str) -> Optional[Job]:
        """Get a job by its ID.

        Args:
            run_id: The job identifier.

        Returns:
            The Job object or None if not found.
        """
        return self.jobs.get(run_id)

    async def update_job_status(
        self,
        run_id: str,
        status: JobStatus,
        progress: Optional[JobProgress] = None,
        result: Optional[JobResult] = None,
        error: Optional[JobError] = None,
    ) -> None:
        """Update a job's status.

        Args:
            run_id: The job identifier.
            status: New status.
            progress: Optional progress information.
            result: Optional result information (for completed jobs).
            error: Optional error information (for failed jobs).
        """
        job = self.jobs.get(run_id)
        if not job:
            return

        job.status = status
        job.progress = progress

        now = datetime.now(timezone.utc)

        if status == JobStatus.PROCESSING and job.started_at is None:
            job.started_at = now
        elif status == JobStatus.COMPLETED:
            job.completed_at = now
            job.result = result
        elif status == JobStatus.FAILED:
            job.failed_at = now
            job.error = error

    async def start_queue_processor(self) -> None:
        """Start the background queue processor."""
        if self._processor_task is None or self._processor_task.done():
            self._processor_task = asyncio.create_task(self._process_queue())

    async def stop_queue_processor(self) -> None:
        """Stop the background queue processor."""
        if self._processor_task and not self._processor_task.done():
            self._processor_task.cancel()
            try:
                await self._processor_task
            except asyncio.CancelledError:
                pass

    async def _process_queue(self) -> None:
        """Background task to process jobs from the queue."""
        while True:
            try:
                async with self._lock:
                    if self.queue and self.active_count < self.max_concurrent:
                        run_id = self.queue.popleft()
                        self.active_count += 1
                        asyncio.create_task(self._process_single_job(run_id))

                await asyncio.sleep(0.5)

            except asyncio.CancelledError:
                break
            except Exception:
                # Log error but continue processing
                await asyncio.sleep(1)

    async def _process_single_job(self, run_id: str) -> None:
        """Process a single job.

        Args:
            run_id: The job identifier.
        """
        try:
            job = self.jobs.get(run_id)
            if not job:
                return

            await self.update_job_status(
                run_id,
                JobStatus.PROCESSING,
                progress=JobProgress(stage="starting", message="Starting PDF processing..."),
            )

            if self._process_job_callback:
                await self._process_job_callback(job)

        except Exception as e:
            await self.update_job_status(
                run_id,
                JobStatus.FAILED,
                error=JobError(
                    code="PROCESSING_ERROR",
                    message=str(e),
                ),
            )

        finally:
            async with self._lock:
                self.active_count -= 1

    @property
    def stats(self) -> Dict[str, int]:
        """Get queue statistics.

        Returns:
            Dictionary with active_jobs and queue_length.
        """
        return {
            "active_jobs": self.active_count,
            "queue_length": len(self.queue),
        }
