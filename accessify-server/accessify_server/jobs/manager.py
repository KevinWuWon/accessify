"""Job queue management for cloud-based processing."""

import asyncio
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Awaitable


@dataclass
class QueuedJob:
    """Represents a queued job for processing."""

    job_id: str
    input_path: str
    output_path: str
    original_filename: str


ProcessorCallback = Callable[[QueuedJob], Awaitable[None]]


class JobManager:
    """Manages job queue and concurrent processing.

    Job state is stored in Convex, not in-memory. This manager
    only handles the queue and concurrency control.
    """

    def __init__(self, max_concurrent: int = 3):
        """Initialize job manager.

        Args:
            max_concurrent: Maximum number of jobs to process concurrently.
        """
        self.queue: deque[QueuedJob] = deque()
        self.max_concurrent = max_concurrent
        self.active_count = 0
        self._lock = asyncio.Lock()
        self._processor_task: asyncio.Task | None = None
        self._process_job_callback: ProcessorCallback | None = None

    def set_processor(self, callback: ProcessorCallback) -> None:
        """Set the callback function for processing jobs.

        Args:
            callback: Async function that takes a QueuedJob and processes it.
        """
        self._process_job_callback = callback

    async def queue_job(
        self,
        job_id: str,
        input_path: str,
        output_path: str,
        original_filename: str,
    ) -> None:
        """Add a job to the processing queue.

        Args:
            job_id: Convex job ID.
            input_path: Path to the input PDF.
            output_path: Path where output should be saved.
            original_filename: Original filename of the uploaded PDF.
        """
        queued_job = QueuedJob(
            job_id=job_id,
            input_path=input_path,
            output_path=output_path,
            original_filename=original_filename,
        )

        async with self._lock:
            self.queue.append(queued_job)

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
                        queued_job = self.queue.popleft()
                        self.active_count += 1
                        asyncio.create_task(self._process_single_job(queued_job))

                await asyncio.sleep(0.5)

            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"Queue processor error: {e}")
                await asyncio.sleep(1)

    async def _process_single_job(self, queued_job: QueuedJob) -> None:
        """Process a single job.

        Args:
            queued_job: The job to process.
        """
        try:
            if self._process_job_callback:
                await self._process_job_callback(queued_job)
        except Exception as e:
            print(f"Job {queued_job.job_id} processing error: {e}")
        finally:
            async with self._lock:
                self.active_count -= 1

    @property
    def stats(self) -> dict[str, int]:
        """Get queue statistics.

        Returns:
            Dictionary with active_jobs and queue_length.
        """
        return {
            "active_jobs": self.active_count,
            "queue_length": len(self.queue),
        }
