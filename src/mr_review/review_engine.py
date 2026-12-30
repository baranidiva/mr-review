"""Gemini-powered review engine: batching, free-tier throttling, validation.

The engine records exactly what it covered. A review is only "complete" when
every reviewable file was sent and every batch came back valid; anything else
is "incomplete" or "failed", and the verdict is computed from that in code.
"""

from __future__ import annotations

import fnmatch
import json
import random
import secrets
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types

from . import diff_utils, prompts
from .config import Settings
from .models import FileDiff, Finding, MRInfo, ReviewResult, ReviewStatus
from .redact import redact_secrets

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

GENERATED_GLOBS = [
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock",
    "Cargo.lock", "composer.lock", "Gemfile.lock", "go.sum",
    "*.min.js", "*.min.css", "*.map", "*.svg", "*.lock",
]

# Never sent to the model, even when changed.
SENSITIVE_GLOBS = [
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "*.kdbx",
    "credentials.json", "service-account*.json", ".netrc", ".npmrc", ".pypirc",
]

MAX_BATCH_CHARS = 60_000       # hard cap on one request's prompt (~15k tokens)
MAX_FULL_CONTENT_LINES = 400   # fetch full file as context only below this
MAX_DESCRIPTION_CHARS = 4_000
MAX_FINDINGS_PER_FILE = 5
MAX_ATTEMPTS = 5
# Bad key, no permission or unknown model: retrying other batches won't help.
FATAL_API_CODES = {400, 401, 403, 404}
# google-genai 3.x defaults to the v1 API, where "-latest" aliases such as
# gemini-flash-latest return 404. Pin the API version the tool was built for.
GEMINI_API_VERSION = "v1beta"
# Without a timeout a stuck request can hang the CLI forever (seen with busy models).
REQUEST_TIMEOUT_MS = 120_000


def _network_errors() -> tuple[type[Exception], ...]:
    """Timeout and connection errors from whichever HTTP client google-genai uses."""
    found: list[type[Exception]] = [TimeoutError, ConnectionError]
    for module_name in ("httpx", "httpx2"):
        try:
            module = __import__(module_name)
        except ImportError:
            continue
        for name in ("TimeoutException", "ConnectError"):
            cls = getattr(module, name, None)
            if isinstance(cls, type) and issubclass(cls, Exception):
                found.append(cls)
    return tuple(found)


NETWORK_ERRORS = _network_errors()


def _matches(path: str, globs: list[str]) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(path, pat) for pat in globs)


def exclusion_reason(f: FileDiff) -> str | None:
    """Why a changed file is not sent to the model, or None if it is reviewable.

    "missing patch" is special: the file is text but the platform returned no diff
    (usually too large), so the review can't be complete."""
    if f.is_deleted:
        return "deleted"
    if _matches(f.new_path, SENSITIVE_GLOBS):
        return "sensitive file"
    if f.is_binary:
        return "binary"
    if f.patch_missing or not f.patch:
        return "missing patch"
    if _matches(f.new_path, GENERATED_GLOBS):
        return "lock or generated file"
    return None


def is_reviewable(f: FileDiff) -> bool:
    return exclusion_reason(f) is None


@dataclass
class ReviewRun:
    findings: list[Finding] = field(default_factory=list)       # validated, placeable inline
    unplaced: list[Finding] = field(default_factory=list)       # right file, line not in diff: summary only
    discarded: list[Finding] = field(default_factory=list)      # file not in the batch: never shown on the PR
    file_summaries: list[str] = field(default_factory=list)
    reviewed_files: list[str] = field(default_factory=list)
    excluded_files: list[tuple[str, str]] = field(default_factory=list)  # (path, reason)
    missing_patch_files: list[str] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)      # --max-files cap
    oversized_files: list[str] = field(default_factory=list)
    failed_batches: list[list[str]] = field(default_factory=list)
    batches_ok: int = 0
    redactions: int = 0
    requests_made: int = 0      # logical requests (one per batch / summary)
    attempts: int = 0           # actual API calls, retries included
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def failed_files(self) -> list[str]:
        return [p for batch in self.failed_batches for p in batch]

    @property
    def status(self) -> ReviewStatus:
        if self.failed_batches and self.batches_ok == 0:
            return ReviewStatus.failed
        if (
            self.failed_batches
            or self.skipped_files
            or self.oversized_files
            or self.missing_patch_files
            or not self.reviewed_files
        ):
            return ReviewStatus.incomplete
        return ReviewStatus.complete

    @property
    def all_findings(self) -> list[Finding]:
        return self.findings + self.unplaced


