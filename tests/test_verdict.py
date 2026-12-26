from helpers import finding

from mr_review.models import Severity, Verdict
from mr_review.review_engine import ReviewRun
from mr_review.verdict import compute_verdict, neutralize_mentions, strip_verdict_lines


def run_with(**kw) -> ReviewRun:
    run = ReviewRun(reviewed_files=["a.py"], batches_ok=1)
    for k, v in kw.items():
        setattr(run, k, v)
    return run


def test_matrix():
    assert compute_verdict(run_with()) == Verdict.approve
    assert compute_verdict(run_with(findings=[finding(severity=Severity.nitpick)])) == Verdict.approve_with_comments
    assert compute_verdict(run_with(findings=[finding(severity=Severity.warning)])) == Verdict.needs_work
    assert compute_verdict(run_with(unplaced=[finding(severity=Severity.critical)])) == Verdict.needs_work
    assert compute_verdict(run_with(skipped_files=["b.py"])) == Verdict.incomplete
    assert compute_verdict(run_with(skipped_files=["b.py"], findings=[finding(severity=Severity.suggestion)])) == Verdict.incomplete
    failed = ReviewRun(failed_batches=[["a.py"]])
    assert compute_verdict(failed) == Verdict.review_failed


def test_discarded_findings_do_not_change_verdict():
    assert compute_verdict(run_with(discarded=[finding(severity=Severity.critical)])) == Verdict.approve


def test_mentions_neutralized():
    assert neutralize_mentions("ping @alice and a@b") == "ping @\u200balice and a@\u200bb"


def test_strip_verdict_lines():
    text = "**Verdict: APPROVE**\nReal content.\nI approve this."
    assert strip_verdict_lines(text) == "Real content."
