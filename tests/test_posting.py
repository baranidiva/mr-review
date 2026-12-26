"""P0: one review per head commit, no duplicate comments, safe partial retries."""

from types import SimpleNamespace

import gitlab.exceptions
import pytest
from github import GithubException
from helpers import PATCH, finding, make_mr

from mr_review.config import ConfigError, Settings
from mr_review.diff_utils import commentable_lines
from mr_review.markers import SUMMARY_FP, finding_fp, parse_markers
from mr_review.models import Severity
from mr_review.platforms import parse_target
from mr_review.platforms.base import StaleHeadError
from mr_review.platforms.github_platform import GitHubPlatform
from mr_review.platforms.gitlab_platform import GitLabPlatform

HEAD = "a" * 40
COMMENTABLE = {"app/service.py": commentable_lines(PATCH)}


# ---------------- GitHub fakes ----------------


class FakePR:
    def __init__(self, head=HEAD):
        self.head = SimpleNamespace(sha=head, ref="feature")
        self.base = SimpleNamespace(sha="b" * 40, ref="main")
        self.review_comments: list = []
        self.issue_comments: list = []
        self.reviews: list = []
        self.reject_review = False

    def get_review_comments(self):
        return list(self.review_comments)

    def get_issue_comments(self):
        return list(self.issue_comments)

    def get_reviews(self):
        return list(self.reviews)

    def create_review(self, commit, body, event, comments):
        assert event == "COMMENT"  # never APPROVE / REQUEST_CHANGES
        if self.reject_review:
            raise GithubException(422, {"message": "Unprocessable"}, None)
        me = SimpleNamespace(login="mr-bot")
        self.reviews.append(SimpleNamespace(user=me, body=body))
        for c in comments:
            self.review_comments.append(SimpleNamespace(user=me, body=c["body"], path=c["path"], line=c["line"]))

    def create_issue_comment(self, body):
        self.issue_comments.append(SimpleNamespace(user=SimpleNamespace(login="mr-bot"), body=body))


class FakeRepo:
    def __init__(self, pr):
        self.pr = pr
        self.private = False

    def get_pull(self, n):
        return self.pr

    def get_commit(self, sha):
        return SimpleNamespace(sha=sha)


class FakeGithub:
    def __init__(self, pr):
        self.repo = FakeRepo(pr)

    def get_repo(self, name):
        return self.repo

    def get_user(self):
        return SimpleNamespace(login="mr-bot")


def github(settings, pr=None):
    pr = pr or FakePR()
    target = parse_target("https://github.com/o/r/pull/5")
    return GitHubPlatform(target, settings, client=FakeGithub(pr)), pr


def all_bodies(pr):
    return [c.body for c in pr.review_comments + pr.issue_comments] + [r.body for r in pr.reviews]


def test_github_second_run_posts_nothing(settings):
    gh, pr = github(settings)
    mr = make_mr()
    findings = [finding(line=2), finding(line=3, severity=Severity.critical)]
    first = gh.publish(mr, findings, "**Verdict: NEEDS WORK**", COMMENTABLE)
    assert first.inline_count == 2 and first.summary_posted
    before = len(all_bodies(pr))
    second = gh.publish(mr, findings, "**Verdict: NEEDS WORK**", COMMENTABLE)
    assert second.already_reviewed and len(all_bodies(pr)) == before


def test_github_markers_bind_to_head_sha(settings):
    gh, pr = github(settings)
    mr = make_mr()
    gh.publish(mr, [finding(line=2)], "summary", COMMENTABLE)
    key = gh.review_key(mr)
    found = set().union(*(parse_markers(b, key) for b in all_bodies(pr)))
    assert found == {finding_fp(finding(line=2)), SUMMARY_FP}
    newer = make_mr().model_copy(update={"head_sha": "c" * 40})
    assert gh.review_key(newer) != key


def test_github_stale_head_posts_nothing(settings):
    gh, pr = github(settings, FakePR(head="c" * 40))
    with pytest.raises(StaleHeadError):
        gh.publish(make_mr(), [finding(line=2)], "summary", COMMENTABLE)
    assert all_bodies(pr) == []


def test_github_marker_from_another_user_is_ignored(settings):
    gh, pr = github(settings)
    mr = make_mr()
    key = gh.review_key(mr)
    from mr_review.markers import marker

    pr.issue_comments.append(SimpleNamespace(user=SimpleNamespace(login="someone"), body=marker(key, SUMMARY_FP)))
    report = gh.publish(mr, [finding(line=2)], "summary", COMMENTABLE)
    assert not report.already_reviewed and report.inline_count == 1


def test_github_422_fallback_is_marked_and_not_repeated(settings):
    pr = FakePR()
    pr.reject_review = True
    gh, _ = github(settings, pr)
    mr = make_mr()
    report = gh.publish(mr, [finding(line=2)], "summary", COMMENTABLE)
    assert report.inline_count == 0 and report.fallback_count == 1
    assert len(pr.issue_comments) == 1
    assert gh.publish(mr, [finding(line=2)], "summary", COMMENTABLE).already_reviewed


