"""Engine behaviour under model failures, retries, bounds and coverage gaps."""

import pytest
from helpers import (
    PATCH,
    FakeClient,
    api_error,
    bad_response,
    file_diff,
    finding,
    make_mr,
    no_fetch,
    response,
)

from mr_review import review_engine
from mr_review.models import ReviewStatus, Severity, Verdict
from mr_review.review_engine import ReviewEngine, exclusion_reason, resolve_path
from mr_review.verdict import compute_verdict


def engine_for(settings, script):
    client = FakeClient(script)
    return ReviewEngine(settings, client=client, sleep=lambda s: None), client


def test_complete_review_with_finding(settings):
    engine, _ = engine_for(settings, [response([finding(line=3)])])
    run = engine.review(make_mr(), no_fetch, max_files=20)
    assert run.status == ReviewStatus.complete
    assert [f.line for f in run.findings] == [3]
    assert run.input_tokens == 100 and run.output_tokens == 20
    assert compute_verdict(run) == Verdict.needs_work


def test_clean_complete_review_is_approve(settings):
    engine, _ = engine_for(settings, [response()])
    run = engine.review(make_mr(), no_fetch, max_files=20)
    assert run.status == ReviewStatus.complete
    assert compute_verdict(run) == Verdict.approve


def test_malformed_output_twice_fails_review(settings):
    engine, client = engine_for(settings, [bad_response(), bad_response()])
    run = engine.review(make_mr(), no_fetch, max_files=20)
    assert len(client.models.calls) == 2  # one retry with a JSON reminder
    assert run.status == ReviewStatus.failed
    assert compute_verdict(run) == Verdict.review_failed
    assert run.findings == []


def test_malformed_then_valid_output_recovers(settings):
    engine, _ = engine_for(settings, [bad_response(), response([finding(line=2)])])
    run = engine.review(make_mr(), no_fetch, max_files=20)
    assert run.status == ReviewStatus.complete and len(run.findings) == 1


def test_rate_limit_retried_then_succeeds(settings):
    sleeps = []
    client = FakeClient([api_error(429), api_error(503), response()])
    engine = ReviewEngine(settings, client=client, sleep=sleeps.append)
    run = engine.review(make_mr(), no_fetch, max_files=20)
    assert run.status == ReviewStatus.complete
    assert run.attempts == 3 and run.requests_made == 1
    assert len(sleeps) >= 2  # backed off before each retry


def test_persistent_server_error_marks_batch_failed(settings):
    engine, _ = engine_for(settings, [api_error(500)] * review_engine.MAX_ATTEMPTS)
    run = engine.review(make_mr(), no_fetch, max_files=20)
    assert run.status == ReviewStatus.failed


def test_auth_error_is_raised_not_hidden(settings):
    engine, _ = engine_for(settings, [api_error(400, "API key not valid")])
    with pytest.raises(Exception, match="400"):
        engine.review(make_mr(), no_fetch, max_files=20)


def test_one_failed_batch_makes_review_incomplete(settings, monkeypatch):
    monkeypatch.setattr(review_engine, "MAX_BATCH_CHARS", 600)  # one file per batch
    files = [file_diff(path="a.py"), file_diff(path="b.py")]
    engine, _ = engine_for(settings, [response(), bad_response(), bad_response()])
    run = engine.review(make_mr(files=files), no_fetch, max_files=20)
    assert run.batches_ok == 1 and run.failed_files == ["b.py"]
    assert run.status == ReviewStatus.incomplete
    assert compute_verdict(run) == Verdict.incomplete  # never APPROVE


def test_incomplete_with_blocking_finding_is_needs_work(settings, monkeypatch):
    monkeypatch.setattr(review_engine, "MAX_BATCH_CHARS", 600)
    files = [file_diff(path="a.py"), file_diff(path="b.py")]
    engine, _ = engine_for(settings, [response([finding(path="a.py", line=3)]), bad_response(), bad_response()])
    run = engine.review(make_mr(files=files), no_fetch, max_files=20)
    assert compute_verdict(run) == Verdict.needs_work


def test_max_files_cap_is_incomplete(settings):
    files = [file_diff(path=f"f{i}.py") for i in range(3)]
    engine, _ = engine_for(settings, [response()])
    run = engine.review(make_mr(files=files), no_fetch, max_files=2)
    assert len(run.skipped_files) == 1
    assert run.status == ReviewStatus.incomplete


