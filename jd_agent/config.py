"""Settings from environment variables or a .env file. All are optional."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="JD_AGENT_", extra="ignore")

    home: Path = Path("~/.jd-agent")  # jobs, resume and Google sign-in
    port: int = 8020
    model: str = "sonnet"  # any name that `claude --model` accepts
    timeout: float = 240  # seconds for one answer from Claude
    parallel: int = 3  # Claude calls at the same time
    google_client: Path | None = None  # OAuth client file, default <home>/google_client.json

    @field_validator("home", "google_client")
    @classmethod
    def expand(cls, value: Path | None) -> Path | None:
        return value.expanduser().absolute() if value else value

    def make_home(self) -> Path:
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.home, 0o700)
        return self.home

    @property
    def database(self) -> Path:
        return self.home / "jobs.db"

    @property
    def google_client_file(self) -> Path:
        return self.google_client or self.home / "google_client.json"

    @property
    def google_token_file(self) -> Path:
        return self.home / "google_token.json"
