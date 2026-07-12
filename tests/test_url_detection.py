import pytest

from mr_review.platforms import UrlDetectionError, parse_target


def test_github_pr():
    t = parse_target("https://github.com/psf/requests/pull/6432")
    assert (t.platform, t.host, t.project, t.number) == ("github", "github.com", "psf/requests", 6432)


def test_github_pr_with_files_tab():
    t = parse_target("https://github.com/psf/requests/pull/6432/files")
    assert t.number == 6432


def test_gitlab_mr():
    t = parse_target("https://gitlab.com/gitlab-org/gitlab/-/merge_requests/12345")
    assert (t.platform, t.host, t.project, t.number) == (
        "gitlab", "gitlab.com", "gitlab-org/gitlab", 12345,
    )


def test_gitlab_self_hosted_subgroups():
    t = parse_target("https://git.corp.io/a/b/c/-/merge_requests/7")
    assert (t.platform, t.host, t.project, t.number) == ("gitlab", "git.corp.io", "a/b/c", 7)


def test_gitlab_diffs_suffix_and_query():
    t = parse_target("https://gitlab.com/group/proj/-/merge_requests/9/diffs?diff_id=1#note_2")
    assert t.number == 9 and t.project == "group/proj"


def test_gitlab_legacy_url_without_dash():
    t = parse_target("https://gitlab.example.com/group/proj/merge_requests/3")
    assert (t.platform, t.project, t.number) == ("gitlab", "group/proj", 3)


def test_garbage_url_raises():
    with pytest.raises(UrlDetectionError):
        parse_target("https://bitbucket.org/x/y/pull-requests/1")
