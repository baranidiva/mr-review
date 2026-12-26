"""Settings loaded from .env / environment, with actionable error messages.

Credentials are bound to hosts: GITHUB_TOKEN is only ever sent to GitHub's API,
and GITLAB_TOKEN only to the one GitLab host it belongs to (GITLAB_URL, or
gitlab.com when GITLAB_URL is unset). Any other GitLab host is rejected before
a connection is made.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

PUBLIC_GITLAB_HOST = "gitlab.com"


class ConfigError(Exception):
    """Raised when a required setting is missing; message tells the user how to fix it."""


def normalize_host(netloc: str) -> str:
    """Lower-case host, without the default HTTPS port."""
    host = netloc.strip().lower()
    if host.endswith(":443"):
        host = host[: -len(":443")]
    return host


@dataclass
class Settings:
    google_api_key: str = ""
    github_token: str = ""
    gitlab_token: str = ""
    gitlab_url: str = ""

    # ---------- GitLab host trust ----------

    def gitlab_token_host(self) -> str:
        """The only host GITLAB_TOKEN may be sent to."""
        if not self.gitlab_url:
            return PUBLIC_GITLAB_HOST
        parts = urlsplit(self.gitlab_url)
        if parts.scheme != "https" or not parts.netloc or "@" in parts.netloc:
            raise ConfigError(
                f"GITLAB_URL must be a plain https:// address, e.g. https://gitlab.mycompany.com "
                f"(got {self.gitlab_url!r})."
            )
        return normalize_host(parts.netloc)

    def trusted_gitlab_hosts(self) -> set[str]:
        return {PUBLIC_GITLAB_HOST, self.gitlab_token_host()}

    def gitlab_token_for(self, host: str) -> str | None:
        """GITLAB_TOKEN if it belongs to this host, otherwise None (anonymous access)."""
        if self.gitlab_token and normalize_host(host) == self.gitlab_token_host():
            return self.gitlab_token
        return None

    # ---------- required values ----------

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
        host = normalize_host(host)
        if not self.gitlab_token:
            raise ConfigError(
                f"GITLAB_TOKEN is not set. Create a personal access token at "
                f"https://{host}/-/user_settings/personal_access_tokens with the 'api' scope, "
                "then add it to .env."
            )
        token_host = self.gitlab_token_host()
        if host != token_host:
            raise ConfigError(
                f"GITLAB_TOKEN belongs to {token_host}, so it won't be sent to {host}. "
                f"Set GITLAB_URL=https://{host} (and that host's token) to post there."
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
