from __future__ import annotations

from rich.console import Console
from rich.table import Table

from .models import Analysis, CleanupResult, Software


def human_bytes(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if amount < 1024 or unit == "TB":
            return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TB"


def software_table(items: list[Software]) -> Table:
    table = Table(title="Installed software")
    table.add_column("#", justify="right", style="cyan")
    table.add_column("Software")
    table.add_column("Source", style="dim")
    table.add_column("Running")
    for index, item in enumerate(items, 1):
        table.add_row(str(index), item.name, item.source_label, "Yes" if item.running else "No")
    return table


def show_preview(console: Console, analysis: Analysis, limit: int | None = 10) -> None:
    console.print(f"\n[bold]Software:[/] {analysis.software.name}")
    console.print(f"[bold]Source:[/] {analysis.software.source_label}")
    console.print(f"[bold]Running:[/] {'Yes' if analysis.running_pids else 'No'}")
    console.print(f"[bold]Estimated:[/] {analysis.file_count} files, {analysis.directory_count} folders, {human_bytes(analysis.total_bytes)}")
    if analysis.permission_limited_paths:
        console.print(
            f"[yellow]Permission notice:[/] {len(analysis.permission_limited_paths)} path(s) may require administrator access. "
            "CleanApp will continue safely and report anything it cannot remove."
        )
    console.print("\n[bold]Will delete:[/]")
    visible = analysis.paths if limit is None else analysis.paths[:limit]
    if not visible:
        console.print("[dim]No matching files found.[/]")
    for index, path in enumerate(visible, 1):
        console.print(f"{index}. {path}")
    if limit is not None and len(analysis.paths) > limit:
        console.print(f"\n[dim]... {len(analysis.paths) - limit} more (type 'all' to view all)[/]")


def show_result(console: Console, result: CleanupResult) -> None:
    console.rule()
    state = "Dry run completed" if result.dry_run else ("removed successfully" if not result.failures else "completed with warnings")
    console.print(f"[bold]{result.name} {state}[/]")
    if result.dry_run:
        console.print("No process, package, or file was changed.")
    else:
        console.print(f"\nDeleted:\n✓ {result.deleted_files} files\n✓ {result.deleted_directories} folders\n✓ {human_bytes(result.released_bytes)} released")
        console.print(f"✓ {result.stopped_processes} processes stopped")
    if result.remaining_paths:
        console.print(f"\nRemaining: {len(result.remaining_paths)} paths, {len(result.remaining_processes)} running processes")
    elif result.remaining_processes:
        console.print(f"\nRemaining: no paths, {len(result.remaining_processes)} running processes")
    else:
        console.print("\nRemaining: no paths, no running process")
    if result.failures:
        console.print("\n[yellow]Failures:[/]")
        for failure in result.failures:
            console.print(f"- {failure}")
        if any("permission denied" in failure.casefold() or "operation not permitted" in failure.casefold()
               for failure in result.failures):
            console.print(
                "\n[yellow]Permission guidance:[/] Review the remaining paths and grant the terminal appropriate "
                "macOS access before retrying. Do not run an unreviewed cleanup as root."
            )
    console.print(f"\nDuration: {result.duration_seconds:.2f} sec")
    console.rule()
