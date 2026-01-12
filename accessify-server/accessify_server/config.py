"""Configuration management for the accessify server."""

from pathlib import Path
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Server configuration settings."""

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    debug: bool = False

    # Jobs
    max_concurrent_jobs: int = 3
    job_timeout_seconds: int = 600  # 10 minutes

    # Agent
    agent_path: str = "../accessify-agent"

    # Convex (for job status updates)
    convex_url: str = ""  # e.g., "https://your-deployment.convex.cloud"
    convex_deploy_key: str = ""  # Admin deploy key for mutations

    # Vercel Blob (for output storage)
    blob_read_write_token: str = ""

    # Temp storage for processing
    temp_dir: str = "/tmp/accessify"
    max_upload_size_mb: int = 50

    model_config = {
        "env_prefix": "ACCESSIFY_",
        "env_file": ".env",
    }

    @property
    def temp_path(self) -> Path:
        """Get the temp directory as a Path object."""
        return Path(self.temp_dir)

    @property
    def agent_dir(self) -> Path:
        """Get the agent directory as a Path object."""
        return Path(self.agent_path)


# Global settings instance
settings = Settings()
