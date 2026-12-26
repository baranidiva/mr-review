"""Hidden markers that identify mr-review's own comments, so re-runs don't duplicate.

Each posted comment carries an HTML comment (invisible when rendered):

    <!-- mr-review:v1 key=<review key> fp=<finding fingerprint or "summary"> -->

The review key binds a comment to one platform, host, project, PR/MR number and
head commit. The fingerprint is path + line only, because model wording can
change between runs of the same commit.
"""

from __future__ import annotations

import hashlib
import re

from .models import Finding

SUMMARY_FP = "summary"
MARKER_RE = re.compile(r"<!-- mr-review:v1 key=([0-9a-f]{16}) fp=([0-9a-f]{16}|summary) -->")


def _h(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def review_key(platform: str, host: str, project: str, number: int, head_sha: str) -> str:
    return _h(f"{platform}|{host.lower()}|{project}|{number}|{head_sha}")


def finding_fp(finding: Finding) -> str:
    return _h(f"{finding.path}|{finding.line}")


def marker(key: str, fp: str) -> str:
    return f"<!-- mr-review:v1 key={key} fp={fp} -->"


def parse_markers(text: str | None, key: str) -> set[str]:
    """Fingerprints in `text` that belong to review `key`."""
    if not text:
        return set()
    return {fp for k, fp in MARKER_RE.findall(text) if k == key}
