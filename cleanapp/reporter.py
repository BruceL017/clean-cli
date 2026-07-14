from __future__ import annotations

import os
from pathlib import Path
import stat

from rich.console import Console
from rich.table import Table

from .analyzer import permission_limited
from .models import Analysis, CleanupResult, ResidualCandidate, ResidualScan, Software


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


def _raise_walk_error(error: OSError) -> None:
    raise error


def _measure_candidate(path: Path) -> tuple[int, int, int]:
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode) or stat.S_ISREG(metadata.st_mode):
        return 1, 0, metadata.st_size
    if not stat.S_ISDIR(metadata.st_mode):
        return 0, 0, 0

    files = total = 0
    directories = 1
    for root, dirs, names in os.walk(path, followlinks=False, onerror=_raise_walk_error):
        directories += len(dirs)
        for name in dirs:
            Path(root, name).lstat()
        for name in names:
            files += 1
            total += Path(root, name).lstat().st_size
    return files, directories, total


def _show_candidates(console: Console, candidates: list[ResidualCandidate]) -> None:
    if not candidates:
        console.print("[dim]None[/]")
        return
    for candidate in candidates:
        try:
            files, directories, size = _measure_candidate(candidate.path)
            measurement = f"{human_bytes(size)}, {files} files, {directories} folders"
        except OSError:
            measurement = "unknown size, unknown file/folder counts"
        scope = "[admin]" if candidate.system_level else "[user]"
        permission = "limited" if permission_limited([candidate.path]) else "available"
        console.print(
            f"- {scope} {measurement}, permission: {permission} — {candidate.path}",
            markup=False,
        )
        console.print(f"  Evidence: {candidate.evidence}", markup=False)


def show_residual_scan(console: Console, scan: ResidualScan, heading: str) -> None:
    console.print(f"\n[bold]{heading}[/]")
    console.print("\n[bold]Confirmed deletable:[/]")
    _show_candidates(console, scan.confirmed)
    console.print("\n[bold]Review only (will NOT be deleted by Y):[/]")
    _show_candidates(console, scan.review_only)
    console.print("\n[bold]Unverified:[/]")
    if not scan.inaccessible_roots:
        console.print("[dim]None[/]")
    for root in scan.inaccessible_roots:
        console.print(f"- {root} — permission denied or unreadable", markup=False)


def _show_paths(console: Console, paths: list[Path]) -> None:
    if not paths:
        console.print("[dim]None[/]")
        return
    for path in paths:
        console.print(f"- {path}", markup=False)


def _show_failures(console: Console, failures: list[str]) -> None:
    if not failures:
        console.print("[dim]None[/]")
        return
    for failure in failures:
        console.print(f"- {failure}", markup=False)


def show_verification_result(
    console: Console,
    name: str,
    primary: CleanupResult,
    residual: CleanupResult | None,
    verification: ResidualScan,
    original_remaining: list[Path],
) -> None:
    console.rule()
    console.print(f"[bold]{name} verification result[/]")

    console.print("\n[bold]Primary cleanup failures:[/]")
    _show_failures(console, primary.failures)
    console.print("\n[bold]Residual cleanup failures:[/]")
    residual_failures = residual.failures if residual else []
    _show_failures(console, residual_failures)

    console.print("\n[bold]Confirmed residual paths:[/]")
    _show_candidates(console, verification.confirmed)
    console.print("\n[bold]Manual-review paths:[/]")
    _show_candidates(console, verification.review_only)
    console.print("\n[bold]Inaccessible roots:[/]")
    _show_paths(console, verification.inaccessible_roots)
    console.print("\n[bold]Original planned paths still present:[/]")
    _show_paths(console, original_remaining)
    console.print("\n[bold]Running PIDs:[/]")
    if verification.running_pids:
        for pid in verification.running_pids:
            console.print(f"- {pid}")
    else:
        console.print("[dim]None[/]")

    failures_remain = bool(primary.failures or residual_failures)
    only_review_remains = bool(verification.review_only) and not any((
        verification.confirmed,
        verification.inaccessible_roots,
        original_remaining,
        verification.running_pids,
        failures_remain,
    ))
    no_remaining_dimensions = not any((
        verification.confirmed,
        verification.review_only,
        verification.inaccessible_roots,
        original_remaining,
        verification.running_pids,
        failures_remain,
    ))

    console.print("\n[bold]Verification status:[/]")
    if no_remaining_dimensions:
        console.print("No confirmed residuals remain in the supported, successfully scanned locations.")
    elif only_review_remains:
        console.print("All confirmed residuals were removed, but manual-review items remain.")
    else:
        if verification.confirmed:
            console.print("Confirmed residual paths remain.")
        if verification.review_only:
            console.print("Manual-review items remain.")
        if verification.inaccessible_roots:
            console.print("Verification scan was incomplete because some roots were inaccessible.")
        if original_remaining:
            console.print("Original planned paths remain.")
        if verification.running_pids:
            console.print("Related processes are still running.")
        if failures_remain:
            console.print("Cleanup failures remain; review the failure groups above.")
    console.rule()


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
