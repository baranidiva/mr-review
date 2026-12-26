"""GitLab implementation via python-gitlab.

Inline comments use the discussions API with a `position` dict. The three SHAs
(base/start/head) come from mr.diff_refs and are mandatory. For added lines only
new_line is sent; for unchanged context lines GitLab requires BOTH old_line and
new_line — the commentable-line map from diff_utils supplies the pair.

The token is only attached when the MR's host is the host it belongs to
(see Settings.gitlab_token_for); every other trusted host is read anonymously.
"""

from __future__ import annotations

import gitlab
import gitlab.exceptions

from ..config import Settings
from ..diff_utils import looks_binary
from ..markers import parse_markers
from ..models import FileDiff, Finding, MRInfo, PostOutcome, PostReport
from .base import GitPlatform, fold_findings_into_summary, render_finding_body

MAX_CONTENT_BYTES = 200_000


class GitLabPlatform(GitPlatform):
    name = "gitlab"

    def __init__(self, target, settings: Settings, client: gitlab.Gitlab | None = None):
        self.target = target
        self._settings = settings
        if client is None:
            token = settings.gitlab_token_for(target.host)
            client = gitlab.Gitlab(f"https://{target.host}", private_token=token)
        self._gl = client
        self._project = self._gl.projects.get(target.project)
        self._mr = self._project.mergerequests.get(target.number)

    def fetch_mr(self) -> MRInfo:
        mr = self._mr
        refs = mr.diff_refs or {}
        changes = mr.changes()
        files = []
        for ch in changes.get("changes", []):
            diff = ch.get("diff") or ""
            path = ch["new_path"]
            missing = not diff and not ch.get("deleted_file")
            too_large = bool(ch.get("too_large") or ch.get("collapsed"))
            files.append(
                FileDiff(
                    new_path=path,
                    old_path=ch["old_path"],
                    patch=diff,
                    is_new=bool(ch.get("new_file")),
                    is_deleted=bool(ch.get("deleted_file")),
                    is_renamed=bool(ch.get("renamed_file")),
                    is_binary=missing and looks_binary(path) and not too_large,
                    patch_missing=missing and (too_large or not looks_binary(path)),
                )
            )
        visibility = getattr(self._project, "visibility", None)
        return MRInfo(
            title=mr.title or "",
            description=mr.description or "",
            source_branch=mr.source_branch,
            target_branch=mr.target_branch,
            head_sha=refs.get("head_sha", ""),
            base_sha=refs.get("base_sha", ""),
            start_sha=refs.get("start_sha", ""),
            files=files,
            is_private=visibility != "public",
        )

    def fetch_file_content(self, path: str, ref: str) -> str | None:
        try:
            f = self._project.files.get(file_path=path, ref=ref)
            raw = f.decode()  # base64 -> bytes
            if raw is None or len(raw) > MAX_CONTENT_BYTES:
                return None
            return raw.decode("utf-8", errors="replace")
        except gitlab.exceptions.GitlabError:
            return None

    def current_head_sha(self) -> str:
        fresh = self._project.mergerequests.get(self.target.number)
        return (fresh.diff_refs or {}).get("head_sha", "") or getattr(fresh, "sha", "")

    def existing_markers(self, key: str) -> set[str]:
        self._settings.require_gitlab_token(self.target.host)
        self._gl.auth()
        me = self._gl.user.username
        found: set[str] = set()
        for note in self._mr.notes.list(iterator=True):
            author = getattr(note, "author", None) or {}
            if author.get("username") == me:
                found |= parse_markers(note.body, key)
        return found

    def post_inline_comments(
        self,
        mr_info: MRInfo,
        findings: list[Finding],
        summary_md: str,
        commentable_by_path: dict[str, dict[int, tuple[int | None, int]]],
        key: str,
    ) -> PostReport:
        self._settings.require_gitlab_token(self.target.host)
        report = PostReport()
        leftovers: list[Finding] = []
        old_path_by_new = {f.new_path: f.old_path for f in mr_info.files}
        for finding in findings:
            pair = commentable_by_path.get(finding.path, {}).get(finding.line)
            if pair is None:
                leftovers.append(finding)
                report.outcomes.append(
                    PostOutcome(finding=finding, posted_inline=False, error="line not in diff")
                )
                continue
            old_line, new_line = pair
            position = {
                "base_sha": mr_info.base_sha,
                "start_sha": mr_info.start_sha,
                "head_sha": mr_info.head_sha,
                "position_type": "text",
                "new_path": finding.path,
                "old_path": old_path_by_new.get(finding.path, finding.path),
                "new_line": new_line,
            }
            if old_line is not None:
                # unchanged context line: GitLab requires both numbers
                position["old_line"] = old_line
            try:
                self._mr.discussions.create({"body": render_finding_body(finding, key), "position": position})
                report.outcomes.append(PostOutcome(finding=finding, posted_inline=True))
            except gitlab.exceptions.GitlabError as e:
                leftovers.append(finding)
                report.outcomes.append(
                    PostOutcome(finding=finding, posted_inline=False, error=str(e))
                )
        # The summary goes last: if anything above crashed, a re-run posts only what's missing.
        self.post_summary(fold_findings_into_summary(summary_md, leftovers, key))
        report.summary_posted = True
        return report

    def post_summary(self, body_md: str) -> None:
        self._settings.require_gitlab_token(self.target.host)
        self._mr.notes.create({"body": body_md})
