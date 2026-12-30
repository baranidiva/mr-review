# Changelog

## Unreleased

- Gemini requests now time out after 120 seconds and are retried like a busy server, instead of hanging the run indefinitely. A request that keeps timing out marks its batch as failed.

## 0.2.0 (2026-12-30)

### Security
- Only `https://` PR/MR URLs are accepted; URLs with user info are rejected.
- GitLab hosts must be trusted: gitlab.com, or the host in `GITLAB_URL`. Any other
  host is refused before a connection is made.
- `GITLAB_TOKEN` is only sent to the host it belongs to (`GITLAB_URL`, or gitlab.com
  when unset); other trusted hosts are read anonymously, and posting elsewhere is refused.
- PR title, description, diffs and file contents are wrapped in untrusted-input
  blocks with a random per-run nonce; the system prompt tells the model to treat them
  as data. Spoofed block tags are neutralised.
- Model output is checked: unknown categories become `other`, text is length-capped,
  findings for files that weren't reviewed are discarded, and @-mentions in posted
  text are neutralised so the bot can't ping people.
- Sensitive files (`.env`, keys, keystores, credential files) are never sent to the
  model, and well-known secret formats are masked in what is sent (best effort).
- A privacy notice is shown before any code is sent to Gemini. Private repositories
  (or unknown visibility) need confirmation, or `--allow-private` without a terminal.

### Honest results
- The verdict is computed in code, not by the model, and is labelled advisory.
  A failed or incomplete review can never get APPROVE: new verdicts `INCOMPLETE`
  and `REVIEW FAILED`.
- Every review reports its coverage: failed batches, files with no diff, oversized
  files, files over `--max-files`, excluded files and findings that couldn't be placed.
- New exit code `3` for incomplete or failed reviews, so CI never sees a clean exit
  when part of the change wasn't reviewed.
- A failed review is never posted.

### Posting
- Each posted comment carries a hidden marker tied to the platform, repository,
  PR/MR number and head commit. Re-running on the same commit posts nothing; a run
  that stopped halfway posts only what's missing. Only markers written by the
  token's own account count.
- The head commit is checked again right before posting; if the PR changed, nothing
  is posted.
- Findings on the same line are collapsed to one comment.

### Reliability
- Pin the Gemini API to `v1beta`. google-genai 3.x switched its default to `v1`,
  where the default `gemini-flash-latest` alias returns 404, so fresh installs
  failed on every request. A 404 (unknown model) now stops the run with a clear
  message instead of being reported as a failed review.
- Findings must name a reviewed file exactly (or one unambiguous path suffix) and an
  exact diff line. Near misses are listed in the summary instead of being moved onto
  possibly unrelated code (previously remapped up to ±3 lines).
- Every request is hard-bounded at 60,000 characters including prompt overhead;
  full-file context is dropped first, and a file that still doesn't fit is reported
  as too large.
- GitHub files with no patch are no longer silently treated as binary: likely-binary
  extensions are excluded, other files mark the review incomplete.
- Retries cover HTTP 500 as well as 429 and 503; token usage and actual API
  attempts are recorded. Invalid-key and permission errors still stop the run.
- `--max-files` must be at least 1.

### Testing and evaluation
- 127 offline tests (up from 19) with faked Gemini, GitHub and GitLab: trusted
  hosts, prompt boundaries, failures and retries, input bounds, coverage and
  verdicts, duplicate-free posting, partial retries, stale heads and CLI exit codes.
- GitHub Actions runs the offline tests on Python 3.11 to 3.13 with read-only
  permissions and no secrets.
- `evals/`: a 15-case synthetic benchmark with labelled expected findings and a
  runner that writes precision, recall, false positives, injection results, tokens
  and latency. Live runs need a Gemini key and are run locally.
