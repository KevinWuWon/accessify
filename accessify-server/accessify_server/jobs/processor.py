"""Job processor that handles PDF processing with Convex and Blob integration."""

import asyncio
import json
import shutil
from pathlib import Path
from typing import Any

from accessify_core import verify_accessibility

from .manager import QueuedJob, JobManager
from ..convex_client import ConvexClient
from ..blob_storage import BlobStorage


async def process_job(
    queued_job: QueuedJob,
    convex: ConvexClient,
    blob_storage: BlobStorage,
    agent_path: Path,
    timeout_seconds: int = 600,
) -> None:
    """Process a PDF accessibility job.

    This function:
    1. Updates Convex status to "processing"
    2. Runs the accessify-agent subprocess
    3. Uploads the output PDF to Vercel Blob
    4. Updates Convex with completion status and results

    Args:
        queued_job: Job info from the queue.
        convex: Convex client for status updates.
        blob_storage: Blob storage client for output upload.
        agent_path: Path to the accessify-agent directory.
        timeout_seconds: Maximum processing time.
    """
    job_id = queued_job.job_id

    try:
        # Update status to processing
        await convex.mutation("jobs:startProcessing", {"jobId": job_id})

        # Update progress: running agent
        await convex.mutation("jobs:updateProgress", {
            "jobId": job_id,
            "stage": "agent",
            "message": "Running accessibility agent...",
        })

        # Run the agent as a subprocess
        proc = await asyncio.create_subprocess_exec(
            "uv",
            "run",
            "python",
            "main.py",
            queued_job.input_path,
            queued_job.output_path,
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

        # Verify output exists
        output_path = Path(queued_job.output_path)
        if not output_path.exists():
            raise RuntimeError("Agent did not produce output file")

        # Update progress: uploading
        await convex.mutation("jobs:updateProgress", {
            "jobId": job_id,
            "stage": "upload",
            "message": "Uploading accessible PDF...",
        })

        # Upload output to Vercel Blob
        blob_name = f"outputs/{job_id}/accessible.pdf"
        output_url = await blob_storage.upload(output_path, blob_name)

        # Parse agent output for results
        agent_output = stdout.decode() if stdout else ""
        result = parse_agent_output(agent_output)

        # Verify accessibility of the output
        verification = verify_accessibility(queued_job.output_path)
        result["verification"] = {
            "marked": verification["marked"],
            "structTree": verification["struct_tree"],
            "hasMcids": verification["has_mcids"],
            "hasNestedLists": verification["has_nested_lists"],
            "hasTableStructure": verification["has_table_structure"],
            "hasAltText": verification["has_alt_text"],
            "hasTaggedLinks": verification["has_tagged_links"],
            "outlines": verification["outlines"],
            "lang": verification.get("lang"),
            "title": verification.get("title"),
        }

        # Mark as completed in Convex
        await convex.mutation("jobs:complete", {
            "jobId": job_id,
            "outputUrl": output_url,
            "result": result,
        })

    except Exception as e:
        # Mark as failed in Convex
        await convex.mutation("jobs:fail", {
            "jobId": job_id,
            "code": type(e).__name__,
            "message": str(e),
        })

    finally:
        # Cleanup temp files
        cleanup_job_files(queued_job)


def parse_agent_output(output: str) -> dict[str, Any]:
    """Parse the agent's stdout output to extract results.

    Args:
        output: Agent stdout as a string.

    Returns:
        Dictionary with parsed result information.
    """
    result: dict[str, Any] = {
        "title": None,
        "elementsProcessed": 0,
        "mcidsCreated": 0,
        "linksCreated": 0,
        "bookmarksAdded": 0,
    }

    # Try to find JSON output
    lines = output.strip().split("\n")
    for line in lines:
        line = line.strip()

        # Look for JSON result block
        if line.startswith("{") and line.endswith("}"):
            try:
                data = json.loads(line)
                if "title" in data:
                    result["title"] = data.get("title")
                if "elements_processed" in data:
                    result["elementsProcessed"] = data.get("elements_processed", 0)
                if "mcids_created" in data:
                    result["mcidsCreated"] = data.get("mcids_created", 0)
                if "links_created" in data:
                    result["linksCreated"] = data.get("links_created", 0)
                if "bookmarks_added" in data:
                    result["bookmarksAdded"] = data.get("bookmarks_added", 0)
                continue
            except json.JSONDecodeError:
                pass

        # Parse key-value lines
        if ":" in line:
            key, _, value = line.partition(":")
            key = key.strip().lower()
            value = value.strip()

            if "title" in key:
                result["title"] = value
            elif "elements" in key and "processed" in key:
                try:
                    result["elementsProcessed"] = int(value)
                except ValueError:
                    pass
            elif "mcid" in key:
                try:
                    result["mcidsCreated"] = int(value)
                except ValueError:
                    pass

    return result


def cleanup_job_files(queued_job: QueuedJob) -> None:
    """Clean up temporary files for a job.

    Args:
        queued_job: The job whose files should be cleaned up.
    """
    try:
        input_path = Path(queued_job.input_path)
        if input_path.exists():
            # Remove the job's input directory
            job_dir = input_path.parent
            shutil.rmtree(job_dir, ignore_errors=True)

        output_path = Path(queued_job.output_path)
        if output_path.exists():
            # Remove the job's output directory
            job_dir = output_path.parent
            shutil.rmtree(job_dir, ignore_errors=True)
    except Exception:
        pass  # Ignore cleanup errors


def create_processor(
    convex: ConvexClient,
    blob_storage: BlobStorage,
    agent_path: Path,
    timeout_seconds: int = 600,
):
    """Create a processor callback for the job manager.

    Args:
        convex: Convex client for status updates.
        blob_storage: Blob storage client for output upload.
        agent_path: Path to the accessify-agent directory.
        timeout_seconds: Maximum time to wait for the agent.

    Returns:
        Async callback function for processing jobs.
    """
    async def processor(queued_job: QueuedJob) -> None:
        await process_job(
            queued_job,
            convex,
            blob_storage,
            agent_path,
            timeout_seconds,
        )

    return processor
