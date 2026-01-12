"""Convex client for updating job status."""

import httpx
from typing import Any


class ConvexClient:
    """HTTP client for Convex mutations."""

    def __init__(self, url: str, deploy_key: str):
        """Initialize Convex client.

        Args:
            url: Convex deployment URL.
            deploy_key: Admin deploy key for authentication.
        """
        self.url = url.rstrip("/")
        self.deploy_key = deploy_key
        self._client = httpx.AsyncClient(timeout=30.0)

    async def mutation(self, path: str, args: dict[str, Any]) -> Any:
        """Execute a Convex mutation.

        Args:
            path: Function path (e.g., "jobs:create").
            args: Arguments to pass to the function.

        Returns:
            The mutation result.

        Raises:
            Exception: If the mutation fails.
        """
        response = await self._client.post(
            f"{self.url}/api/mutation",
            headers={
                "Authorization": f"Convex {self.deploy_key}",
                "Content-Type": "application/json",
            },
            json={
                "path": path,
                "args": args,
                "format": "json",
            },
        )
        response.raise_for_status()
        result = response.json()

        if result.get("status") == "error":
            raise Exception(result.get("errorMessage", "Unknown Convex error"))

        return result.get("value")

    async def close(self):
        """Close the HTTP client."""
        await self._client.aclose()
