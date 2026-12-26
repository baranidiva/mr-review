# mr-review

**An AI reviewer for GitHub pull requests and GitLab merge requests.** Point it at a
PR/MR URL and it uses Google Gemini to look for real bugs and security problems, shows
the findings in your terminal, and can post them as inline comments on the exact diff
lines, with a summary verdict.

- One command, any PR/MR URL: github.com, gitlab.com or self-hosted GitLab
- **Dry run by default**: nothing is posted unless you pass `--post` and confirm
- Looks for bugs, security holes and error-handling gaps, and skips style nitpicks
- Every comment is checked against the real diff before posting, so it lands on the right line
- Runs on Gemini's free tier: batches files, throttles requests, retries on rate limits

## Demo

A real run on a small test PR that adds two helper methods
(`mr-review <pr-url> --post`, `gemini-flash-latest`, July 2026).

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

The terminal shows the same findings as a table and one panel per finding, plus the
number of Gemini requests used (this run needed two: one review batch and one summary).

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
| `GITLAB_URL` | Optional | Only if your MR URLs don't include the GitLab host |

Public repos can be reviewed in a dry run with just `GOOGLE_API_KEY`. If a key is
missing, the error message says where to get it.

## Usage

```bash
# Dry run (default): review and show findings, post nothing
mr-review https://github.com/owner/repo/pull/123
mr-review https://gitlab.com/group/project/-/merge_requests/45
mr-review https://gitlab.mycompany.com/team/app/-/merge_requests/45   # self-hosted works too

# Post inline comments + summary (asks for confirmation first)
mr-review <url> --post

# Post without the confirmation prompt (e.g. from a script)
mr-review <url> --post --yes

# Post suggestions too, not just warnings and criticals (the default)
mr-review <url> --post --severity-threshold suggestion

# Another model, or a different file cap
mr-review <url> --model gemini-pro-latest --max-files 10
```

| Option | Default | What it does |
|---|---|---|
| `--post` | off | Publish comments to the PR/MR |
| `--yes`, `-y` | off | Skip the confirmation prompt before posting |
| `--severity-threshold` | `warning` | Lowest severity posted inline: `critical`, `warning`, `suggestion`, `nitpick`. A dry run always shows everything |
| `--model` | `gemini-flash-latest` | Gemini model to use |
| `--max-files` | `20` | Most files sent to the model; the largest changes go first and the rest are listed as skipped |

Exit codes: `0` = no findings at or above the threshold, `1` = findings at or above
the threshold, `2` = error.

## How it works

1. **Fetch.** Detects GitHub or GitLab from the URL, then fetches the PR/MR metadata and
   per-file diffs (`PyGithub` / `python-gitlab`). Binary, deleted, lock and minified
   files are skipped.
2. **Annotate.** Prints the new-file line number at the start of every diff line,
   because models copy a printed number reliably but miscount hunk offsets. Files up to
   400 lines also get their full content as context.
3. **Review.** Packs files into batches of about 60,000 characters and sends each to
   Gemini with a strict JSON schema (severity, category, line, title, explanation,
   suggested fix). The prompt asks for at most 5 findings per file and no style comments.
4. **Validate.** Checks each finding's file and line against the real diff hunks. A line
   that is off by up to 3 is moved to the nearest commentable line; anything else goes
   into the summary instead. That keeps posting from failing with GitHub 422 or
   GitLab 400 errors.
5. **Summarise.** A second call writes the summary with a verdict (`APPROVE`,
   `APPROVE WITH COMMENTS` or `NEEDS WORK`). If the quota has run out, a summary is
   built locally from the findings instead.
6. **Post** (only with `--post`). GitHub: one review carrying all inline comments, so
   reviewers get a single notification; if GitHub rejects it, everything falls back to
   one summary comment. GitLab: one discussion per finding via the position API, plus
   a summary note. Findings that can't be placed inline are added to the summary, never
   dropped.

Code layout: `cli.py` (commands), `review_engine.py` (batching, throttling, Gemini
calls), `diff_utils.py` (diff parsing and line validation), `prompts.py`,
`platforms/` (GitHub and GitLab).

## Free-tier quota

The Gemini free tier allows roughly 10 requests a minute for Flash models, with a daily
cap. A typical PR/MR takes 2 to 4 requests (1 to 3 review batches plus the summary).
mr-review spaces requests to stay under the per-minute limit and backs off
automatically when Gemini answers 429 or 503. Very large changes are capped by
`--max-files`, and skipped files are listed in the summary.

## Limits

- **AI findings can be wrong.** Treat them as a second pair of eyes, not a merge gate.
  It can miss problems and can flag code that is fine.
- **Gemini only.** No other model providers yet.
- **Re-running with `--post` posts again.** It doesn't look for or update its earlier
  comments.
- **Large files get less context.** Files over 400 lines are reviewed from the diff
  alone.
- **No ready-made CI integration.** The exit codes make it scriptable, but there's no
  GitHub Action or GitLab CI template in this repo.
- **Not on PyPI.** Install from source as shown above.
- **Privacy.** Your diff and file contents are sent to Google. On the free tier,
  Google's terms may let it use that data to improve its products, so check those terms
  before reviewing code you can't share, or use a paid key.

## Development

```bash
pip install -e ".[dev]"
pytest
```

Tests cover diff parsing, finding validation and URL detection. To check posting end
to end, open a throwaway PR/MR with a deliberate bug, run with `--post`, and check that
the inline comments sit on the right lines of the Changes tab. Push a new commit and
re-run: commit SHAs are fetched fresh on every run.

## License

MIT, see [LICENSE](LICENSE).