def resolve_path(path: str, candidates: set[str]) -> str | None:
    """Exact match, or the single candidate ending in '/<path>'. Ambiguous -> None."""
    if path in candidates:
        return path
    matches = [c for c in candidates if c.endswith("/" + path)]
    return matches[0] if len(matches) == 1 else None


class ReviewEngine:
    def __init__(
        self,
        settings: Settings,
        model: str = DEFAULT_MODEL,
        status: Callable[[str], None] = lambda msg: None,
        client=None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._client = client or genai.Client(
            api_key=settings.require_google_api_key(),
            http_options=genai_types.HttpOptions(api_version=GEMINI_API_VERSION, timeout=REQUEST_TIMEOUT_MS),
        )
        self.model = model
        self._status = status
        self._sleep = sleep
        self.nonce = secrets.token_hex(8)
        rpm = FREE_TIER_RPM.get(model, 10)
        self._min_interval = 60.0 / rpm * 1.05  # small safety margin
        self._last_request_at = 0.0
        self._run: ReviewRun | None = None

    # ---------- public API ----------

    def review(self, mr: MRInfo, fetch_file: Callable[[str, str], str | None], max_files: int) -> ReviewRun:
        if max_files < 1:
            raise ValueError("max_files must be at least 1")
        run = ReviewRun()
        self._run = run

        files: list[FileDiff] = []
        for f in mr.files:
            reason = exclusion_reason(f)
            if reason == "missing patch":
                run.missing_patch_files.append(f.new_path)
            elif reason:
                run.excluded_files.append((f.new_path, reason))
            else:
                files.append(f)

        if len(files) > max_files:
            # review the largest changes first; report the rest
            files.sort(key=lambda f: len(f.patch), reverse=True)
            run.skipped_files = [f.new_path for f in files[max_files:]]
            files = files[:max_files]

        title, description = self._mr_text(mr)
        overhead = len(self._user_prompt(title, description, ""))
        budget = MAX_BATCH_CHARS - overhead

        sections: list[tuple[str, str]] = []
        for f in files:
            section = self._file_section(f, mr, fetch_file, budget)
            if section is None:
                run.oversized_files.append(f.new_path)
            else:
                sections.append(section)

        commentable = {f.new_path: diff_utils.commentable_lines(f.patch) for f in files}
        batches = self._pack_batches(sections, budget)

        for i, batch in enumerate(batches, 1):
            paths = [p for p, _ in batch]
            self._status(f"Reviewing batch {i}/{len(batches)} ({len(batch)} file(s))...")
            run.requests_made += 1
            try:
                result = self._call_review(title, description, [text for _, text in batch])
            except genai_errors.APIError as e:
                if getattr(e, "code", None) in FATAL_API_CODES:
                    raise
                result = None
            except NETWORK_ERRORS:
                result = None  # timed out or couldn't connect after retries
            if result is None:
                run.failed_batches.append(paths)
                continue
            run.batches_ok += 1
            run.reviewed_files.extend(paths)
            run.file_summaries.append(result.file_summary)
            self._accept_findings(run, result.findings, set(paths), commentable)
        return run

    def summarize(self, mr: MRInfo, run: ReviewRun) -> str:
        """Markdown summary: verdict (computed in code), model-written assessment, coverage."""
        from .verdict import compute_verdict, coverage_markdown, strip_verdict_lines

        verdict = compute_verdict(run)
        assessment = ""
        if run.status != ReviewStatus.failed and run.batches_ok:
            findings_json = json.dumps([f.model_dump(mode="json") for f in run.all_findings], indent=1)
            prompt = prompts.SUMMARY_PROMPT_TEMPLATE.format(
                nonce=self.nonce,
                title=prompts.neutralize_tags(mr.title)[:300],
                findings_json=prompts.neutralize_tags(findings_json),
                file_summaries=prompts.neutralize_tags("\n".join(f"- {s}" for s in run.file_summaries)),
            )
            try:
                run.requests_made += 1
                resp = self._generate(prompt, schema=None)
                assessment = strip_verdict_lines((resp.text or "").strip())[:2500]
            except (genai_errors.APIError, *NETWORK_ERRORS):
                assessment = ""
        if not assessment:
            assessment = self._local_summary(run)

        parts = [f"**Verdict: {verdict.value}** _(advisory)_", "", assessment, "", coverage_markdown(run)]
        parts.append(f"\n---\n_Reviewed by mr-review (AI, {self.model}). Advisory only; it never approves or merges._")
        return "\n".join(parts)

    # ---------- internals ----------

    def _mr_text(self, mr: MRInfo) -> tuple[str, str]:
        title, n1 = redact_secrets(mr.title or "")
        desc, n2 = redact_secrets((mr.description or "(no description)")[:MAX_DESCRIPTION_CHARS])
        if self._run is not None:
            self._run.redactions += n1 + n2
        return prompts.neutralize_tags(title)[:300], prompts.neutralize_tags(desc)

    def _user_prompt(self, title: str, description: str, file_sections: str) -> str:
        return prompts.USER_PROMPT_TEMPLATE.format(
            nonce=self.nonce, title=title, description=description, file_sections=file_sections
        )

    def _file_section(self, f: FileDiff, mr: MRInfo, fetch_file, budget: int) -> tuple[str, str] | None:
        patch, n = redact_secrets(f.patch)
        annotated = prompts.neutralize_tags(diff_utils.annotate_patch(patch))
        full_section = ""
        if not f.is_new:  # new files: the diff already IS the full content
            content = fetch_file(f.new_path, mr.head_sha)
            if content and content.count("\n") <= MAX_FULL_CONTENT_LINES:
                content, m = redact_secrets(content)
                n += m
                full_section = prompts.FULL_CONTENT_TEMPLATE.format(content=prompts.neutralize_tags(content))
        path = prompts.neutralize_tags(f.new_path)
        text = prompts.FILE_SECTION_TEMPLATE.format(
            path=path, annotated_diff=annotated, full_content_section=full_section
        )
        if len(text) > budget and full_section:
            # drop the context first; the diff is what matters
            text = prompts.FILE_SECTION_TEMPLATE.format(path=path, annotated_diff=annotated, full_content_section="")
        if len(text) > budget:
            return None
        if self._run is not None:
            self._run.redactions += n
        return f.new_path, text

    @staticmethod
    def _pack_batches(sections: list[tuple[str, str]], budget: int = MAX_BATCH_CHARS) -> list[list[tuple[str, str]]]:
        batches: list[list[tuple[str, str]]] = []
        current: list[tuple[str, str]] = []
        size = 0
        for path, text in sections:
            cost = len(text) + 2  # "\n\n" separator
            if current and size + cost > budget:
                batches.append(current)
                current, size = [], 0
            current.append((path, text))
            size += cost
        if current:
            batches.append(current)
        return batches

    def _accept_findings(self, run: ReviewRun, findings: list[Finding], batch_paths: set[str], commentable) -> None:
        per_file: Counter[str] = Counter()
        seen = {(f.path, f.line) for f in run.all_findings}
        for finding in findings:
            path = resolve_path(finding.path, batch_paths)
            if path is None:
                run.discarded.append(finding)  # hallucinated, ambiguous or injected path
                continue
            finding = finding.model_copy(update={"path": path})
            if (finding.path, finding.line) in seen:
                continue  # one comment per line
            seen.add((finding.path, finding.line))
            if per_file[path] >= MAX_FINDINGS_PER_FILE:
                continue
            per_file[path] += 1
            if finding.line < 1 or diff_utils.validate_finding(finding, commentable.get(path, {})) is None:
                run.unplaced.append(finding)
            else:
                run.findings.append(finding)

    def _call_review(self, title: str, description: str, file_sections: list[str]) -> ReviewResult | None:
        prompt = self._user_prompt(title, description, "\n\n".join(file_sections))
        resp = self._generate(prompt, schema=ReviewResult)
        parsed = self._parse(resp)
        if parsed is None:
            resp = self._generate(prompt + "\n\nReturn ONLY valid JSON matching the schema.", schema=ReviewResult)
            parsed = self._parse(resp)
        return parsed

    @staticmethod
    def _parse(resp) -> ReviewResult | None:
        parsed = getattr(resp, "parsed", None)
        if isinstance(parsed, ReviewResult):
            return parsed
        if isinstance(parsed, dict):
            try:
                return ReviewResult.model_validate(parsed)
            except Exception:
                return None
        return None

    def _generate(self, prompt: str, schema):
        config = genai_types.GenerateContentConfig(
            system_instruction=prompts.SYSTEM_PROMPT_TEMPLATE.format(nonce=self.nonce),
            temperature=0.2,
        )
        if schema is not None:
            config.response_mime_type = "application/json"
            config.response_schema = schema

        for attempt in range(MAX_ATTEMPTS):
            self._throttle()
            if self._run is not None:
                self._run.attempts += 1
            try:
                resp = self._client.models.generate_content(model=self.model, contents=prompt, config=config)
                self._record_usage(resp)
                return resp
            except genai_errors.APIError as e:
                code = getattr(e, "code", None)
                if code in (429, 500, 503) and attempt < MAX_ATTEMPTS - 1:
                    delay = min(2**attempt * 5, 60) + random.uniform(0, 2)
                    self._status(f"Gemini returned {code}, retrying in {delay:.0f}s...")
                    self._sleep(delay)
                    continue
                raise
            except NETWORK_ERRORS as e:
                if attempt < MAX_ATTEMPTS - 1:
                    delay = min(2**attempt * 5, 60) + random.uniform(0, 2)
                    self._status(f"Gemini request failed ({type(e).__name__}), retrying in {delay:.0f}s...")
                    self._sleep(delay)
                    continue
                raise
        raise RuntimeError("unreachable")

    def _record_usage(self, resp) -> None:
        usage = getattr(resp, "usage_metadata", None)
        if usage is None or self._run is None:
            return
        self._run.input_tokens += getattr(usage, "prompt_token_count", 0) or 0
        self._run.output_tokens += getattr(usage, "candidates_token_count", 0) or 0

    def _throttle(self):
        elapsed = time.monotonic() - self._last_request_at
        if self._last_request_at and elapsed < self._min_interval:
            wait = self._min_interval - elapsed
            self._status(f"Throttling for free-tier quota ({wait:.0f}s)...")
            self._sleep(wait)
        self._last_request_at = time.monotonic()

    @staticmethod
    def _local_summary(run: ReviewRun) -> str:
        if run.status == ReviewStatus.failed:
            return "The automated review could not be completed, so no assessment was made."
        if not run.all_findings:
            return "No issues were found in the reviewed files."
        lines = ["Automated review findings:"]
        lines += [f"- `{f.path}:{f.line}` — **[{f.severity.value}]** {f.title}" for f in run.all_findings]
        return "\n".join(lines)
