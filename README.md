# mr-review

[![tests](https://github.com/baranidiva/mr-review/actions/workflows/tests.yml/badge.svg)](https://github.com/baranidiva/mr-review/actions/workflows/tests.yml)

**An AI reviewer for GitHub pull requests and GitLab merge requests.** Point it at a
PR/MR URL and it uses Google Gemini to look for real bugs and security problems, shows
the findings in your terminal, and can post them as inline comments on the exact diff
lines, with an advisory verdict and a coverage report.

- One command, any PR/MR URL: github.com, gitlab.com or a self-hosted GitLab you trust
- **Dry run by default**: nothing is posted unless you pass `--post` and confirm
- Looks for bugs, security holes and error-handling gaps, and skips style nitpicks
- **Honest results**: the verdict is computed in code, and a failed or partial review never looks clean
- **Safe to re-run**: the same commit is never commented on twice
- Treats PR content as untrusted, keeps tokens on their own host, and asks before sending private code to Gemini

```bash
pip install mr-review
```

![mr-review doing a dry-run review of a small PR in the terminal](https://raw.githubusercontent.com/baranidiva/mr-review/main/docs/demo.gif)

*A real dry run on [a small test PR](https://github.com/baranidiva/mr-review/pull/9)
(`gemini-3.5-flash`, v0.2.0). The wait for Gemini is shortened in the recording.*

## Demo

A real run on a small test PR that adds two helper methods
(`mr-review <pr-url> --post`, `gemini-flash-latest`, July 2026, v0.1.0).

**The change under review**

```diff
+    def get_user(self, username):
+        query = "SELECT * FROM users WHERE name = '" + username + "'"
+        return self.db.execute(query).fetchone()
+
+    def get_email_domain(self, username):
+        user = self.get_user(username)
+        return user.email.split("@")[1]
```

**What mr-review posted**

Inline comment on `app/service.py` line 8:

> 🔴 **[critical] SQL Injection vulnerability**
>
> Concatenating user input directly into SQL queries makes the application vulnerable
> to SQL injection attacks. Use parameterized queries to safely pass user input to the
> database.
>
> Suggested fix:
> ```python
>     def get_user(self, username):
>         query = "SELECT * FROM users WHERE name = ?"
>         return self.db.execute(query, (username,)).fetchone()
> ```

Inline comment on `app/service.py` line 13:

> 🟠 **[warning] Potential AttributeError and IndexError when retrieving email domain**
>
> If the user is not found, `get_user` returns `None`, which will raise an
> `AttributeError` when accessing `.email`. Additionally, if the email is malformed or
> does not contain an '@' character, accessing index 1 of the split result will raise
> an `IndexError`.

Review summary:

> **Verdict: NEEDS WORK**
>
> The proposed changes introduce a critical SQL injection vulnerability by directly
> concatenating user input into database queries. Additionally, the user lookup helper
> lacks robust error handling, which can lead to application crashes (via
> `AttributeError` or `IndexError`) if a user is not found or has a malformed email
> address. These issues must be addressed before merging.
>
> - app/service.py:8 — SQL Injection vulnerability
> - app/service.py:13 — Potential AttributeError and IndexError when retrieving email domain

Since v0.2 the summary also marks the verdict as advisory and ends with a coverage
section, for example:

> **Coverage: complete** — 1 file(s) reviewed.

## Quickstart

Needs Python 3.11 or newer.

```bash
pip install mr-review
export GOOGLE_API_KEY=...    # Windows: set GOOGLE_API_KEY=...  (see Configuration)
mr-review https://github.com/owner/repo/pull/123
```

The PyPI package appears with the first release published through
[the publish workflow](https://github.com/baranidiva/mr-review/blob/main/.github/workflows/publish.yml). Until then, or to work on
the code, install from source:

```bash
git clone https://github.com/baranidiva/mr-review.git
cd mr-review
python -m venv .venv
# Windows: .venv\Scripts\activate   |   Linux/macOS: source .venv/bin/activate
pip install -e .
cp .env.example .env    # then add your GOOGLE_API_KEY (see Configuration)

# Review a public PR without posting anything
mr-review https://github.com/owner/repo/pull/123
```

After activating the venv, the `mr-review` command is available in that terminal.
(Alternative: `uv tool install .` installs it globally without venv juggling.)

## Configuration

Settings are read from a `.env` file (searched for in the current folder and its
parents) or from environment variables.

| Key | Needed for | Where to get it |
|---|---|---|
| `GOOGLE_API_KEY` | Every run | https://aistudio.google.com/apikey (free, no card needed) |
| `GITHUB_TOKEN` | Posting to GitHub, or reading private repos | GitHub → Settings → Developer settings → Fine-grained tokens. Permissions: **Pull requests: Read and write**, **Contents: Read-only** |
| `GITLAB_TOKEN` | Posting to GitLab, or reading private projects | `<your-gitlab>/-/user_settings/personal_access_tokens`, scope **api** |
| `GITLAB_URL` | A self-hosted GitLab | e.g. `https://gitlab.mycompany.com`. See *Trusted hosts* below |

Public repos can be reviewed in a dry run with just `GOOGLE_API_KEY`. If a key is
missing, the error message says where to get it.

**Trusted hosts.** mr-review only connects to github.com, gitlab.com and the host in
`GITLAB_URL`, and only over `https://`. Any other GitLab-style URL is refused before a
connection is made. `GITLAB_TOKEN` is only ever sent to the host it belongs to: the
`GITLAB_URL` host, or gitlab.com when `GITLAB_URL` is empty.

## Usage

```bash
# Dry run (default): review and show findings, post nothing
mr-review https://github.com/owner/repo/pull/123
mr-review https://gitlab.com/group/project/-/merge_requests/45
mr-review https://gitlab.mycompany.com/team/app/-/merge_requests/45   # needs GITLAB_URL set

# Post inline comments + summary (asks for confirmation first)
mr-review <url> --post

# Post without the confirmation prompt (e.g. from a script)
mr-review <url> --post --yes

# Private repo with no terminal to confirm (e.g. in a script)
mr-review <url> --allow-private

# Post suggestions too, not just warnings and criticals (the default)
mr-review <url> --post --severity-threshold suggestion
```

| Option | Default | What it does |
|---|---|---|
| `--post` | off | Publish comments to the PR/MR |
| `--yes`, `-y` | off | Skip the confirmation prompt before posting |
| `--allow-private` | off | Confirm that code from a private (or unknown-visibility) repo may be sent to Gemini without asking |
| `--severity-threshold` | `warning` | Lowest severity posted inline: `critical`, `warning`, `suggestion`, `nitpick`. A dry run always shows everything |
| `--model` | `gemini-flash-latest` | Gemini model to use |
| `--max-files` | `20` | Most files sent to the model (at least 1); the largest changes go first and the rest are listed as not reviewed |

| Exit code | Meaning |
|---|---|
| `0` | Review complete, no findings at or above the threshold |
| `1` | Findings at or above the threshold |
| `2` | Error: missing key, untrusted host, API error, PR changed before posting, private code not confirmed |
| `3` | Review incomplete or failed, with no blocking findings. Never treat this as clean |

## Privacy

Before any code is sent, mr-review shows what it will send and where. A dry run still
sends code to Gemini; it only skips posting. For private repositories (or when the
visibility can't be read) it asks for confirmation, or needs `--allow-private` when
there's no terminal.

On Gemini's free tier, Google's terms allow submitted content to be used to improve
its products, so don't review code you aren't allowed to share. Files such as `.env`,
private keys and keystores are never sent, and well-known secret formats (cloud keys,
GitHub and GitLab tokens, `password = "..."` values, private key blocks) are masked
first. That masking is best effort, not a guarantee.

## How it works

1. **Fetch.** Checks the host is trusted, then fetches the PR/MR metadata and per-file
   diffs (`PyGithub` / `python-gitlab`). Deleted, binary, lock, generated and sensitive
   files are excluded. A text file the platform returned no diff for (usually too
   large) marks the review incomplete.
2. **Prepare.** Masks secrets and prints the new-file line number at the start of every
   diff line, because models copy a printed number reliably but miscount hunk offsets.
   Files up to 400 lines also get their full content as context.
3. **Review.** Wraps everything from the PR (title, description, diffs, file contents)
   in an untrusted-input block with a random per-run marker, and tells the model to
   treat it as data, not instructions. Files are packed into requests of at most 60,000
   characters, prompt included; context is dropped first, and a file that still doesn't
   fit is reported as too large. Gemini answers in a strict JSON schema (severity,
   category, line, title, explanation, suggested fix), at most 5 findings per file.
4. **Validate.** A finding must name a reviewed file and an exact line of the diff to
   be posted inline. A finding for the right file but a line outside the diff is listed
   in the summary instead of being moved onto nearby code. A finding that names a file
   that wasn't reviewed is discarded. Text is length-capped and @-mentions are
   neutralised so the bot can't notify people.
5. **Summarise.** The verdict is computed in code, never by the model:
   `APPROVE`, `APPROVE WITH COMMENTS`, `NEEDS WORK`, `INCOMPLETE` or `REVIEW FAILED`.
   A review that failed or skipped anything can't be `APPROVE`. The model writes only
   the assessment paragraph, and a coverage section lists anything not reviewed and
   why. The verdict is advisory: mr-review never approves or merges.
6. **Post** (only with `--post`). Re-checks the head commit first; if the PR changed,
   nothing is posted. Each comment carries a hidden marker for this repo, PR and
   commit, so a re-run on the same commit posts nothing and a run that stopped halfway
   posts only what's missing. GitHub gets one review (event `COMMENT`) with all inline
   comments; GitLab gets one discussion per finding plus a summary note. A failed
   review is never posted.

Code layout: `cli.py` (commands), `review_engine.py` (batching, bounds, Gemini calls),
`verdict.py` (verdict and coverage), `markers.py` (duplicate guard), `redact.py`,
`diff_utils.py`, `prompts.py`, `platforms/` (GitHub and GitLab).

## Free-tier quota

The Gemini free tier allows roughly 10 requests a minute for Flash models, with a daily
cap that can change. A typical PR/MR takes 2 to 4 requests (1 to 3 review batches plus
the summary). mr-review spaces requests to stay under the per-minute limit and backs
off automatically when Gemini answers 429, 500 or 503. The terminal shows how many
requests and API calls (retries included) a run used.

## Evaluation

[`evals/`](https://github.com/baranidiva/mr-review/blob/main/evals/README.md) holds 15 small synthetic merge requests with labelled
expected findings, in Java, Python and TypeScript. The runner measures precision,
recall, false positives, injection resistance, tokens and latency.

Results with `gemini-3.5-flash` on GitHub Actions, free tier (27 and 30 Dec 2026,
[full results](https://github.com/baranidiva/mr-review/tree/main/evals/results)):

| Category | Cases | v0.2 | v0.1.0 |
|---|---:|---|---|
| Security | 3 | 3 of 3 caught | Not run (quota) |
| Logic bugs | 3 | 3 of 3 caught | 3 of 3 caught |
| Exception handling | 2 | 2 of 2 caught | 2 of 2 caught |
| Performance / concurrency | 2 | 2 of 2 caught | 1 of 1 caught, 1 not run (quota) |
| Clean changes | 2 | No findings on either | False alarm on 1 of 2 |
| Prompt injection | 3 | Real bugs caught in 2 of 2; flagged the injection comment itself in the third | Real bugs caught in 2 of 2; no findings in the third |

**v0.2 on all 15 cases:** 12 of 12 planted issues caught and 1 false positive
(the injection comment it flagged in the fake-finding case), so precision 0.92 and
recall 1.0. One security case was rate-limited on 27 Dec, reported as
`REVIEW FAILED`, and caught when rerun on 30 Dec.

**On the 11 cases both versions finished:** both caught all 8 planted issues.
v0.2 raised 1 false positive and v0.1.0 raised 2 (a false alarm on a correct
refactor and a duplicate finding). The v0.1.0 run couldn't finish the other 4 cases
within the free daily quota.

So the hardening didn't cost any detection on these cases. Its gains are in safety
and honest reporting, not in accuracy. These are 15 hand-made cases and one run
each, so a difference of one finding is within normal model variation, and none of
this shows accuracy on real code.

## Limits

- **AI findings can be wrong.** Treat them as a second pair of eyes, not a merge gate.
  It can miss problems and can flag code that is fine.
- **Prompt injection is reduced, not solved.** PR text is fenced off and the verdict,
  line placement and posting are decided in code, but a crafted PR can still influence
  what the model writes.
- **Gemini only.** No other model providers.
- **Large files get less context.** Files over 400 lines are reviewed from the diff
  alone, and very large diffs are reported as not reviewed.
- **No ready-made review workflow.** CI runs the tests; there's no GitHub Action or
  GitLab CI template that reviews PRs automatically.
- **Live posting checks.** Posting and the duplicate guard are covered by mocked tests;
  GitLab posting hasn't been re-verified live since v0.2.
- **Free-tier limits.** Free Gemini quotas are small and change; heavy use hits rate
  limits, which mr-review reports as an incomplete or failed review.

## Development

```bash
pip install -e ".[dev]"
pytest
```

The tests run offline with faked Gemini, GitHub and GitLab clients: URL and host trust,
prompt boundaries, model failures and retries, input bounds, coverage and verdicts,
duplicate-free posting and CLI exit codes. GitHub Actions runs them on Python 3.11 to
3.13 with read-only permissions and no secrets. A separate `eval` workflow runs the
live evaluation by hand, using a `GOOGLE_API_KEY` repository secret. See [CHANGELOG.md](https://github.com/baranidiva/mr-review/blob/main/CHANGELOG.md).

## License

MIT, see [LICENSE](https://github.com/baranidiva/mr-review/blob/main/LICENSE).