def test_max_files_must_be_positive(settings):
    engine, _ = engine_for(settings, [])
    with pytest.raises(ValueError):
        engine.review(make_mr(), no_fetch, max_files=0)


def test_oversized_file_skipped_and_reported(settings, monkeypatch):
    monkeypatch.setattr(review_engine, "MAX_BATCH_CHARS", 1200)
    huge = "@@ -0,0 +1,400 @@\n" + "".join(f"+line {i} " + "x" * 20 + "\n" for i in range(400))
    files = [file_diff(path="huge.py", patch=huge), file_diff(path="small.py")]
    engine, client = engine_for(settings, [response()])
    run = engine.review(make_mr(files=files), no_fetch, max_files=20)
    assert run.oversized_files == ["huge.py"]
    assert run.status == ReviewStatus.incomplete
    assert all(len(c["contents"]) <= 1200 for c in client.models.calls)


def test_batches_respect_hard_bound(settings, monkeypatch):
    monkeypatch.setattr(review_engine, "MAX_BATCH_CHARS", 900)
    files = [file_diff(path=f"m{i}.py") for i in range(6)]
    engine, client = engine_for(settings, [response()] * 6)
    run = engine.review(make_mr(files=files), no_fetch, max_files=20)
    assert run.status == ReviewStatus.complete
    assert len(client.models.calls) > 1
    assert all(len(c["contents"]) <= 900 for c in client.models.calls)


def test_full_content_dropped_before_skipping(settings, monkeypatch):
    monkeypatch.setattr(review_engine, "MAX_BATCH_CHARS", 1500)
    f = file_diff(path="mod.py", is_new=False)
    engine, client = engine_for(settings, [response()])
    run = engine.review(make_mr(files=[f]), lambda p, r: "ctx line\n" * 200, max_files=20)
    assert run.status == ReviewStatus.complete
    assert "Full new-file content" not in client.models.calls[0]["contents"]


def test_missing_patch_is_incomplete_but_binary_is_excluded(settings):
    files = [
        file_diff(path="big.sql", patch="", patch_missing=True),
        file_diff(path="logo.png", patch="", is_binary=True),
        file_diff(),
    ]
    engine, _ = engine_for(settings, [response()])
    run = engine.review(make_mr(files=files), no_fetch, max_files=20)
    assert run.missing_patch_files == ["big.sql"]
    assert ("logo.png", "binary") in run.excluded_files
    assert run.status == ReviewStatus.incomplete


def test_sensitive_and_lock_files_never_sent(settings):
    files = [file_diff(path=".env"), file_diff(path="certs/server.pem"), file_diff(path="package-lock.json"), file_diff()]
    engine, client = engine_for(settings, [response()])
    run = engine.review(make_mr(files=files), no_fetch, max_files=20)
    prompt = client.models.calls[0]["contents"]
    assert ".env" not in prompt and "server.pem" not in prompt and "package-lock" not in prompt
    reasons = dict(run.excluded_files)
    assert reasons[".env"] == "sensitive file" and reasons["package-lock.json"] == "lock or generated file"
    assert run.status == ReviewStatus.complete


def test_no_reviewable_files_is_incomplete_not_approve(settings):
    engine, client = engine_for(settings, [])
    run = engine.review(make_mr(files=[file_diff(path="yarn.lock")]), no_fetch, max_files=20)
    assert client.models.calls == []
    assert run.status == ReviewStatus.incomplete
    assert compute_verdict(run) == Verdict.incomplete


def test_line_outside_diff_is_unplaced_not_moved(settings):
    engine, _ = engine_for(settings, [response([finding(line=7)])])
    run = engine.review(make_mr(), no_fetch, max_files=20)
    assert run.findings == [] and [f.line for f in run.unplaced] == [7]


def test_duplicate_line_findings_collapsed(settings):
    engine, _ = engine_for(settings, [response([finding(line=3, title="A"), finding(line=3, title="B")])])
    run = engine.review(make_mr(), no_fetch, max_files=20)
    assert len(run.findings) == 1


