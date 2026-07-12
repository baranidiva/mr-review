"""Settings loaded from .env / environment, with actionable error messages."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


class ConfigError(Exception):
    """Raised when a required setting is missing; message tells the user how to fix it."""


@dataclass
class Settings:
    google_api_key: str = ""
    github_token: str = ""
    gitlab_token: str = ""
    gitlab_url: str = ""

    def require_google_api_key(self) -> str:
        if not self.google_api_key:
            raise ConfigError(
                "GOOGLE_API_KEY is not set. Get a free key at https://aistudio.google.com/apikey "
                "and add it to the .env file next to where you run mr-review."
            )
        return self.google_api_key

    def require_github_token(self) -> str:
        if not self.github_token:
            raise ConfigError(
                "GITHUB_TOKEN is not set. Create a fine-grained personal access token at "
                "https://github.com/settings/personal-access-tokens with 'Pull requests: Read and write' "
                "and 'Contents: Read-only' permissions, then add it to .env."
            )
        return self.github_token

    def require_gitlab_token(self, host: str) -> str:
        if not self.gitlab_token:
            raise ConfigError(
                f"GITLAB_TOKEN is not set. Create a personal access token at "
                f"https://{host}/-/user_settings/personal_access_tokens with the 'api' scope, "
                "then add it to .env."
            )
        return self.gitlab_token


def load_settings() -> Settings:
    # Search for .env in the current directory first, then walk up.
    env_path = _find_dotenv()
    if env_path:
        load_dotenv(env_path)
    return Settings(
        google_api_key=os.getenv("GOOGLE_API_KEY", "").strip(),
        github_token=os.getenv("GITHUB_TOKEN", "").strip(),
        gitlab_token=os.getenv("GITLAB_TOKEN", "").strip(),
        gitlab_url=os.getenv("GITLAB_URL", "").strip().rstrip("/"),
    )


def _find_dotenv() -> Path | None:
    cur = Path.cwd()
    for candidate in [cur, *cur.parents]:
        p = candidate / ".env"
        if p.is_file():
            return p
    # Fall back to a .env next to the installed package (repo checkout usage).
    pkg_root = Path(__file__).resolve().parents[2] / ".env"
    return pkg_root if pkg_root.is_file() else None
