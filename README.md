# mr-review — AI Merge Request / Pull Request Review Agent

Reviews GitLab **merge requests** and GitHub **pull requests** with Google Gemini
(free tier — costs nothing), shows findings in your terminal, and can post
**inline comments on the exact diff lines** plus a summary verdict.

- Auto-detects platform from the URL (github.com, gitlab.com, self-hosted GitLab)
- **Dry-run by default** — nothing is posted unless you pass `--post` and confirm
- Focuses on real bugs, security, and logic errors — no style nitpicks
- Free-tier aware: batches files, throttles requests, retries on rate limits

## Install

```bash
git clone https://github.com/baranidiva/mr-review.git
cd mr-review
python -m venv .venv
# Windows: .venv\Scripts\activate   |   Linux/macOS: source .venv/bin/activate
pip install -e .
cp .env.example .env    # then fill in your keys (see below)
```

After activating the venv, the `mr-review` command is available in that terminal.
(Alternative: `uv tool install .` installs it globally without venv juggling.)

## Get your (free) tokens

| Key | Where | Notes |
|---|---|---|
| `GOOGLE_API_KEY` | https://aistudio.google.com/apikey | Free, no card needed |
| `GITHUB_TOKEN` | GitHub → Settings → Developer settings → Fine-grained tokens | Permissions: **Pull requests: Read and write**, **Contents: Read-only**. Only needed for posting / private repos |
| `GITLAB_TOKEN` | `<your-gitlab>/-/user_settings/personal_access_tokens` | Scope: **api**. Only needed for posting / private projects |

Public repos can be *reviewed* (dry run) with just the `GOOGLE_API_KEY`.

## Usage

```powershell
# Dry run (default): review and show findings, post nothing
mr-review https://github.com/owner/repo/pull/123
mr-review https://gitlab.com/group/project/-/merge_requests/45
mr-review https://gitlab.mycompany.com/team/app/-/merge_requests/45   # self-hosted works too

# Actually post inline comments + summary (asks for confirmation first)
mr-review <url> --post

# Post without the confirmation prompt (e.g. from a script)
mr-review <url> --post --yes

# Only post findings that are warnings or worse (default), or loosen it:
mr-review <url> --post --severity-threshold suggestion

# Bigger/smaller model, file cap
mr-review <url> --model gemini-pro-latest --max-files 10
```

Exit codes: `0` = clean, `1` = findings at/above threshold, `2` = error.

## How it works

1. Fetches the MR/PR diff and metadata (`python-gitlab` / `PyGithub`)
2. Annotates every diff line with its new-file line number and sends batches to
   Gemini with a strict JSON schema (`gemini-flash-latest` by default)
3. **Validates every finding's line against the actual diff hunks** — findings
   that don't land on a commentable line are remapped (±3 lines) or folded into
   the summary, so posting never fails with GitLab 400 / GitHub 422 errors
4. GitLab: one discussion per finding via the position API (`diff_refs` SHAs).
   GitHub: one atomic review carrying all comments (single notification)
5. A summary comment with a verdict (`APPROVE` / `APPROVE WITH COMMENTS` /
   `NEEDS WORK`) is always posted alongside

## Free-tier quota notes

The free tier allows roughly 10 requests/minute and a daily cap for flash-class models.
mr-review batches small files together (a typical MR = 1–3 requests), spaces
requests to stay under the per-minute limit, and backs off automatically on 429.
Very large MRs are capped at `--max-files` (default 20, largest changes first)
with skipped files listed in the summary.

## Verifying your setup

1. `mr-review https://github.com/psf/requests/pull/<any-open-pr>` — should print
   a findings table without posting anything (needs only GOOGLE_API_KEY).
2. Create a throwaway repo + PR/MR with a deliberate bug, run with `--post`,
   and check the web UI: inline comments should sit on the correct lines of the
   Changes tab, with the summary comment below.
3. Push a new commit to the branch and re-run — SHAs are re-fetched fresh each run.

## Development

```powershell
pip install -e ".[dev]"
pytest
```

## License

MIT — see [LICENSE](LICENSE).
