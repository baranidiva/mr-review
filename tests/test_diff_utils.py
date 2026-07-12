from mr_review.diff_utils import annotate_patch, commentable_lines, parse_patch

SIMPLE_PATCH = """\
@@ -10,7 +10,8 @@ def transfer(self, amount):
     def transfer(self, amount):
-        balance = self.balance + amount
+        balance = self.balance - amount
+        log.info("transfer", amount)
         self.save(balance)
"""

MULTI_HUNK = """\
@@ -1,3 +1,3 @@
-old first
+new first
 second
 third
@@ -20,2 +20,3 @@
 twenty
+twenty-one inserted
 twenty-one
"""

NO_COUNT_HEADER = "@@ -1 +1 @@\n-a\n+b\n"

NEW_FILE = """\
@@ -0,0 +1,3 @@
+line one
+line two
+line three
"""

NO_NEWLINE = """\
@@ -1,2 +1,2 @@
 keep
-old
+new
\\ No newline at end of file
"""


def test_parse_simple_patch_line_numbers():
    lines = parse_patch(SIMPLE_PATCH)
    kinds = [l.kind for l in lines]
    assert kinds == ["ctx", "del", "add", "add", "ctx"]
    # ctx line: both numbers advance from hunk start
    assert lines[0].old_line == 10 and lines[0].new_line == 10
    # deleted line has only old number
    assert lines[1] == lines[1]._replace(old_line=11, new_line=None)
    # added lines get consecutive new numbers
    assert lines[2].new_line == 11 and lines[3].new_line == 12
    # trailing ctx accounts for both adds
    assert lines[4].old_line == 12 and lines[4].new_line == 13


def test_multi_hunk_resets_counters():
    lines = parse_patch(MULTI_HUNK)
    new_lines = [l.new_line for l in lines if l.kind == "add"]
    assert new_lines == [1, 21]


def test_hunk_header_without_counts():
    lines = parse_patch(NO_COUNT_HEADER)
    assert [(l.kind, l.old_line, l.new_line) for l in lines] == [
        ("del", 1, None),
        ("add", None, 1),
    ]


def test_new_file_patch():
    cm = commentable_lines(NEW_FILE)
    assert cm == {1: (None, 1), 2: (None, 2), 3: (None, 3)}


def test_no_newline_marker_ignored():
    lines = parse_patch(NO_NEWLINE)
    assert [l.kind for l in lines] == ["ctx", "del", "add"]


def test_commentable_lines_context_has_both_numbers():
    cm = commentable_lines(SIMPLE_PATCH)
    assert cm[10] == (10, 10)          # context line: both
    assert cm[11] == (None, 11)        # added line: new only
    assert cm[12] == (None, 12)
    assert cm[13] == (12, 13)          # trailing context after 2 adds / 1 del


def test_annotate_patch_prints_new_line_numbers():
    annotated = annotate_patch(SIMPLE_PATCH)
    lines = annotated.splitlines()
    assert lines[0].startswith("   10 |  ")
    assert lines[1].startswith("      |- ")      # deleted line: no new number
    assert lines[2].startswith("   11 |+ ")
    assert "balance = self.balance - amount" in lines[2]
