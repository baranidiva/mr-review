"""GitHub implementation via PyGithub.

Inline comments are posted as ONE review (create_review with a comments array):
a single API call, a single notification, and the summary rides along as the
review body. The review is atomic — if any comment's line is invalid GitHub
rejects the whole thing with 422, so we retry once with the offenders demoted
to the summary, then fall back to a plain issue comment.
"""

from __future__ import annotations

from github import Auth, Github, GithubException

from ..config import Settings
from ..models import FileDiff, Finding, MRInfo, PostOutcome, PostReport
from .base import GitPlatform, fold_findings_into_summary, render_finding_body

MAX_CONTENT_BYTES = 200_000


class GitHubPlatform(GitPlatform):
    name = "github"

    def __init__(self, target, settings: Settings):
        self.target = target
        # Public PRs can be fetched without a token; posting requires one.
        self._settings = settings
        auth = Auth.Token(settings.github_token) if settings.github_token else None
        self._gh = Github(auth=auth)
        self._repo = self._gh.get_repo(target.project)
        self._pr = self._repo.get_pull(target.number)

    def fetch_mr(self) -> MRInfo:
        pr = self._pr
        files = [
            FileDiff(
                new_path=f.filename,
                old_path=f.previous_filename or f.filename,
                patch=f.patch or "",
                is_new=f.status == "added",
                is_deleted=f.status == "removed",
                is_renamed=f.status == "renamed",
                is_binary=f.patch is None,
            )
            for f in pr.get_files()
        ]
        base_sha = pr.base.sha
        return MRInfo(
            title=pr.title or "",
            description=pr.body or "",
            source_branch=pr.head.ref,
            target_branch=pr.base.ref,
            head_sha=pr.head.sha,
            base_sha=base_sha,
            start_sha=base_sha,
            files=files,
        )

    def fetch_file_content(self, path: str, ref: str) -> str | None:
        try:
            blob = self._repo.get_contents(path, ref=ref)
            if isinstance(blob, list):
                return None
            raw = blob.decoded_content
            if raw is None or len(raw) > MAX_CONTENT_BYTES:
                return None
            return raw.decode("utf-8", errors="replace")
        except GithubException:
            return None

    def post_inline_comments(
        self,
        mr_info: MRInfo,
        findings: list[Finding],
        summary_md: str,
        commentable_by_path: dict[str, dict[int, tuple[int | None, int]]],
    ) -> PostReport:
        self._settings.require_github_token()
        report = PostReport()
        leftovers: list[Finding] = []
        inline: list[Finding] = []
        for finding in findings:
            if finding.line in commentable_by_path.get(finding.path, {}):
                inline.append(finding)
            else:
                leftovers.append(finding)
                report.outcomes.append(
                    PostOutcome(finding=finding, posted_inline=False, error="line not in diff")
                )

        head_commit = self._repo.get_commit(mr_info.head_sha)

        def try_review(batch: list[Finding], body: str) -> bool:
            try:
                self._pr.create_review(
                    commit=head_commit,
                    body=body,
                    event="COMMENT",
                    comments=[
                        {
                            "path": f.path,
                            "line": f.line,
                            "side": "RIGHT",
                            "body": render_finding_body(f),
                        }
                        for f in batch
                    ],
                )
                return True
            except GithubException as e:
                if e.status == 422:
                    return False
                raise

        summary = fold_findings_into_summary(summary_md, leftovers)
        if inline and try_review(inline, summary):
            report.outcomes.extend(PostOutcome(finding=f, posted_inline=True) for f in inline)
            report.summary_posted = True
            return report

        # 422 (or nothing inline): demote everything to a single issue comment.
        leftovers = leftovers + inline
        report.outcomes.extend(
            PostOutcome(finding=f, posted_inline=False, error="review rejected (422)")
            for f in inline
        )
        self.post_summary(fold_findings_into_summary(summary_md, leftovers))
        report.summary_posted = True
        return report

    def post_summary(self, body_md: str) -> None:
        self._settings.require_github_token()
        self._pr.create_issue_comment(body_md)
