"""Core data models shared across the tool."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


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


class Finding(BaseModel):
    path: str = Field(description="Repository-relative path of the file the finding is in")
    line: int = Field(description="New-file line number the finding refers to (from the annotated diff)")
    severity: Severity
    category: str = Field(description="One of: bug, security, performance, error-handling, maintainability, other")
    title: str = Field(description="One-line summary of the issue")
    body: str = Field(description="Explanation of the issue and why it matters")
    suggested_fix: str | None = Field(default=None, description="Concrete replacement code snippet, if applicable")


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


class MRInfo(BaseModel):
    title: str
    description: str
    source_branch: str
    target_branch: str
    head_sha: str
    base_sha: str
    start_sha: str  # GitLab-only concept; equals base_sha on GitHub
    files: list[FileDiff]


class PostOutcome(BaseModel):
    finding: Finding
    posted_inline: bool
    error: str | None = None


class PostReport(BaseModel):
    outcomes: list[PostOutcome] = []
    summary_posted: bool = False

    @property
    def inline_count(self) -> int:
        return sum(1 for o in self.outcomes if o.posted_inline)

    @property
    def fallback_count(self) -> int:
        return sum(1 for o in self.outcomes if not o.posted_inline)
