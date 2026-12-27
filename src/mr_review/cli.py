"""mr-review CLI.

Exit codes:
  0  review complete, no findings at or above the threshold
  1  findings at or above the threshold
  2  error (bad config, untrusted host, API error, PR changed before posting, ...)
  3  review incomplete or failed and no blocking findings: never a clean exit
"""

from __future__ import annotations

import sys

import typer
from github import GithubException
from gitlab.exceptions import GitlabError
from google.genai import errors as genai_errors
from rich.status import Status

from . import diff_utils, output
from .config import ConfigError, load_settings
from .models import SEVERITY_ORDER, ReviewStatus, Severity
from .platforms import UrlDetectionError, create_platform
from .platforms.base import StaleHeadError
from .review_engine import DEFAULT_MODEL, ReviewEngine, is_reviewable
from .verdict import compute_verdict

EXIT_CLEAN = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2
EXIT_INCOMPLETE = 3

app = typer.Typer(add_completion=False, rich_markup_mode="rich", no_args_is_help=True)


@app.command()
def review(
    url: str = typer.Argument(..., help="GitHub PR or GitLab MR URL (https only)"),
    post: bool = typer.Option(False, "--post", help="Publish comments to the MR/PR (default: dry run)"),
    model: str = typer.Option(DEFAULT_MODEL, "--model", help="Gemini model to use"),
    max_files: int = typer.Option(20, "--max-files", min=1, help="Max files sent to the LLM"),
    severity_threshold: Severity = typer.Option(
        Severity.warning,
        "--severity-threshold",
        help="Minimum severity posted inline (dry run always shows everything)",
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt before posting"),
    allow_private: bool = typer.Option(
        False,
        "--allow-private",
        help="Confirm that code from a private repository may be sent to Gemini (needed without a terminal)",
    ),
):
    """AI-review a merge request / pull request and (optionally) post inline comments."""
    try:
        code = _run(url, post, model, max_files, severity_threshold, yes, allow_private)
    except (ConfigError, UrlDetectionError, StaleHeadError) as e:
        output.console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(EXIT_ERROR)
    except genai_errors.APIError as e:
        if getattr(e, "code", None) == 400 and "API key not valid" in str(e):
            output.console.print(
                "[red]Error:[/red] Your GOOGLE_API_KEY was rejected by Google. "
                "Get a fresh free key at https://aistudio.google.com/apikey and update .env."
            )
        elif getattr(e, "code", None) == 404:
            output.console.print(
                f"[red]Error:[/red] Gemini model {model!r} isn't available to this key. "
                "Try another, e.g. --model gemini-2.5-flash."
            )
        else:
            output.console.print(f"[red]Gemini API error:[/red] {getattr(e, 'message', e)}")
        raise typer.Exit(EXIT_ERROR)
    except GithubException as e:
        msg = e.data.get("message", str(e)) if isinstance(e.data, dict) else str(e)
        hint = " (check GITHUB_TOKEN permissions)" if e.status in (401, 403, 404) else ""
        output.console.print(f"[red]GitHub API error {e.status}:[/red] {msg}{hint}")
        raise typer.Exit(EXIT_ERROR)
    except GitlabError as e:
        output.console.print(
            f"[red]GitLab API error:[/red] {e} [dim](check GITLAB_TOKEN scope 'api' and project access)[/dim]"
        )
        raise typer.Exit(EXIT_ERROR)
    raise typer.Exit(code)


def _exit_code(run, postable: list) -> int:
    if postable:
        return EXIT_FINDINGS
    if run.status != ReviewStatus.complete:
        return EXIT_INCOMPLETE
    return EXIT_CLEAN


def _run(
    url: str, post: bool, model: str, max_files: int, threshold: Severity, yes: bool, allow_private: bool
) -> int:
    settings = load_settings()
    settings.require_google_api_key()

    with Status("Connecting...", console=output.console) as status:
        platform = create_platform(url, settings)
        status.update("Fetching MR/PR details...")
        mr = platform.fetch_mr()

    output.show_banner(platform.name, platform.target.project, mr)

    send_count = sum(1 for f in mr.files if is_reviewable(f))
    output.show_privacy_notice(platform.target.project, send_count, mr.is_private, model)
    if mr.is_private is not False and send_count and not allow_private:
        if not sys.stdin.isatty():
            output.console.print(
                "[red]Error:[/red] This repository is private (or its visibility is unknown). "
                "Re-run with --allow-private to confirm its code may be sent to Gemini."
            )
            return EXIT_ERROR
        if not typer.confirm("Send this private code to Google Gemini?"):
            output.console.print("[yellow]Aborted — nothing was sent.[/yellow]")
            return EXIT_ERROR

    engine = ReviewEngine(settings, model=model, status=lambda msg: output.console.print(f"[dim]{msg}[/dim]"))
    run = engine.review(mr, platform.fetch_file_content, max_files=max_files)
    summary_md = engine.summarize(mr, run)
    verdict = compute_verdict(run)

    output.show_findings(run)
    output.show_summary(summary_md)
    output.show_status(run, verdict)
    output.console.print(
        f"[dim]{run.requests_made} Gemini request(s), {run.attempts} API call(s) including retries.[/dim]"
    )

    postable = [f for f in run.all_findings if SEVERITY_ORDER[f.severity] <= SEVERITY_ORDER[threshold]]
    code = _exit_code(run, postable)

    if not post:
        output.dry_run_footer(len(postable), threshold.value)
        return code

    if run.status == ReviewStatus.failed:
        output.console.print("[red]The review failed, so nothing was posted.[/red]")
        return EXIT_INCOMPLETE

    inline_postable = [f for f in run.findings if f in postable]
    if not yes:
        confirmed = typer.confirm(
            f"Post {len(inline_postable)} inline comment(s) + summary to {platform.name}?"
        )
        if not confirmed:
            output.console.print("[yellow]Aborted — nothing posted.[/yellow]")
            return code

    commentable = {f.new_path: diff_utils.commentable_lines(f.patch) for f in mr.files if is_reviewable(f)}
    with Status("Posting review...", console=output.console):
        report = platform.publish(mr, inline_postable, summary_md, commentable)

    if report.already_reviewed:
        output.console.print(
            "[yellow]This commit was already reviewed by mr-review; nothing new was posted. "
            "Push a new commit to review again.[/yellow]"
        )
        return code

    output.console.print(
        f"[green]✔ Posted {report.inline_count} inline comment(s)"
        + (f", {report.fallback_count} folded into the summary" if report.fallback_count else "")
        + (f", {report.skipped_existing} already posted earlier" if report.skipped_existing else "")
        + ".[/green]"
    )
    return code


def main() -> None:  # pragma: no cover
    app()


if __name__ == "__main__":
    sys.exit(main())
