"""Vercel Blob storage client for uploading output PDFs."""

import httpx
from pathlib import Path


class BlobStorage:
    """Client for Vercel Blob upload operations."""

    def __init__(self, token: str):
        """Initialize blob storage client.

        Args:
            token: Vercel Blob read/write token.
        """
        self.token = token
        self._client = httpx.AsyncClient(timeout=120.0)

    async def upload(
        self,
        file_path: Path,
        blob_name: str,
        content_type: str = "application/pdf",
    ) -> str:
        """Upload a file to Vercel Blob.

        Args:
            file_path: Local file path to upload.
            blob_name: Name for the blob (e.g., "outputs/job_123/accessible.pdf").
            content_type: MIME type of the file.

        Returns:
            The public URL of the uploaded blob.

        Raises:
            httpx.HTTPError: If the upload fails.
        """
        with open(file_path, "rb") as f:
            content = f.read()

        response = await self._client.put(
            f"https://blob.vercel-storage.com/{blob_name}",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": content_type,
                "x-api-version": "7",
            },
            content=content,
        )
        response.raise_for_status()
        result = response.json()
        return result["url"]

    async def close(self):
        """Close the HTTP client."""
        await self._client.aclose()
