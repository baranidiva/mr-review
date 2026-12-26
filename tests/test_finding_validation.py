from mr_review.diff_utils import commentable_lines, validate_finding
from mr_review.models import Finding, Severity


def make_finding(line: int) -> Finding:
    return Finding(
        path="app.py",
        line=line,
        severity=Severity.warning,
        category="bug",
        title="t",
        body="b",
    )


PATCH = """\
@@ -10,4 +10,5 @@
 context ten
-removed eleven
+added eleven
+added twelve
 context thirteen
"""
# commentable new lines: 10 (ctx), 11 (add), 12 (add), 13 (ctx)


def test_exact_line_kept():
    cm = commentable_lines(PATCH)
    f = validate_finding(make_finding(11), cm)
    assert f is not None and f.line == 11


def test_nearby_line_not_remapped_by_default():
    # Strict by default: a near miss is not moved onto possibly unrelated code.
    cm = commentable_lines(PATCH)
    assert validate_finding(make_finding(14), cm) is None


def test_nearby_line_remapped_when_allowed():
    cm = commentable_lines(PATCH)
    f = validate_finding(make_finding(15), cm, max_delta=3)  # 15 -> 13 within ±3
    assert f is not None and f.line == 13


def test_prefers_closest_line_when_allowed():
    cm = commentable_lines(PATCH)
    f = validate_finding(make_finding(14), cm, max_delta=3)
    assert f is not None and f.line == 13


def test_far_line_dropped():
    cm = commentable_lines(PATCH)
    assert validate_finding(make_finding(50), cm, max_delta=3) is None


def test_empty_commentable_drops():
    assert validate_finding(make_finding(1), {}) is None
