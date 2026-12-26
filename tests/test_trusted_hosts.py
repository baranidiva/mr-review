"""P0: credentials only ever go to the host they belong to."""

import pytest

import mr_review.platforms.gitlab_platform as gitlab_platform
from mr_review.config import ConfigError, Settings
from mr_review.platforms import (
    UntrustedHostError,
    UrlDetectionError,
    check_trusted,
    create_platform,
    parse_target,
)

from helpers import FAKE_GITLAB_TOKEN


class RecordingGitlab:
    """Stands in for gitlab.Gitlab and records how it was constructed."""

    instances: list = []

    def __init__(self, url, private_token=None):
        self.url = url
        self.private_token = private_token
        RecordingGitlab.instances.append(self)
        self.projects = self

    def get(self, *_a, **_k):
        return _Obj()


class _Obj:
    def __getattr__(self, name):
        return self

    def get(self, *_a, **_k):
        return self


@pytest.fixture(autouse=True)
def fake_gitlab(monkeypatch):
    RecordingGitlab.instances = []
    monkeypatch.setattr(gitlab_platform.gitlab, "Gitlab", RecordingGitlab)
    return RecordingGitlab


def test_http_url_rejected():
    with pytest.raises(UrlDetectionError, match="https"):
        parse_target("http://gitlab.com/group/proj/-/merge_requests/1")


def test_userinfo_url_rejected():
    with pytest.raises(UrlDetectionError):
        parse_target("https://github.com@evil.example/owner/repo/pull/1")


def test_lookalike_github_host_is_not_github():
    t = parse_target("https://github.com.evil.example/owner/repo/-/merge_requests/1")
    assert t.platform == "gitlab" and t.host == "github.com.evil.example"


def test_default_port_normalized():
    t = parse_target("https://gitlab.com:443/group/proj/-/merge_requests/2")
    assert t.host == "gitlab.com"


def test_untrusted_gitlab_host_rejected_before_connecting(settings, fake_gitlab):
    with pytest.raises(UntrustedHostError, match="GITLAB_URL"):
        create_platform("https://evil.example/group/proj/-/merge_requests/1", settings)
    assert fake_gitlab.instances == []  # never connected, token never sent


def test_lookalike_github_host_rejected(settings, fake_gitlab):
    with pytest.raises(UntrustedHostError):
        create_platform("https://github.com.evil.example/o/r/-/merge_requests/1", settings)
    assert fake_gitlab.instances == []


def test_gitlab_com_gets_token_by_default(settings, fake_gitlab):
    create_platform("https://gitlab.com/group/proj/-/merge_requests/1", settings)
    assert fake_gitlab.instances[0].url == "https://gitlab.com"
    assert fake_gitlab.instances[0].private_token == FAKE_GITLAB_TOKEN


def test_configured_host_trusted_and_gets_token(fake_gitlab):
    s = Settings(gitlab_token=FAKE_GITLAB_TOKEN, gitlab_url="https://git.corp.io")
    create_platform("https://git.corp.io/a/b/-/merge_requests/7", s)
    assert fake_gitlab.instances[0].private_token == FAKE_GITLAB_TOKEN


def test_token_not_sent_to_gitlab_com_when_bound_elsewhere(fake_gitlab):
    s = Settings(gitlab_token=FAKE_GITLAB_TOKEN, gitlab_url="https://git.corp.io")
    create_platform("https://gitlab.com/group/proj/-/merge_requests/1", s)
    assert fake_gitlab.instances[0].private_token is None


def test_posting_to_wrong_host_refused():
    s = Settings(gitlab_token=FAKE_GITLAB_TOKEN, gitlab_url="https://git.corp.io")
    with pytest.raises(ConfigError, match="belongs to git.corp.io"):
        s.require_gitlab_token("gitlab.com")


def test_http_gitlab_url_setting_rejected():
    s = Settings(gitlab_url="http://git.corp.io")
    with pytest.raises(ConfigError, match="https"):
        s.trusted_gitlab_hosts()


def test_github_always_trusted(settings):
    check_trusted(parse_target("https://github.com/o/r/pull/1"), settings)
