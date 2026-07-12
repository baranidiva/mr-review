"""Platform abstraction: one interface, two implementations (GitLab, GitHub)."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import Finding, MRInfo, PostReport


class GitPlatform(ABC):
    """A connected MR/PR on one platform."""

    name: str = "git"

    @abstractmethod
    def fetch_mr(self) -> MRInfo: ...

    @abstractmethod
    def fetch_file_content(self, path: str, ref: str) -> str | None:
        """Full file content at ref, or None if binary/too large/missing."""

    @abstractmethod
    def post_inline_comments(
        self,
        mr_info: MRInfo,
        findings: list[Finding],
        summary_md: str,
        commentable_by_path: dict[str, dict[int, tuple[int | None, int]]],
    ) -> PostReport:
        """Post findings as inline diff comments plus the summary. Findings that
        fail to post inline must be folded into the summary, never dropped."""

    @abstractmethod
    def post_summary(self, body_md: str) -> None: ...


def render_finding_body(finding: Finding) -> str:
    """Markdown body for one inline comment."""
    icon = {
        "critical": "🔴",
        "warning": "🟠",
        "suggestion": "🔵",
        "nitpick": "⚪",
    }[finding.severity.value]
    parts = [f"{icon} **[{finding.severity.value}] {finding.title}**", "", finding.body]
    if finding.suggested_fix:
        parts += ["", "Suggested fix:", "```", finding.suggested_fix, "```"]
    parts += ["", "_— mr-review (AI)_"]
    return "\n".join(parts)


def fold_findings_into_summary(summary_md: str, leftovers: list[Finding]) -> str:
    if not leftovers:
        return summary_md
    lines = [summary_md, "", "---", "**Additional notes** (could not be placed inline):", ""]
    for f in leftovers:
        lines.append(f"- `{f.path}:{f.line}` — **[{f.severity.value}]** {f.title}: {f.body}")
    return "\n".join(lines)