def test_github_duplicate_findings_in_one_run_posted_once(settings):
    gh, pr = github(settings)
    report = gh.publish(make_mr(), [finding(line=2, title="A"), finding(line=2, title="B")], "s", COMMENTABLE)
    assert report.inline_count == 1 and len(pr.review_comments) == 1


def test_github_posting_needs_token():
    gh, _ = github(Settings(google_api_key="k"))
    with pytest.raises(ConfigError, match="GITHUB_TOKEN"):
        gh.publish(make_mr(), [finding(line=2)], "s", COMMENTABLE)


def test_github_missing_patch_detected(settings):
    pr = FakePR()
    files = [
        SimpleNamespace(filename="big.sql", previous_filename=None, patch=None, status="modified"),
        SimpleNamespace(filename="logo.png", previous_filename=None, patch=None, status="added"),
    ]
    pr.get_files = lambda: files
    pr.title, pr.body = "t", "b"
    gh, _ = github(settings, pr)
    mr = gh.fetch_mr()
    big, logo = mr.files
    assert big.patch_missing and not big.is_binary
    assert logo.is_binary and not logo.patch_missing
    assert mr.is_private is False


# ---------------- GitLab fakes ----------------


class FakeNotes:
    def __init__(self, store):
        self.store = store

    def list(self, iterator=True):
        return list(self.store)

    def create(self, data):
        self.store.append(SimpleNamespace(author={"username": "mr-bot"}, body=data["body"]))


class FakeDiscussions:
    def __init__(self, store, fail_lines=()):
        self.store = store
        self.fail_lines = set(fail_lines)

    def create(self, data):
        if data["position"]["new_line"] in self.fail_lines:
            raise gitlab.exceptions.GitlabCreateError("position invalid")
        self.store.append(SimpleNamespace(author={"username": "mr-bot"}, body=data["body"]))


class FakeMR:
    def __init__(self, head=HEAD, fail_lines=()):
        self.store: list = []
        self.notes = FakeNotes(self.store)
        self.discussions = FakeDiscussions(self.store, fail_lines)
        self.diff_refs = {"head_sha": head, "base_sha": "b" * 40, "start_sha": "b" * 40}


class FakeProject:
    def __init__(self, mr):
        self.mr = mr
        self.visibility = "private"
        self.mergerequests = self

    def get(self, n):
        return self.mr


class FakeGitlab:
    def __init__(self, mr):
        self.projects = SimpleNamespace(get=lambda name: FakeProject(mr))
        self.user = SimpleNamespace(username="mr-bot")

    def auth(self):
        pass


def gitlab_platform(settings, mr_fake):
    target = parse_target("https://gitlab.com/g/p/-/merge_requests/9")
    return GitLabPlatform(target, settings, client=FakeGitlab(mr_fake))


def test_gitlab_partial_failure_then_rerun_completes_without_duplicates(settings):
    fake = FakeMR(fail_lines={3})
    gl = gitlab_platform(settings, fake)
    mr = make_mr()
    findings = [finding(line=2), finding(line=3)]
    first = gl.publish(mr, findings, "summary", COMMENTABLE)
    assert first.inline_count == 1 and first.fallback_count == 1
    count = len(fake.store)  # 1 discussion + summary with the folded finding
    assert gl.publish(mr, findings, "summary", COMMENTABLE).already_reviewed
    assert len(fake.store) == count


def test_gitlab_crash_before_summary_resumes_with_missing_only(settings):
    fake = FakeMR()
    gl = gitlab_platform(settings, fake)
    mr = make_mr()
    key = gl.review_key(mr)
    # Simulate an earlier run that posted line 2 and then died before the summary.
    from mr_review.platforms.base import render_finding_body

    fake.store.append(SimpleNamespace(author={"username": "mr-bot"}, body=render_finding_body(finding(line=2), key)))
    report = gl.publish(mr, [finding(line=2), finding(line=3)], "summary", COMMENTABLE)
    assert report.skipped_existing == 1 and report.inline_count == 1 and report.summary_posted
    bodies = [n.body for n in fake.store]
    assert sum("fp=" + finding_fp(finding(line=2)) in b for b in bodies) == 1


def test_gitlab_stale_head(settings):
    gl = gitlab_platform(settings, FakeMR(head="d" * 40))
    with pytest.raises(StaleHeadError):
        gl.publish(make_mr(), [finding(line=2)], "s", COMMENTABLE)


def test_gitlab_private_visibility(settings):
    fake = FakeMR()
    fake.title, fake.description, fake.source_branch, fake.target_branch = "t", "d", "f", "main"
    fake.changes = lambda: {"changes": [{"new_path": "a.py", "old_path": "a.py", "diff": PATCH}]}
    gl = gitlab_platform(settings, fake)
    assert gl.fetch_mr().is_private is True


def test_posted_text_has_no_live_mentions(settings):
    gh, pr = github(settings)
    gh.publish(make_mr(), [finding(line=2, body="ask @alice")], "s", COMMENTABLE)
    assert "@alice" not in pr.review_comments[0].body
