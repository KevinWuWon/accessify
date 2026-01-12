"""Temporary file storage for processing PDFs."""

from pathlib import Path


class TempStorage:
    """Manages temporary file storage during job processing.

    Files are stored temporarily and cleaned up after processing
    (either on success or failure).
    """

    def __init__(self, base_path: Path):
        """Initialize storage with base path.

        Args:
            base_path: Base directory for temporary storage.
        """
        self.base = base_path
        self.uploads = base_path / "uploads"
        self.outputs = base_path / "outputs"

        # Create directories
        self.uploads.mkdir(parents=True, exist_ok=True)
        self.outputs.mkdir(parents=True, exist_ok=True)

    def save_upload(self, job_id: str, content: bytes, filename: str) -> Path:
        """Save an uploaded PDF temporarily.

        Args:
            job_id: Unique identifier for this job.
            content: PDF file content as bytes.
            filename: Original filename (saved for reference).

        Returns:
            Path to the saved file.
        """
        job_dir = self.uploads / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        # Save as input.pdf for consistency
        file_path = job_dir / "input.pdf"
        file_path.write_bytes(content)

        # Save original filename for reference
        (job_dir / "original_filename.txt").write_text(filename)

        return file_path

    def get_output_path(self, job_id: str) -> Path:
        """Get the path where the output PDF should be saved.

        Args:
            job_id: Job identifier.

        Returns:
            Path for the output PDF.
        """
        output_dir = self.outputs / job_id
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir / "output.pdf"
