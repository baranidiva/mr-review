"""mr-review CLI."""

from __future__ import annotations

import sys

import typer
from github import GithubException
from gitlab.exceptions import GitlabError
from google.genai import errors as genai_errors
from rich.status import Status

from . import diff_utils, output
from .config import ConfigError, load_settings
from .models import SEVERITY_ORDER, Severity
from .platforms import UrlDetectionError, create_platform
from .review_engine import DEFAULT_MODEL, ReviewEngine, is_reviewable

app = typer.Typer(add_completion=False, rich_markup_mode="rich", no_args_is_help=True)


@app.command()
def review(
    url: str = typer.Argument(..., help="GitHub PR or GitLab MR URL"),
    post: bool = typer.Option(False, "--post", help="Publish comments to the MR/PR (default: dry run)"),
    model: str = typer.Option(DEFAULT_MODEL, "--model", help="Gemini model to use"),
    max_files: int = typer.Option(20, "--max-files", help="Max files sent to the LLM"),
    severity_threshold: Severity = typer.Option(
        Severity.warning,
        "--severity-threshold",
        help="Minimum severity posted inline (dry run always shows everything)",
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt before posting"),
):
    """AI-review a merge request / pull request and (optionally) post inline comments."""
    try:
        _run(url, post, model, max_files, severity_threshold, yes)
    except (ConfigError, UrlDetectionError) as e:
        output.console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(2)
    except genai_errors.APIError as e:
        if getattr(e, "code", None) == 400 and "API key not valid" in str(e):
            output.console.print(
                "[red]Error:[/red] Your GOOGLE_API_KEY was rejected by Google. "
                "Get a fresh free key at https://aistudio.google.com/apikey and update .env."
            )
        else:
            output.console.print(f"[red]Gemini API error:[/red] {getattr(e, 'message', e)}")
        raise typer.Exit(2)
    except GithubException as e:
        msg = e.data.get("message", str(e)) if isinstance(e.data, dict) else str(e)
        hint = " (check GITHUB_TOKEN permissions)" if e.status in (401, 403, 404) else ""
        output.console.print(f"[red]GitHub API error {e.status}:[/red] {msg}{hint}")
        raise typer.Exit(2)
    except GitlabError as e:
        output.console.print(
            f"[red]GitLab API error:[/red] {e} [dim](check GITLAB_TOKEN scope 'api' and project access)[/dim]"
        )
        raise typer.Exit(2)


def _run(url: str, post: bool, model: str, max_files: int, threshold: Severity, yes: bool) -> None:
    settings = load_settings()

    with Status("Connecting...", console=output.console) as status:
        platform = create_platform(url, settings)
        status.update("Fetching MR/PR details...")
        mr = platform.fetch_mr()

    output.show_banner(platform.name, platform.target.project, mr)

    engine = ReviewEngine(settings, model=model, status=lambda msg: output.console.print(f"[dim]{msg}[/dim]"))
    run = engine.review(mr, platform.fetch_file_content, max_files=max_files)
    summary_md = engine.summarize(mr, run)

    output.show_findings(run)
    output.show_summary(summary_md)
    output.console.print(f"[dim]{run.requests_made} Gemini request(s) used.[/dim]")

    postable = [f for f in run.findings if SEVERITY_ORDER[f.severity] <= SEVERITY_ORDER[threshold]]

    if not post:
        output.dry_run_footer(len(postable), threshold.value)
        raise typer.Exit(1 if postable else 0)

    if not yes:
        confirmed = typer.confirm(
            f"Post {len(postable)} inline comment(s) + summary to {platform.name}?"
        )
        if not confirmed:
            output.console.print("[yellow]Aborted — nothing posted.[/yellow]")
            raise typer.Exit(1 if postable else 0)

    commentable = {
        f.new_path: diff_utils.commentable_lines(f.patch) for f in mr.files if is_reviewable(f)
    }
    with Status("Posting review...", console=output.console):
        report = platform.post_inline_comments(mr, postable, summary_md, commentable)

    output.console.print(
        f"[green]✔ Posted {report.inline_count} inline comment(s)"
        + (f", {report.fallback_count} folded into the summary" if report.fallback_count else "")
        + ".[/green]"
    )
    raise typer.Exit(1 if postable else 0)


def main() -> None:  # pragma: no cover
    app()


if __name__ == "__main__":
    sys.exit(main())
