"""Mask well-known secret formats before any text is sent to the model.

Best effort only: it catches common token shapes and obvious `password = "..."`
assignments. Every replacement keeps line breaks, so diff line numbers don't move.
"""

from __future__ import annotations

import re

REDACTED = "[REDACTED]"

_TOKEN_PATTERNS = [
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),                 # AWS access key id
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),                # GitHub tokens
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b"),              # GitHub fine-grained PAT
    re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}\b"),                 # GitLab PAT
    re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),                    # Google API key
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),              # Slack
    re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b"),  # Stripe-style
]

_ASSIGNMENT = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|"
    r"client[_-]?secret|private[_-]?key)\b(\s*[:=]\s*)([\"'])([^\"'\s]{8,})\3"
)

_PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----.*?(?:-----END (?:[A-Z]+ )*PRIVATE KEY-----|\Z)",
    re.DOTALL,
)


def _mask_block(match: re.Match) -> str:
    lines = match.group(0).split("\n")
    out = ["[REDACTED PRIVATE KEY]"]
    for line in lines[1:]:
        marker = line[0] if line[:1] in ("+", "-", " ") else ""
        out.append(marker + REDACTED)
    return "\n".join(out)


def redact_secrets(text: str) -> tuple[str, int]:
    """Return (masked text, number of masked items)."""
    if not text:
        return text, 0
    count = 0
    text, n = _PRIVATE_KEY_BLOCK.subn(_mask_block, text)
    count += n
    for pattern in _TOKEN_PATTERNS:
        text, n = pattern.subn(REDACTED, text)
        count += n
    text, n = _ASSIGNMENT.subn(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}{REDACTED}{m.group(3)}", text)
    count += n
    return text, count
