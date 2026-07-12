"""Gemini-powered review engine: batching, free-tier throttling, validation."""

from __future__ import annotations

import fnmatch
import json
import random
import time
from dataclasses import dataclass, field
from typing import Callable

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types

from . import diff_utils, prompts
from .config import Settings
from .models import FileDiff, Finding, MRInfo, ReviewResult

DEFAULT_MODEL = "gemini-flash-latest"  # alias: always the latest stable Flash model

# Requests-per-minute limits on the free tier (approximate; used for proactive throttling).
FREE_TIER_RPM = {
    "gemini-flash-latest": 10,
    "gemini-flash-lite-latest": 15,
    "gemini-3.5-flash": 10,
    "gemini-2.5-flash": 10,
    "gemini-2.5-flash-lite": 15,
    "gemini-pro-latest": 5,
    "gemini-2.5-pro": 5,
}

SKIP_GLOBS = [
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock",
    "Cargo.lock", "composer.lock", "Gemfile.lock", "go.sum",
    "*.min.js", "*.min.css", "*.map", "*.svg", "*.lock",
]

MAX_BATCH_CHARS = 60_000       # ~15k tokens per request
MAX_FULL_CONTENT_LINES = 400   # fetch full file as context only below this
MAX_ATTEMPTS = 5


def is_reviewable(f: FileDiff) -> bool:
    if f.is_binary or f.is_deleted or not f.patch:
        return False
    name = f.new_path.rsplit("/", 1)[-1]
    return not any(
        fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(f.new_path, pat) for pat in SKIP_GLOBS
    )


@dataclass
class ReviewRun:
    findings: list[Finding] = field(default_factory=list)
    dropped: list[Finding] = field(default_factory=list)   # invalid line, no nearby remap
    file_summaries: list[str] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)
    requests_made: int = 0


