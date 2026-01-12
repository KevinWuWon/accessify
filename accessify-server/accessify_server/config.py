"""Configuration management for the accessify server."""

from pathlib import Path
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Server configuration settings."""

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    debug: bool = False

    # Storage
    storage_path: str = "./storage"
    max_upload_size_mb: int = 50

    # Jobs
    max_concurrent_jobs: int = 3
    job_timeout_seconds: int = 600  # 10 minutes

    # Agent
    agent_path: str = "../accessify-agent"

    model_config = {
        "env_prefix": "ACCESSIFY_",
        "env_file": ".env",
    }

    @property
    def storage_dir(self) -> Path:
        """Get the storage directory as a Path object."""
        return Path(self.storage_path)

    @property
    def uploads_dir(self) -> Path:
        """Get the uploads directory."""
        return self.storage_dir / "uploads"

    @property
    def outputs_dir(self) -> Path:
        """Get the outputs directory."""
        return self.storage_dir / "outputs"

    @property
    def agent_dir(self) -> Path:
        """Get the agent directory as a Path object."""
        return Path(self.agent_path)


# Global settings instance
settings = Settings()
