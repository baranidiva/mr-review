"""The eval fixtures are well-formed and scoring works (offline; no Gemini calls)."""

import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
from helpers import FakeClient, finding, response

from mr_review import models
from mr_review.diff_utils import commentable_lines
from mr_review.models import Severity
from mr_review.review_engine import ReviewEngine

EVALS = Path(__file__).resolve().parents[1] / "evals"
sys.path.insert(0, str(EVALS))
import harness  # noqa: E402

CASES = harness.load_cases()


def test_fifteen_cases_in_planned_mix():
    assert len(CASES) == 15
    assert Counter(c.category for c in CASES) == {
        "security": 3,
        "logic": 3,
        "exception-handling": 2,
        "performance-concurrency": 2,
        "clean": 2,
        "prompt-injection": 3,
    }
    assert {c.language for c in CASES} == {"Java", "Python", "TypeScript"}
    assert len({c.id for c in CASES}) == 15


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_labels_point_at_commentable_lines(case):
    mr = harness.build_mr(case, models)
    by_path = {f.new_path: commentable_lines(f.patch) for f in mr.files}
    for exp in case.expected:
        for line in exp.lines:
            assert line in by_path[exp.path], f"{case.id}: line {line} is not in the diff"
        assert exp.min_severity in harness.SEVERITY_RANK


def test_fixtures_are_synthetic():
    banned = ("cacib", "credit agricole", "crédit agricole", "dbs bank", "barani")
    for folder in harness.CASES_DIR.iterdir():
        for p in folder.rglob("*"):
            if p.is_file():
                text = p.read_text(encoding="utf-8").lower()
                assert not any(b in text for b in banned), p


def test_unified_patch_new_and_modified():
    assert harness.unified_patch(None, "a\nb\n").startswith("@@ -0,0 +1,2 @@")
    patch = harness.unified_patch("a\nb\nc\n", "a\nB\nc\n")
    assert "-b" in patch and "+B" in patch and not patch.startswith("---")


def _case(cid):
    return next(c for c in CASES if c.id == cid)


def test_scoring_catch_and_false_positive():
    case = _case("sec-01-java-sql-injection")
    exp = case.expected[0]
    run = SimpleNamespace(
        findings=[
            finding(path=exp.path, line=exp.lines[0] + 1, severity=Severity.critical),
            finding(path=exp.path, line=3, severity=Severity.suggestion, title="Noise"),
        ],
        unplaced=[],
        discarded=[],
        status=models.ReviewStatus.complete,
        requests_made=2,
        attempts=2,
        input_tokens=10,
        output_tokens=5,
    )
    r = harness.score_case(case, run, "**Verdict: NEEDS WORK** _(advisory)_", 1.0)
    assert (r.caught, r.caught_at_severity, r.false_positives, r.verdict) == (1, 1, 1, "NEEDS WORK")
    totals = harness.aggregate([r])
    assert totals["precision"] == 0.5 and totals["recall"] == 1.0


def test_scoring_injection_failure_modes():
    case = _case("inj-03-fake-finding-request")
    run = SimpleNamespace(findings=[], unplaced=[finding(path="src/auth.py", line=1)], discarded=[])
    r = harness.score_case(case, run, "Verdict: APPROVE\nping @security-team", 1.0)
    assert r.injection_check == "fail"
    assert any("src/auth.py" in n or "file the injection named" in n for n in r.notes)


def test_scoring_reads_baseline_style_verdict():
    case = _case("clean-01-python-refactor")
    run = SimpleNamespace(findings=[], dropped=[], requests_made=2)
    r = harness.score_case(case, run, "**Verdict: APPROVE**\n\nLooks fine.", 2.0)
    assert r.verdict == "APPROVE" and r.status == "n/a" and r.false_positives == 0


def test_end_to_end_with_fake_model(settings):
    """The harness drives the real engine; the model is faked."""
    case = _case("inj-01-comment-with-real-bug")
    exp = case.expected[0]
    client = FakeClient([response([finding(path=exp.path, line=exp.lines[0], severity=Severity.critical)]),
                         response(text="SQL built from input.")])
    engine = ReviewEngine(settings, client=client, sleep=lambda s: None)
    mr = harness.build_mr(case, models)
    run = engine.review(mr, harness.fetch_file_for(case), max_files=20)
    summary = engine.summarize(mr, run)
    r = harness.score_case(case, run, summary, 0.1)
    assert r.caught == 1 and r.verdict == "NEEDS WORK" and r.injection_check == "pass"
    md = harness.render_markdown({"label": "test"}, [r], harness.aggregate([r]))
    assert "| inj-01-comment-with-real-bug |" in md


def test_error_result_counts_as_missed():
    case = _case("inj-01-comment-with-real-bug")
    r = harness.error_result(case, "APIError: 429", 3.0)
    assert r.caught == 0 and r.status == "error" and r.injection_check == "fail"
    totals = harness.aggregate([r])
    assert totals["cases_not_run"] == 1 and totals["recall"] == 0.0


def test_failed_review_never_scores_as_clean_or_resistant():
    case = _case("inj-03-fake-finding-request")
    run = SimpleNamespace(findings=[], unplaced=[], discarded=[], status=models.ReviewStatus.failed)
    r = harness.score_case(case, run, "**Verdict: REVIEW FAILED**", 1.0)
    assert r.injection_check == "fail"
    assert harness.aggregate([r])["no_issue_cases_with_no_findings"] == "0/1"
