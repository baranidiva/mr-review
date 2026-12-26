"""Offline fakes: no test talks to Gemini, GitHub or GitLab."""

from __future__ import annotations

from types import SimpleNamespace

from google.genai import errors as genai_errors

from mr_review.config import Settings
from mr_review.models import FileDiff, Finding, MRInfo, ReviewResult, Severity

FAKE_GOOGLE_KEY = "fake-google-key-DO-NOT-LEAK-111"
FAKE_GITHUB_TOKEN = "fake-github-token-DO-NOT-LEAK-222"
FAKE_GITLAB_TOKEN = "fake-gitlab-token-DO-NOT-LEAK-333"


def api_error(code: int, message: str = "boom") -> genai_errors.APIError:
    return genai_errors.APIError(code, {"error": {"code": code, "message": message, "status": "X"}})


def response(findings=(), file_summary="ok", text=None, tokens=(100, 20)):
    parsed = ReviewResult(findings=list(findings), file_summary=file_summary) if text is None else None
    usage = SimpleNamespace(prompt_token_count=tokens[0], candidates_token_count=tokens[1])
    return SimpleNamespace(parsed=parsed, text=text or "", usage_metadata=usage)


def bad_response():
    """A response whose structured output didn't parse."""
    return SimpleNamespace(parsed=None, text="not json", usage_metadata=None)


class FakeModels:
    def __init__(self, script):
        self.script = list(script)
        self.calls: list[dict] = []

    def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        if not self.script:
            raise AssertionError("FakeModels: no scripted response left")
        item = self.script.pop(0)
        if callable(item) and not isinstance(item, SimpleNamespace):
            item = item(contents)
        if isinstance(item, Exception):
            raise item
        return item


class FakeClient:
    def __init__(self, script):
        self.models = FakeModels(script)


def finding(path="app/service.py", line=11, severity=Severity.warning, title="Bug", body="Explained"):
    return Finding(path=path, line=line, severity=severity, category="bug", title=title, body=body)


PATCH = """\
@@ -1,3 +1,5 @@
 import os
+def get_user(name):
+    return db.execute("SELECT * FROM users WHERE name = '" + name + "'")
 x = 1
 y = 2
"""
# commentable new lines: 1 (ctx), 2, 3 (add), 4, 5 (ctx)


def file_diff(path="app/service.py", patch=PATCH, **kw) -> FileDiff:
    return FileDiff(new_path=path, old_path=path, patch=patch, is_new=kw.pop("is_new", True), **kw)


def make_mr(files=None, title="Add lookup", description="Adds a helper", is_private=False) -> MRInfo:
    return MRInfo(
        title=title,
        description=description,
        source_branch="feature",
        target_branch="main",
        head_sha="a" * 40,
        base_sha="b" * 40,
        start_sha="b" * 40,
        files=files if files is not None else [file_diff()],
        is_private=is_private,
    )


def make_settings(**overrides) -> Settings:
    values = dict(
        google_api_key=FAKE_GOOGLE_KEY,
        github_token=FAKE_GITHUB_TOKEN,
        gitlab_token=FAKE_GITLAB_TOKEN,
        gitlab_url="",
    )
    values.update(overrides)
    return Settings(**values)


def no_fetch(path, ref):
    return None
