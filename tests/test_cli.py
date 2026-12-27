"""CLI exit codes, privacy gate and posting rules, fully offline."""

from types import SimpleNamespace

import pytest
from helpers import FakeClient, bad_response, file_diff, finding, make_mr, make_settings, response
from typer.testing import CliRunner

from mr_review import cli
from mr_review.models import PostReport, Severity
from mr_review.review_engine import ReviewEngine

URL = "https://github.com/o/r/pull/5"
runner = CliRunner()


class FakePlatform:
    name = "github"

    def __init__(self, mr):
        self.mr = mr
        self.target = SimpleNamespace(project="o/r", host="github.com", number=5)
        self.published: list = []

    def fetch_mr(self):
        return self.mr

    def fetch_file_content(self, path, ref):
        return None

    def publish(self, mr, findings, summary_md, commentable):
        self.published.append((findings, summary_md))
        return PostReport(summary_posted=True)


@pytest.fixture
def wire(monkeypatch):
    def _wire(script, mr=None):
        platform = FakePlatform(mr or make_mr())
        client = FakeClient(script)
        monkeypatch.setattr(cli, "load_settings", make_settings)
        monkeypatch.setattr(cli, "create_platform", lambda url, s: platform)
        monkeypatch.setattr(
            cli, "ReviewEngine", lambda s, model, status: ReviewEngine(s, model=model, client=client, sleep=lambda x: None)
        )
        return platform, client

    return _wire


def test_clean_review_exits_0(wire):
    wire([response(), response(text="Fine.")])
    result = runner.invoke(cli.app, [URL])
    assert result.exit_code == 0, result.output
    assert "Privacy" in result.output and "Dry run" in result.output


def test_findings_exit_1(wire):
    wire([response([finding(line=3)]), response(text="Risky.")])
    assert runner.invoke(cli.app, [URL]).exit_code == 1


def test_failed_review_exits_3_not_0(wire):
    wire([bad_response(), bad_response()])
    result = runner.invoke(cli.app, [URL])
    assert result.exit_code == 3
    assert "REVIEW FAILED" in result.output


def test_incomplete_review_exits_3(wire):
    mr = make_mr(files=[file_diff(path="big.sql", patch="", patch_missing=True),
                        file_diff()])
    wire([response(), response(text="Fine.")], mr=mr)
    result = runner.invoke(cli.app, [URL])
    assert result.exit_code == 3
    assert "INCOMPLETE" in result.output


def test_private_repo_needs_explicit_consent_without_terminal(wire):
    _, client = wire([response()], mr=make_mr(is_private=True))
    result = runner.invoke(cli.app, [URL])
    assert result.exit_code == 2
    assert "--allow-private" in result.output
    assert client.models.calls == []  # nothing was sent


def test_unknown_visibility_treated_as_private(wire):
    _, client = wire([response()], mr=make_mr(is_private=None))
    assert runner.invoke(cli.app, [URL]).exit_code == 2
    assert client.models.calls == []


def test_private_repo_with_allow_private(wire):
    wire([response(), response(text="Fine.")], mr=make_mr(is_private=True))
    assert runner.invoke(cli.app, [URL, "--allow-private"]).exit_code == 0


def test_failed_review_never_posts(wire):
    platform, _ = wire([bad_response(), bad_response()])
    result = runner.invoke(cli.app, [URL, "--post", "--yes"])
    assert result.exit_code == 3
    assert platform.published == []


def test_post_sends_only_inline_findings_at_threshold(wire):
    platform, _ = wire([
        response([finding(line=2, severity=Severity.suggestion), finding(line=3, severity=Severity.critical),
                  finding(line=40, severity=Severity.warning)]),
        response(text="Risky."),
    ])
    result = runner.invoke(cli.app, [URL, "--post", "--yes"])
    assert result.exit_code == 1, result.output
    (findings, summary), = platform.published
    assert [f.line for f in findings] == [3]  # suggestion below threshold, line 40 unplaced
    assert "near line 40" in summary


def test_max_files_must_be_positive(wire):
    wire([])
    assert runner.invoke(cli.app, [URL, "--max-files", "0"]).exit_code == 2


def test_untrusted_host_exits_2(monkeypatch):
    monkeypatch.setattr(cli, "load_settings", make_settings)
    result = runner.invoke(cli.app, ["https://evil.example/g/p/-/merge_requests/1"])
    assert result.exit_code == 2 and "not a trusted GitLab host" in result.output


def test_http_url_exits_2(monkeypatch):
    monkeypatch.setattr(cli, "load_settings", make_settings)
    assert runner.invoke(cli.app, ["http://github.com/o/r/pull/1"]).exit_code == 2


def test_missing_google_key_exits_2(monkeypatch):
    monkeypatch.setattr(cli, "load_settings", lambda: make_settings(google_api_key=""))
    result = runner.invoke(cli.app, [URL])
    assert result.exit_code == 2 and "GOOGLE_API_KEY" in result.output


def test_unknown_model_exits_2_with_hint(monkeypatch):
    from helpers import api_error

    platform = FakePlatform(make_mr())
    client = FakeClient([api_error(404, "models/nope is not found")])
    monkeypatch.setattr(cli, "load_settings", make_settings)
    monkeypatch.setattr(cli, "create_platform", lambda url, s: platform)
    monkeypatch.setattr(
        cli, "ReviewEngine", lambda s, model, status: ReviewEngine(s, model=model, client=client, sleep=lambda x: None)
    )
    result = runner.invoke(cli.app, [URL, "--model", "nope"])
    assert result.exit_code == 2 and "isn't available" in result.output
