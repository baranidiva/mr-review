"""Rich terminal rendering of review results."""

from __future__ import annotations

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table

from .models import MRInfo, ReviewStatus, Severity, Verdict
from .review_engine import ReviewRun

SEVERITY_STYLE = {
    Severity.critical: "bold red",
    Severity.warning: "yellow",
    Severity.suggestion: "cyan",
    Severity.nitpick: "dim",
}

console = Console()


def show_banner(platform_name: str, project: str, mr: MRInfo) -> None:
    console.print(
        Panel(
            f"[bold]{mr.title}[/bold]\n"
            f"{platform_name} · {project}\n"
            f"[dim]{mr.source_branch} → {mr.target_branch} · {len(mr.files)} changed file(s)[/dim]",
            title="mr-review",
            border_style="blue",
        )
    )


def show_findings(run: ReviewRun) -> None:
    if not run.findings:
        if run.status == ReviewStatus.complete and not run.unplaced:
            console.print("[green]✔ No issues found.[/green]")
        elif run.status == ReviewStatus.failed:
            console.print("[bold red]✘ The review failed, so there are no results.[/bold red]")
        else:
            console.print("[yellow]No inline findings in the files that were reviewed.[/yellow]")
    else:
        table = Table(title=f"Findings ({len(run.findings)})", show_lines=False)
        table.add_column("Severity")
        table.add_column("Location", overflow="fold")
        table.add_column("Title", overflow="fold")
        for f in sorted(run.findings, key=lambda f: (f.severity != Severity.critical, f.path, f.line)):
            style = SEVERITY_STYLE[f.severity]
            table.add_row(f"[{style}]{f.severity.value}[/{style}]", f"{f.path}:{f.line}", f.title)
        console.print(table)

        for f in run.findings:
            style = SEVERITY_STYLE[f.severity]
            body: list = [Markdown(f.body)]
            if f.suggested_fix:
                body.append(Syntax(f.suggested_fix, "python", background_color="default"))
            console.print(
                Panel(
                    _panel_group(body),
                    title=f"[{style}]{f.severity.value}[/{style}] {f.path}:{f.line} — {f.title}",
                    border_style=style.replace("bold ", ""),
                )
            )

    if run.unplaced:
        console.print(
            f"[dim]{len(run.unplaced)} finding(s) referenced lines outside the diff; "
            "they are listed in the summary instead of inline.[/dim]"
        )
    if run.discarded:
        console.print(
            f"[dim]{len(run.discarded)} finding(s) named files that weren't in the review "
            "and were discarded.[/dim]"
        )


def show_status(run: ReviewRun, verdict: Verdict) -> None:
    style = {
        ReviewStatus.complete: "green",
        ReviewStatus.incomplete: "yellow",
        ReviewStatus.failed: "bold red",
    }[run.status]
    console.print(
        f"[{style}]Coverage: {run.status.value}[/{style}] · advisory verdict: [bold]{verdict.value}[/bold]"
    )
    for label, paths in (
        ("review failed", run.failed_files),
        ("no diff available", run.missing_patch_files),
        ("too large to send", run.oversized_files),
        ("--max-files cap", run.skipped_files),
    ):
        if paths:
            console.print(
                f"[yellow]⚠ {len(paths)} file(s) not reviewed ({label}): "
                + ", ".join(paths[:5])
                + ("..." if len(paths) > 5 else "")
                + "[/yellow]"
            )


def show_privacy_notice(project: str, file_count: int, is_private: bool | None, model: str) -> None:
    visibility = "public" if is_private is False else "private or unknown-visibility"
    console.print(
        Panel(
            f"mr-review will send the diffs (and full content of files up to 400 lines) of "
            f"{file_count} file(s) from the {visibility} repository [bold]{project}[/bold] to "
            f"Google Gemini ({model}). A dry run still sends code; it only skips posting.\n"
            "On Gemini's free tier, Google's terms allow submitted content to be used to improve "
            "its products. Don't review code you aren't allowed to share. Well-known secret "
            "formats are masked first, but that is best effort.",
            title="Privacy",
            border_style="yellow",
        )
    )


def _panel_group(items: list):
    from rich.console import Group

    return Group(*items)


def show_summary(summary_md: str) -> None:
    console.print(Panel(Markdown(summary_md), title="Review summary", border_style="green"))


def dry_run_footer(postable: int, threshold: str) -> None:
    console.print(
        f"\n[dim]Dry run — nothing was posted. Re-run with [bold]--post[/bold] to publish "
        f"{postable} finding(s) (severity ≥ {threshold}) + the summary.[/dim]"
    )
