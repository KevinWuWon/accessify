"""Job processor that invokes the accessify-agent."""

import asyncio
import json
from pathlib import Path
from typing import Optional

from accessify_core import verify_accessibility

from .manager import Job, JobManager, JobStatus, JobProgress, JobResult, JobError


async def process_job(
    job: Job,
    job_manager: JobManager,
    agent_path: Path,
    timeout_seconds: int = 600,
) -> None:
    """Process a PDF accessibility job by invoking the agent.

    Args:
        job: The job to process.
        job_manager: Job manager for status updates.
        agent_path: Path to the accessify-agent directory.
        timeout_seconds: Maximum time to wait for the agent.
    """
    try:
        # Update progress
        await job_manager.update_job_status(
            job.run_id,
            JobStatus.PROCESSING,
            progress=JobProgress(
                stage="agent",
                message="Running accessibility agent...",
            ),
        )

        # Run the agent as a subprocess
        proc = await asyncio.create_subprocess_exec(
            "uv",
            "run",
            "python",
            "main.py",
            job.input_path,
            job.output_path,
            cwd=str(agent_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(),
                timeout=timeout_seconds,
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise TimeoutError(f"Agent timed out after {timeout_seconds} seconds")

        if proc.returncode != 0:
            error_msg = stderr.decode() if stderr else "Unknown error"
            raise RuntimeError(f"Agent failed with exit code {proc.returncode}: {error_msg}")

        # Parse agent output for results
        agent_output = stdout.decode() if stdout else ""
        result = parse_agent_output(agent_output)

        # Verify the output
        if job.output_path and Path(job.output_path).exists():
            verification = verify_accessibility(job.output_path)
            result.verification = {
                "marked": verification["marked"],
                "struct_tree": verification["struct_tree"],
                "has_mcids": verification["has_mcids"],
                "has_nested_lists": verification["has_nested_lists"],
                "has_table_structure": verification["has_table_structure"],
                "has_alt_text": verification["has_alt_text"],
                "has_tagged_links": verification["has_tagged_links"],
                "outlines": verification["outlines"],
                "lang": verification["lang"],
                "title": verification["title"],
            }

        # Mark as completed
        await job_manager.update_job_status(
            job.run_id,
            JobStatus.COMPLETED,
            result=result,
        )

    except Exception as e:
        await job_manager.update_job_status(
            job.run_id,
            JobStatus.FAILED,
            error=JobError(
                code="AGENT_ERROR",
                message=str(e),
            ),
        )


def parse_agent_output(output: str) -> JobResult:
    """Parse the agent's stdout output to extract results.

    Args:
        output: Agent stdout as a string.

    Returns:
        JobResult with parsed information.
    """
    result = JobResult()

    # Try to find JSON output
    lines = output.strip().split("\n")
    for line in lines:
        line = line.strip()

        # Look for JSON result block
        if line.startswith("{") and line.endswith("}"):
            try:
                data = json.loads(line)
                if "title" in data:
                    result.title = data.get("title")
                if "elements_processed" in data:
                    result.elements_processed = data.get("elements_processed", 0)
                if "mcids_created" in data:
                    result.mcids_created = data.get("mcids_created", 0)
                if "links_created" in data:
                    result.links_created = data.get("links_created", 0)
                if "bookmarks_added" in data:
                    result.bookmarks_added = data.get("bookmarks_added", 0)
                continue
            except json.JSONDecodeError:
                pass

        # Parse key-value lines
        if ":" in line:
            key, _, value = line.partition(":")
            key = key.strip().lower()
            value = value.strip()

            if "title" in key:
                result.title = value
            elif "elements" in key and "processed" in key:
                try:
                    result.elements_processed = int(value)
                except ValueError:
                    pass
            elif "mcid" in key:
                try:
                    result.mcids_created = int(value)
                except ValueError:
                    pass

    return result


def create_processor(job_manager: JobManager, agent_path: Path, timeout_seconds: int = 600):
    """Create a processor callback for the job manager.

    Args:
        job_manager: The job manager instance.
        agent_path: Path to the accessify-agent directory.
        timeout_seconds: Maximum time to wait for the agent.

    Returns:
        Async callback function for processing jobs.
    """
    async def processor(job: Job) -> None:
        await process_job(job, job_manager, agent_path, timeout_seconds)

    return processor
