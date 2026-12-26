"""Core data models shared across the tool."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, field_validator


class Severity(str, Enum):
    critical = "critical"
    warning = "warning"
    suggestion = "suggestion"
    nitpick = "nitpick"


SEVERITY_ORDER = {
    Severity.critical: 0,
    Severity.warning: 1,
    Severity.suggestion: 2,
    Severity.nitpick: 3,
}

CATEGORIES = {"bug", "security", "performance", "error-handling", "maintainability", "other"}

# Hard caps on model-written text, so a misbehaving model can't flood a PR.
MAX_TITLE_CHARS = 200
MAX_BODY_CHARS = 3000
MAX_FIX_CHARS = 3000


def _cap(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class Finding(BaseModel):
    path: str = Field(description="Repository-relative path of the file the finding is in")
    line: int = Field(description="New-file line number the finding refers to (from the annotated diff)")
    severity: Severity
    category: str = Field(description="One of: bug, security, performance, error-handling, maintainability, other")
    title: str = Field(description="One-line summary of the issue")
    body: str = Field(description="Explanation of the issue and why it matters")
    suggested_fix: str | None = Field(default=None, description="Concrete replacement code snippet, if applicable")

    @field_validator("path")
    @classmethod
    def _clean_path(cls, v: str) -> str:
        v = v.strip()
        while v.startswith("./"):
            v = v[2:]
        return v.lstrip("/")

    @field_validator("category")
    @classmethod
    def _known_category(cls, v: str) -> str:
        v = v.strip().lower()
        return v if v in CATEGORIES else "other"

    @field_validator("title")
    @classmethod
    def _cap_title(cls, v: str) -> str:
        return _cap(" ".join(v.split()), MAX_TITLE_CHARS)

    @field_validator("body")
    @classmethod
    def _cap_body(cls, v: str) -> str:
        return _cap(v, MAX_BODY_CHARS)

    @field_validator("suggested_fix")
    @classmethod
    def _cap_fix(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        return _cap(v, MAX_FIX_CHARS)


class ReviewResult(BaseModel):
    """Exact schema Gemini is asked to return (response_schema)."""

    findings: list[Finding]
    file_summary: str = Field(description="One-line overall assessment of the reviewed file(s)")


class FileDiff(BaseModel):
    new_path: str
    old_path: str
    patch: str  # raw unified diff hunk text ("" for binary files)
    is_new: bool = False
    is_deleted: bool = False
    is_renamed: bool = False
    is_binary: bool = False
    patch_missing: bool = False  # text file whose diff the platform didn't return (too large)


class MRInfo(BaseModel):
    title: str
    description: str
    source_branch: str
    target_branch: str
    head_sha: str
    base_sha: str
    start_sha: str  # GitLab-only concept; equals base_sha on GitHub
    files: list[FileDiff]
    is_private: bool | None = None  # None = unknown, treated as private


class ReviewStatus(str, Enum):
    complete = "complete"
    incomplete = "incomplete"
    failed = "failed"


class Verdict(str, Enum):
    """Advisory only: mr-review never submits a formal approval or merges."""

    approve = "APPROVE"
    approve_with_comments = "APPROVE WITH COMMENTS"
    needs_work = "NEEDS WORK"
    incomplete = "INCOMPLETE"
    review_failed = "REVIEW FAILED"


class PostOutcome(BaseModel):
    finding: Finding
    posted_inline: bool
    error: str | None = None


class PostReport(BaseModel):
    outcomes: list[PostOutcome] = []
    summary_posted: bool = False
    skipped_existing: int = 0  # findings already posted for this commit by an earlier run
    already_reviewed: bool = False  # a summary for this commit already exists; nothing posted

    @property
    def inline_count(self) -> int:
        return sum(1 for o in self.outcomes if o.posted_inline)

    @property
    def fallback_count(self) -> int:
        return sum(1 for o in self.outcomes if not o.posted_inline)