class ReviewEngine:
    def __init__(
        self,
        settings: Settings,
        model: str = DEFAULT_MODEL,
        status: Callable[[str], None] = lambda msg: None,
    ):
        self._client = genai.Client(api_key=settings.require_google_api_key())
        self.model = model
        self._status = status
        rpm = FREE_TIER_RPM.get(model, 10)
        self._min_interval = 60.0 / rpm * 1.05  # small safety margin
        self._last_request_at = 0.0

    # ---------- public API ----------

    def review(self, mr: MRInfo, fetch_file: Callable[[str, str], str | None], max_files: int) -> ReviewRun:
        run = ReviewRun()
        files = [f for f in mr.files if is_reviewable(f)]
        if len(files) > max_files:
            # review the largest changes first; report the rest
            files.sort(key=lambda f: len(f.patch), reverse=True)
            run.skipped_files = [f.new_path for f in files[max_files:]]
            files = files[:max_files]

        commentable = {f.new_path: diff_utils.commentable_lines(f.patch) for f in files}
        sections = [self._file_section(f, mr, fetch_file) for f in files]
        batches = self._pack_batches(sections)

        for i, batch in enumerate(batches, 1):
            self._status(f"Reviewing batch {i}/{len(batches)} ({len(batch)} file(s))...")
            result = self._call_review(mr, [text for _, text in batch])
            run.requests_made += 1
            if result is None:
                run.file_summaries.append(f"(review failed for: {', '.join(p for p, _ in batch)})")
                continue
            run.file_summaries.append(result.file_summary)
            batch_paths = {p for p, _ in batch}
            for finding in result.findings:
                if finding.path not in batch_paths:
                    # hallucinated path — try to salvage if it matches a reviewed file's suffix
                    match = next((p for p in batch_paths if p.endswith(finding.path)), None)
                    if match is None:
                        run.dropped.append(finding)
                        continue
                    finding = finding.model_copy(update={"path": match})
                validated = diff_utils.validate_finding(finding, commentable.get(finding.path, {}))
                if validated is None:
                    run.dropped.append(finding)
                else:
                    run.findings.append(validated)
        return run

    def summarize(self, mr: MRInfo, run: ReviewRun) -> str:
        """LLM summary with verdict; degrades to a locally-composed summary if quota is gone."""
        findings_json = json.dumps(
            [f.model_dump(mode="json") for f in run.findings], indent=1
        )
        prompt = prompts.SUMMARY_PROMPT_TEMPLATE.format(
            title=mr.title,
            findings_json=findings_json,
            file_summaries="\n".join(f"- {s}" for s in run.file_summaries),
        )
        try:
            resp = self._generate(prompt, schema=None)
            run.requests_made += 1
            text = (resp.text or "").strip()
            if text:
                return self._append_footer(text, run)
        except genai_errors.APIError:
            pass
        return self._append_footer(self._local_summary(run), run)

    # ---------- internals ----------

    def _file_section(self, f: FileDiff, mr: MRInfo, fetch_file) -> tuple[str, str]:
        annotated = diff_utils.annotate_patch(f.patch)
        full_section = ""
        if not f.is_new:  # new files: the diff already IS the full content
            content = fetch_file(f.new_path, mr.head_sha)
            if content and content.count("\n") <= MAX_FULL_CONTENT_LINES:
                full_section = prompts.FULL_CONTENT_TEMPLATE.format(content=content)
        text = prompts.FILE_SECTION_TEMPLATE.format(
            path=f.new_path, annotated_diff=annotated, full_content_section=full_section
        )
        return f.new_path, text

    def _pack_batches(self, sections: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
        batches: list[list[tuple[str, str]]] = []
        current: list[tuple[str, str]] = []
        size = 0
        for path, text in sections:
            if current and size + len(text) > MAX_BATCH_CHARS:
                batches.append(current)
                current, size = [], 0
            current.append((path, text))
            size += len(text)
        if current:
            batches.append(current)
        return batches

    def _call_review(self, mr: MRInfo, file_sections: list[str]) -> ReviewResult | None:
        prompt = prompts.USER_PROMPT_TEMPLATE.format(
            title=mr.title,
            description=(mr.description or "(no description)")[:4000],
            file_sections="\n\n".join(file_sections),
        )
        resp = self._generate(prompt, schema=ReviewResult)
        parsed = getattr(resp, "parsed", None)
        if parsed is None:
            resp = self._generate(prompt + "\n\nReturn ONLY valid JSON matching the schema.", schema=ReviewResult)
            parsed = getattr(resp, "parsed", None)
        return parsed

    def _generate(self, prompt: str, schema):
        config = genai_types.GenerateContentConfig(
            system_instruction=prompts.SYSTEM_PROMPT,
            temperature=0.2,
        )
        if schema is not None:
            config.response_mime_type = "application/json"
            config.response_schema = schema

        for attempt in range(MAX_ATTEMPTS):
            self._throttle()
            try:
                return self._client.models.generate_content(
                    model=self.model, contents=prompt, config=config
                )
            except genai_errors.APIError as e:
                code = getattr(e, "code", None)
                if code in (429, 503) and attempt < MAX_ATTEMPTS - 1:
                    delay = min(2**attempt * 5, 60) + random.uniform(0, 2)
                    self._status(f"Rate limited ({code}), retrying in {delay:.0f}s...")
                    time.sleep(delay)
                    continue
                raise
        raise RuntimeError("unreachable")

    def _throttle(self):
        elapsed = time.monotonic() - self._last_request_at
        if elapsed < self._min_interval:
            wait = self._min_interval - elapsed
            self._status(f"Throttling for free-tier quota ({wait:.0f}s)...")
            time.sleep(wait)
        self._last_request_at = time.monotonic()

    def _local_summary(self, run: ReviewRun) -> str:
        counts: dict[str, int] = {}
        for f in run.findings:
            counts[f.severity.value] = counts.get(f.severity.value, 0) + 1
        if counts.get("critical") or counts.get("warning"):
            verdict = "**Verdict: NEEDS WORK**"
        elif run.findings:
            verdict = "**Verdict: APPROVE WITH COMMENTS**"
        else:
            verdict = "**Verdict: APPROVE**"
        lines = [verdict, "", "Automated review findings:"]
        lines += [f"- `{f.path}:{f.line}` — **[{f.severity.value}]** {f.title}" for f in run.findings]
        if not run.findings:
            lines.append("- No issues found.")
        return "\n".join(lines)

    def _append_footer(self, summary: str, run: ReviewRun) -> str:
        footer = [f"\n\n---\n_Reviewed by mr-review (AI, {self.model})._"]
        if run.skipped_files:
            footer.append(
                f"\n⚠️ {len(run.skipped_files)} file(s) were not reviewed (--max-files cap): "
                + ", ".join(f"`{p}`" for p in run.skipped_files[:10])
                + ("..." if len(run.skipped_files) > 10 else "")
            )
        return summary + "".join(footer)
