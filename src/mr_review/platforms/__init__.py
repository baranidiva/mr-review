"""URL detection and platform factory."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from ..config import Settings
from .base import GitPlatform

GITHUB_PR = re.compile(
    r"^https?://(?:www\.)?github\.com/(?P<owner>[^/]+)/(?P<repo>[^/]+)/pull/(?P<num>\d+)"
)
# Modern GitLab uses /-/merge_requests/N; very old instances may omit the /-/.
GITLAB_MR = re.compile(
    r"^https?://(?P<host>[^/]+)/(?P<project>.+?)(?:/-)?/merge_requests/(?P<iid>\d+)"
)


class UrlDetectionError(Exception):
    pass


@dataclass
class ParsedTarget:
    platform: str  # "github" | "gitlab"
    host: str
    project: str  # "owner/repo" (GitHub) or full namespace path (GitLab)
    number: int


def _clean_url(url: str) -> str:
    """Strip query/fragment and trailing sub-pages like /diffs or /commits."""
    parts = urlsplit(url.strip())
    path = parts.path
    path = re.sub(r"/(diffs|commits|pipelines|files)/?$", "", path)
    return f"{parts.scheme or 'https'}://{parts.netloc}{path}".rstrip("/")


def parse_target(url: str) -> ParsedTarget:
    cleaned = _clean_url(url)
    m = GITHUB_PR.match(cleaned)
    if m:
        return ParsedTarget(
            platform="github",
            host="github.com",
            project=f"{m.group('owner')}/{m.group('repo')}",
            number=int(m.group("num")),
        )
    m = GITLAB_MR.match(cleaned)
    if m:
        return ParsedTarget(
            platform="gitlab",
            host=m.group("host"),
            project=m.group("project"),
            number=int(m.group("iid")),
        )
    raise UrlDetectionError(
        f"Could not recognize this URL as a GitHub PR or GitLab MR:\n  {url}\n"
        "Expected one of:\n"
        "  https://github.com/<owner>/<repo>/pull/<number>\n"
        "  https://<gitlab-host>/<group>/<project>/-/merge_requests/<number>"
    )


def create_platform(url: str, settings: Settings) -> GitPlatform:
    target = parse_target(url)
    if target.platform == "github":
        from .github_platform import GitHubPlatform

        return GitHubPlatform(target, settings)
    from .gitlab_platform import GitLabPlatform

    return GitLabPlatform(target, settings)
