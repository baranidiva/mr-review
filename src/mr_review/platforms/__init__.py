"""URL detection, host trust checks and the platform factory."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from ..config import Settings, normalize_host
from .base import GitPlatform

GITHUB_HOSTS = {"github.com", "www.github.com"}
GITHUB_PR_PATH = re.compile(r"^/(?P<owner>[^/]+)/(?P<repo>[^/]+)/pull/(?P<num>\d+)$")
# Modern GitLab uses /-/merge_requests/N; very old instances may omit the /-/.
GITLAB_MR_PATH = re.compile(r"^/(?P<project>[^?#]+?)(?:/-)?/merge_requests/(?P<iid>\d+)$")
HOST_RE = re.compile(r"^[a-z0-9.-]+(:\d+)?$")


class UrlDetectionError(Exception):
    pass


class UntrustedHostError(UrlDetectionError):
    """The URL points at a host we will not send credentials or requests to."""


@dataclass
class ParsedTarget:
    platform: str  # "github" | "gitlab"
    host: str
    project: str  # "owner/repo" (GitHub) or full namespace path (GitLab)
    number: int


EXPECTED = (
    "Expected one of:\n"
    "  https://github.com/<owner>/<repo>/pull/<number>\n"
    "  https://<gitlab-host>/<group>/<project>/-/merge_requests/<number>"
)


def parse_target(url: str) -> ParsedTarget:
    """Parse a PR/MR URL. Only https:// URLs with a plain host are accepted."""
    parts = urlsplit(url.strip())
    if parts.scheme != "https":
        raise UrlDetectionError(f"Only https:// URLs are supported:\n  {url}\n{EXPECTED}")
    if "@" in parts.netloc:
        raise UrlDetectionError(f"URLs with a user name or password are not supported:\n  {url}")
    host = normalize_host(parts.netloc)
    if not HOST_RE.match(host):
        raise UrlDetectionError(f"Could not read the host in this URL:\n  {url}")

    # Strip trailing sub-pages like /diffs or /files.
    path = re.sub(r"/(diffs|commits|pipelines|files|checks)/?$", "", parts.path).rstrip("/")

    if host in GITHUB_HOSTS:
        m = GITHUB_PR_PATH.match(path)
        if m:
            return ParsedTarget(
                platform="github",
                host="github.com",
                project=f"{m.group('owner')}/{m.group('repo')}",
                number=int(m.group("num")),
            )
    else:
        m = GITLAB_MR_PATH.match(path)
        if m:
            return ParsedTarget(
                platform="gitlab",
                host=host,
                project=m.group("project"),
                number=int(m.group("iid")),
            )
    raise UrlDetectionError(
        f"Could not recognize this URL as a GitHub PR or GitLab MR:\n  {url}\n{EXPECTED}"
    )


def check_trusted(target: ParsedTarget, settings: Settings) -> None:
    """Refuse hosts we have not been told to trust, before any connection is made."""
    if target.platform == "github":
        return  # PyGithub only ever talks to api.github.com
    trusted = settings.trusted_gitlab_hosts()
    if target.host not in trusted:
        raise UntrustedHostError(
            f"{target.host} is not a trusted GitLab host (trusted: {', '.join(sorted(trusted))}).\n"
            f"If you trust it, set GITLAB_URL=https://{target.host} in .env."
        )


def create_platform(url: str, settings: Settings) -> GitPlatform:
    target = parse_target(url)
    check_trusted(target, settings)
    if target.platform == "github":
        from .github_platform import GitHubPlatform

        return GitHubPlatform(target, settings)
    from .gitlab_platform import GitLabPlatform

    return GitLabPlatform(target, settings)
