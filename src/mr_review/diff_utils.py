"""Unified-diff parsing, LLM annotation, and finding line validation.

Both GitLab and GitHub hand us unified diff hunk text per file; one parser
serves both. Owning the parser lets us emit exactly the (old_line, new_line)
pairs GitLab's position API requires.
"""

from __future__ import annotations

import re
from typing import Literal, NamedTuple

from .models import Finding

BINARY_EXTENSIONS = {
    "png", "jpg", "jpeg", "gif", "bmp", "ico", "webp", "tif", "tiff", "psd",
    "pdf", "zip", "gz", "tgz", "bz2", "xz", "7z", "rar", "jar", "war", "ear",
    "class", "so", "dll", "dylib", "exe", "bin", "o", "a", "pyc",
    "woff", "woff2", "ttf", "otf", "eot", "mp3", "mp4", "mov", "avi", "wav", "ogg",
}


def looks_binary(path: str) -> bool:
    """Guess from the extension whether a file without a diff is binary."""
    name = path.rsplit("/", 1)[-1].lower()
    return "." in name and name.rsplit(".", 1)[-1] in BINARY_EXTENSIONS


HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class DiffLine(NamedTuple):
    kind: Literal["add", "del", "ctx"]
    old_line: int | None  # None for "add"
    new_line: int | None  # None for "del"
    text: str


def parse_patch(patch: str) -> list[DiffLine]:
    """Parse unified diff hunk text into DiffLines with absolute line numbers."""
    lines: list[DiffLine] = []
    old_no = new_no = 0
    in_hunk = False
    for raw in patch.splitlines():
        m = HUNK_HEADER.match(raw)
        if m:
            old_no = int(m.group(1))
            new_no = int(m.group(3))
            in_hunk = True
            continue
        if not in_hunk:
            continue  # file headers (---/+++), git metadata
        if raw.startswith("\\"):
            continue  # "\ No newline at end of file"
        if raw.startswith("+"):
            lines.append(DiffLine("add", None, new_no, raw[1:]))
            new_no += 1
        elif raw.startswith("-"):
            lines.append(DiffLine("del", old_no, None, raw[1:]))
            old_no += 1
        else:
            # context line (leading space, or empty line inside a hunk)
            text = raw[1:] if raw.startswith(" ") else raw
            lines.append(DiffLine("ctx", old_no, new_no, text))
            old_no += 1
            new_no += 1
    return lines


def commentable_lines(patch: str) -> dict[int, tuple[int | None, int]]:
    """Map new-file line number -> (old_line, new_line) for every line that can
    carry an inline comment (added and context lines inside hunks).

    old_line is None for added lines; GitLab needs both numbers for context lines.
    """
    result: dict[int, tuple[int | None, int]] = {}
    for dl in parse_patch(patch):
        if dl.new_line is not None:
            result[dl.new_line] = (dl.old_line, dl.new_line)
    return result


def annotate_patch(patch: str) -> str:
    """Render the diff with explicit new-file line numbers for the LLM.

    Models are unreliable at counting hunk offsets but reliably copy a number
    printed at the start of the line.
    """
    out: list[str] = []
    for dl in parse_patch(patch):
        marker = {"add": "+", "del": "-", "ctx": " "}[dl.kind]
        num = f"{dl.new_line:>5}" if dl.new_line is not None else "     "
        out.append(f"{num} |{marker} {dl.text}")
    return "\n".join(out)


def validate_finding(
    finding: Finding, commentable: dict[int, tuple[int | None, int]], max_delta: int = 0
) -> Finding | None:
    """Return the finding if its line can carry an inline comment, else None (the
    caller lists it in the summary as unplaced).

    By default only the exact line is accepted: moving a comment to a nearby line
    can attach it to the wrong code. max_delta > 0 allows a nearest-line remap."""
    if finding.line in commentable:
        return finding
    for distance in range(1, max_delta + 1):
        for delta in (distance, -distance):
            if finding.line + delta in commentable:
                return finding.model_copy(update={"line": finding.line + delta})
    return None
