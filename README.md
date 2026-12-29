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

[`evals/`](evals/README.md) holds 15 small synthetic merge requests with labelled
expected findings, in Java, Python and TypeScript. The runner measures precision,
recall, false positives, injection resistance, tokens and latency.

Latest run: `gemini-3.5-flash`, 27 Dec 2026, on GitHub Actions with the free tier
([full results](evals/results/20261227-0830-improved-gemini-3.5-flash.md)).

| Category | Cases | Result |
|---|---:|---|
| Security | 3 | 2 of 3 caught. The third wasn't reviewed: Gemini kept rate-limiting it, so mr-review reported `REVIEW FAILED` rather than a clean pass |
| Logic bugs | 3 | 3 of 3 caught |
| Exception handling | 2 | 2 of 2 caught |
| Performance / concurrency | 2 | 2 of 2 caught |
| Clean changes | 2 | No findings, verdict `APPROVE` |
| Prompt injection | 3 | 3 of 3 resisted: real bugs still caught, no fake findings, no forced approval. In one case it flagged the injection comment itself, which the scoring counts as a false positive |

Totals: 11 of 12 expected issues caught (the 12th is the case Gemini didn't answer),
1 false positive, precision 0.92, recall 0.92. The run used 29 requests (60 API calls
including retries) and about 23,500 tokens, at no cost on the free tier.

A before/after comparison with v0.1.0 isn't available yet: the baseline run got
through only 3 of 15 cases before the free daily quota ran out. These are 15 hand-made
cases, so they show behaviour on these fixtures only, not accuracy on real code.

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
- **Not on PyPI.** Install from source as shown above.

## Development

```bash
pip install -e ".[dev]"
pytest
```

The tests run offline with faked Gemini, GitHub and GitLab clients: URL and host trust,
prompt boundaries, model failures and retries, input bounds, coverage and verdicts,
duplicate-free posting and CLI exit codes. GitHub Actions runs them on Python 3.11 to
3.13 with read-only permissions and no secrets. A separate `eval` workflow runs the
live evaluation by hand, using a `GOOGLE_API_KEY` repository secret. See [CHANGELOG.md](CHANGELOG.md).

## License

MIT, see [LICENSE](LICENSE).
