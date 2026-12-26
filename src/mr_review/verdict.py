"""Deterministic verdict and coverage report, computed in code (never by the model)."""

from __future__ import annotations

import re

from .models import ReviewStatus, Severity, Verdict
from .review_engine import ReviewRun

_MENTION = re.compile(r"@(?=[A-Za-z0-9_-])")
_VERDICT_LINE = re.compile(r"(?im)^.*\b(verdict|approve[sd]?|approval|lgtm)\b.*$\n?")


def compute_verdict(run: ReviewRun) -> Verdict:
    """Advisory verdict. A failed or incomplete review never gets a clean verdict."""
    if run.status == ReviewStatus.failed:
        return Verdict.review_failed
    if any(f.severity in (Severity.critical, Severity.warning) for f in run.all_findings):
        return Verdict.needs_work
    if run.status == ReviewStatus.incomplete:
        return Verdict.incomplete
    if run.all_findings:
        return Verdict.approve_with_comments
    return Verdict.approve


def neutralize_mentions(text: str) -> str:
    """Stop model-written text from @-mentioning (and notifying) people."""
    return _MENTION.sub("@\u200b", text or "")


def strip_verdict_lines(text: str) -> str:
    """Drop any verdict/approval line the model wrote; the verdict comes from code."""
    return neutralize_mentions(_VERDICT_LINE.sub("", text)).strip()


def _paths(paths: list[str], limit: int = 10) -> str:
    shown = ", ".join(f"`{p}`" for p in paths[:limit])
    return shown + (f" and {len(paths) - limit} more" if len(paths) > limit else "")


def coverage_markdown(run: ReviewRun) -> str:
    """What was and wasn't reviewed, so nobody mistakes partial coverage for a clean bill."""
    lines = [f"**Coverage: {run.status.value}** — {len(run.reviewed_files)} file(s) reviewed."]
    if run.failed_batches:
        lines.append(f"- Review failed for: {_paths(run.failed_files)}")
    if run.missing_patch_files:
        lines.append(f"- No diff available (too large?): {_paths(run.missing_patch_files)}")
    if run.oversized_files:
        lines.append(f"- Too large to send: {_paths(run.oversized_files)}")
    if run.skipped_files:
        lines.append(f"- Not reviewed (--max-files cap): {_paths(run.skipped_files)}")
    if run.excluded_files:
        by_reason: dict[str, list[str]] = {}
        for path, reason in run.excluded_files:
            by_reason.setdefault(reason, []).append(path)
        for reason, paths in sorted(by_reason.items()):
            lines.append(f"- Excluded ({reason}): {_paths(paths)}")
    if not run.reviewed_files and not run.failed_batches:
        lines.append("- No reviewable files in this change.")
    if run.unplaced:
        lines.append("- Findings that couldn't be placed on a diff line:")
        for f in run.unplaced:
            lines.append(
                f"  - `{f.path}` near line {f.line} — **[{f.severity.value}]** {neutralize_mentions(f.title)}"
            )
    if run.redactions:
        lines.append(f"- {run.redactions} likely secret(s) were masked before sending to the model.")
    return "\n".join(lines)
