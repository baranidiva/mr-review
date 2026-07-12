"""Rich terminal rendering of review results."""

from __future__ import annotations

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table

from .models import Finding, MRInfo, Severity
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
        console.print("[green]✔ No issues found.[/green]")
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

    if run.dropped:
        console.print(
            f"[dim]{len(run.dropped)} finding(s) referenced lines outside the diff and were "
            "demoted to the summary.[/dim]"
        )
    if run.skipped_files:
        console.print(
            f"[yellow]⚠ {len(run.skipped_files)} file(s) skipped (--max-files cap): "
            + ", ".join(run.skipped_files[:5])
            + ("..." if len(run.skipped_files) > 5 else "")
            + "[/yellow]"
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