def test_per_file_finding_cap(settings):
    patch = "@@ -0,0 +1,8 @@\n" + "".join(f"+l{i}\n" for i in range(8))
    many = [finding(line=i) for i in range(1, 9)]
    engine, _ = engine_for(settings, [response(many)])
    run = engine.review(make_mr(files=[file_diff(patch=patch)]), no_fetch, max_files=20)
    assert len(run.findings) == review_engine.MAX_FINDINGS_PER_FILE


def test_resolve_path_exact_unique_and_ambiguous():
    paths = {"src/a/util.py", "src/b/util.py", "app/service.py"}
    assert resolve_path("app/service.py", paths) == "app/service.py"
    assert resolve_path("service.py", paths) == "app/service.py"
    assert resolve_path("util.py", paths) is None  # ambiguous
    assert resolve_path("pp/service.py", paths) is None  # not on a path boundary


def test_exclusion_reasons():
    assert exclusion_reason(file_diff(is_deleted=True)) == "deleted"
    assert exclusion_reason(file_diff(path="id_rsa")) == "sensitive file"
    assert exclusion_reason(file_diff(patch=PATCH)) is None


def test_summary_lists_coverage_and_unplaced(settings, monkeypatch):
    monkeypatch.setattr(review_engine, "MAX_BATCH_CHARS", 600)
    files = [file_diff(path="a.py"), file_diff(path="b.py"), file_diff(path="x.png", patch="", is_binary=True)]
    script = [response([finding(path="a.py", line=9, severity=Severity.suggestion, title="Near miss")]),
              bad_response(), bad_response(), response(text="Assessment text.")]
    engine, _ = engine_for(settings, script)
    mr = make_mr(files=files)
    run = engine.review(mr, no_fetch, max_files=20)
    md = engine.summarize(mr, run)
    assert md.startswith("**Verdict: INCOMPLETE**")
    assert "Coverage: incomplete" in md
    assert "Review failed for: `b.py`" in md
    assert "Excluded (binary): `x.png`" in md
    assert "`a.py` near line 9" in md and "Near miss" in md


def test_failed_review_summary_skips_model_call(settings):
    engine, client = engine_for(settings, [bad_response(), bad_response()])
    mr = make_mr()
    run = engine.review(mr, no_fetch, max_files=20)
    md = engine.summarize(mr, run)
    assert len(client.models.calls) == 2  # no summary call
    assert md.startswith("**Verdict: REVIEW FAILED**")


def test_summary_falls_back_locally_when_quota_gone(settings):
    engine, _ = engine_for(settings, [response([finding(line=3)])] + [api_error(429)] * review_engine.MAX_ATTEMPTS)
    mr = make_mr()
    run = engine.review(mr, no_fetch, max_files=20)
    md = engine.summarize(mr, run)
    assert "Automated review findings" in md and "Verdict: NEEDS WORK" in md


def test_real_client_uses_v1beta_api(settings):
    # google-genai 3.x defaults to v1, where the -latest model aliases return 404.
    engine = ReviewEngine(settings)
    assert engine._client._api_client._http_options.api_version == "v1beta"


def test_unknown_model_404_is_raised_not_hidden(settings):
    engine, _ = engine_for(settings, [api_error(404, "models/x is not found")])
    with pytest.raises(Exception, match="404"):
        engine.review(make_mr(), no_fetch, max_files=20)


def test_real_client_has_request_timeout(settings):
    engine = ReviewEngine(settings)
    assert engine._client._api_client._http_options.timeout == review_engine.REQUEST_TIMEOUT_MS


def test_timeout_is_retried_then_succeeds(settings):
    engine, client = engine_for(settings, [TimeoutError("read timed out"), response()])
    run = engine.review(make_mr(), no_fetch, max_files=20)
    assert run.status == ReviewStatus.complete and run.attempts == 2


def test_persistent_timeout_fails_batch_not_run(settings):
    engine, _ = engine_for(settings, [TimeoutError("read timed out")] * review_engine.MAX_ATTEMPTS)
    run = engine.review(make_mr(), no_fetch, max_files=20)
    assert run.status == ReviewStatus.failed
    assert compute_verdict(run) == Verdict.review_failed


def test_network_errors_include_sdk_http_client():
    names = {cls.__name__ for cls in review_engine.NETWORK_ERRORS}
    assert {"TimeoutError", "ConnectionError"} <= names
    assert "TimeoutException" in names  # from httpx or httpx2, whichever google-genai uses
