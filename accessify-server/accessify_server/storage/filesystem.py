"""File storage abstraction for uploaded and processed PDFs."""

import shutil
from pathlib import Path
from typing import Optional


class FileStorage:
    """Manages file storage for uploaded PDFs and processed outputs."""

    def __init__(self, base_path: Path):
        """Initialize storage with base path.

        Args:
            base_path: Base directory for all storage operations.
        """
        self.base = base_path
        self.uploads = base_path / "uploads"
        self.outputs = base_path / "outputs"

        # Create directories
        self.uploads.mkdir(parents=True, exist_ok=True)
        self.outputs.mkdir(parents=True, exist_ok=True)

    def save_upload(self, run_id: str, content: bytes, filename: str) -> Path:
        """Save an uploaded PDF.

        Args:
            run_id: Unique identifier for this job.
            content: PDF file content as bytes.
            filename: Original filename (used for reference).

        Returns:
            Path to the saved file.
        """
        job_dir = self.uploads / run_id
        job_dir.mkdir(parents=True, exist_ok=True)

        # Always save as input.pdf for consistency
        file_path = job_dir / "input.pdf"
        file_path.write_bytes(content)

        # Also save original filename for reference
        (job_dir / "original_filename.txt").write_text(filename)

        return file_path

    def get_input_path(self, run_id: str) -> Path:
        """Get the path to the input PDF for a job.

        Args:
            run_id: Job identifier.

        Returns:
            Path to the input PDF.
        """
        return self.uploads / run_id / "input.pdf"

    def get_output_dir(self, run_id: str) -> Path:
        """Get the output directory for a job.

        Args:
            run_id: Job identifier.

        Returns:
            Path to the output directory.
        """
        output_dir = self.outputs / run_id
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir

    def get_output_path(self, run_id: str) -> Path:
        """Get the path where the output PDF should be saved.

        Args:
            run_id: Job identifier.

        Returns:
            Path for the output PDF.
        """
        return self.get_output_dir(run_id) / "output.pdf"

    def get_original_filename(self, run_id: str) -> Optional[str]:
        """Get the original filename for a job.

        Args:
            run_id: Job identifier.

        Returns:
            Original filename or None if not found.
        """
        filename_path = self.uploads / run_id / "original_filename.txt"
        if filename_path.exists():
            return filename_path.read_text().strip()
        return None

    def output_exists(self, run_id: str) -> bool:
        """Check if the output PDF exists for a job.

        Args:
            run_id: Job identifier.

        Returns:
            True if output exists.
        """
        return self.get_output_path(run_id).exists()

    def cleanup_job(self, run_id: str) -> None:
        """Remove all files associated with a job.

        Args:
            run_id: Job identifier.
        """
        shutil.rmtree(self.uploads / run_id, ignore_errors=True)
        shutil.rmtree(self.outputs / run_id, ignore_errors=True)
