"""Platform abstraction: one interface, two implementations (GitLab, GitHub)."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..markers import SUMMARY_FP, finding_fp, marker, review_key
from ..models import SEVERITY_ORDER, Finding, MRInfo, PostReport
from ..verdict import neutralize_mentions


class StaleHeadError(Exception):
    """The PR/MR got new commits after it was reviewed."""


class GitPlatform(ABC):
    """A connected MR/PR on one platform."""

    name: str = "git"
    target = None  # ParsedTarget

    @abstractmethod
    def fetch_mr(self) -> MRInfo: ...

    @abstractmethod
    def fetch_file_content(self, path: str, ref: str) -> str | None:
        """Full file content at ref, or None if binary/too large/missing."""

    @abstractmethod
    def current_head_sha(self) -> str:
        """Head commit of the PR/MR right now (fresh from the API)."""

    @abstractmethod
    def existing_markers(self, key: str) -> set[str]:
        """Fingerprints already posted for review `key` by the account whose token we use."""

    @abstractmethod
    def post_inline_comments(
        self,
        mr_info: MRInfo,
        findings: list[Finding],
        summary_md: str,
        commentable_by_path: dict[str, dict[int, tuple[int | None, int]]],
        key: str,
    ) -> PostReport:
        """Post findings as inline diff comments plus the summary. Findings that
        fail to post inline must be folded into the summary, never dropped."""

    @abstractmethod
    def post_summary(self, body_md: str) -> None: ...

    def review_key(self, mr: MRInfo) -> str:
        t = self.target
        return review_key(self.name, t.host, t.project, t.number, mr.head_sha)

    def publish(
        self,
        mr: MRInfo,
        findings: list[Finding],
        summary_md: str,
        commentable_by_path: dict[str, dict[int, tuple[int | None, int]]],
    ) -> PostReport:
        """Post a review once per head commit; safe to re-run after a partial failure."""
        current = self.current_head_sha()
        if current != mr.head_sha:
            raise StaleHeadError(
                f"The {self.name} PR/MR has new commits since it was reviewed "
                f"({mr.head_sha[:8]} → {current[:8]}). Nothing was posted; run mr-review again."
            )
        key = self.review_key(mr)
        existing = self.existing_markers(key)
        if SUMMARY_FP in existing:
            return PostReport(already_reviewed=True)

        unique: dict[str, Finding] = {}
        for f in sorted(findings, key=lambda f: SEVERITY_ORDER[f.severity]):
            unique.setdefault(finding_fp(f), f)
        to_post = [f for fp, f in unique.items() if fp not in existing]
        report = self.post_inline_comments(mr, to_post, summary_md, commentable_by_path, key)
        report.skipped_existing = len(unique) - len(to_post)
        return report


def render_finding_body(finding: Finding, key: str) -> str:
    """Markdown body for one inline comment, with its hidden marker."""
    icon = {
        "critical": "🔴",
        "warning": "🟠",
        "suggestion": "🔵",
        "nitpick": "⚪",
    }[finding.severity.value]
    parts = [
        f"{icon} **[{finding.severity.value}] {neutralize_mentions(finding.title)}**",
        "",
        neutralize_mentions(finding.body),
    ]
    if finding.suggested_fix:
        fix = finding.suggested_fix.replace("```", "``\u200b`")
        parts += ["", "Suggested fix:", "```", fix, "```"]
    parts += ["", "_— mr-review (AI, advisory)_", marker(key, finding_fp(finding))]
    return "\n".join(parts)


def fold_findings_into_summary(summary_md: str, leftovers: list[Finding], key: str) -> str:
    """Summary body with any findings that couldn't go inline, plus hidden markers."""
    lines = [summary_md]
    if leftovers:
        lines += ["", "---", "**Additional notes** (could not be placed inline):", ""]
        for f in leftovers:
            lines.append(
                f"- `{f.path}:{f.line}` — **[{f.severity.value}]** {neutralize_mentions(f.title)}: "
                f"{neutralize_mentions(f.body)} {marker(key, finding_fp(f))}"
            )
    lines += ["", marker(key, SUMMARY_FP)]
    return "\n".join(lines)
