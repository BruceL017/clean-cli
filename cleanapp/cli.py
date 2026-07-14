from __future__ import annotations

from pathlib import Path
import os
import platform
import shutil
import sys
from typing import Annotated

import typer
from rich.console import Console

from . import __version__
from .analyzer import Analyzer
from .logging_config import configure_logging
from .models import Software, Source
from .reporter import (
    show_preview,
    show_residual_scan,
    show_result,
    show_verification_result,
    software_table,
)
from .remover import Remover
from .residual_scanner import ResidualScanner, capture_identity
from .rule_engine import RuleEngine, normalize
from .scanner import Scanner

app = typer.Typer(help="Safely scan, preview, and remove macOS applications and developer tools.", no_args_is_help=False)
console = Console()


def _require_macos() -> None:
    if platform.system() != "Darwin":
        console.print(
            f"[red]Unsupported platform:[/] CleanApp currently supports macOS only; detected {platform.system()}."
        )
        raise typer.Exit(2)


def _version(value: bool) -> None:
    if value:
        console.print(f"cleanapp {__version__}")
        raise typer.Exit()


def _scan() -> list[Software]:
    _require_macos()
    with console.status("Scanning..."):
        return Scanner().scan()


def _select(items: list[Software]) -> Software:
    while True:
        raw = typer.prompt("Select a number")
        try:
            index = int(raw)
            if 1 <= index <= len(items):
                return items[index - 1]
        except ValueError:
            pass
        console.print("[red]Please enter a valid list number.[/]")


def _confirm_and_remove(software: Software, dry_run: bool) -> None:
    rules = RuleEngine().load()
    rule = RuleEngine.match(software, rules)
    identity = capture_identity(software, rule)
    analysis = Analyzer().analyze(software, rule)
    show_preview(console, analysis)
    if len(analysis.paths) > 10 and typer.prompt("Type 'all' to view every path, or press Enter to continue", default="", show_default=False).casefold() == "all":
        show_preview(console, analysis, limit=None)
    if dry_run:
        primary_result = Remover().remove(analysis, dry_run=True)
        current_scan = ResidualScanner().scan(identity)
        primary_paths = {path.absolute() for path in analysis.paths}
        current_scan.confirmed = [
            item for item in current_scan.confirmed
            if item.path.absolute() not in primary_paths
        ]
        current_scan.review_only = [
            item for item in current_scan.review_only
            if item.path.absolute() not in primary_paths
        ]
        show_result(console, primary_result)
        show_residual_scan(
            console,
            current_scan,
            "Currently detectable additional candidates",
        )
        console.print(
            "Dry run only. Post-removal verification scan was not performed because no changes were made.",
            soft_wrap=True,
        )
        return
    answer = typer.prompt("Confirm deletion? (Y/N)", default="N", show_default=False)
    if answer.casefold() != "y":
        console.print("Cancelled. Nothing was changed.")
        raise typer.Abort()
    remover = Remover()
    primary_result = remover.remove(analysis)
    scanner = ResidualScanner()
    scan_two = scanner.scan(identity)
    show_residual_scan(console, scan_two, "Residual scan #2")

    residual_result = None
    if scan_two.confirmed:
        answer = typer.prompt(
            f"Delete {len(scan_two.confirmed)} confirmed residual paths? (y/N)",
            default="N",
            show_default=False,
        )
        if answer.casefold() == "y":
            residual_result = remover.remove_residuals(
                software.name,
                scan_two.confirmed,
            )

    verification = scanner.scan(identity)
    original_remaining = [
        path for path in analysis.paths if path.exists() or path.is_symlink()
    ]
    show_verification_result(
        console,
        software.name,
        primary_result,
        residual_result,
        verification,
        original_remaining,
    )


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: Annotated[bool, typer.Option("--version", callback=_version, is_eager=True, help="Show version and exit.")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Preview only; make no changes.")] = False,
) -> None:
    """Run the interactive scanner when no subcommand is supplied."""
    configure_logging()
    if ctx.invoked_subcommand is not None:
        return
    items = _scan()
    if not items:
        console.print("No software found.")
        raise typer.Exit()
    console.print(software_table(items))
    _confirm_and_remove(_select(items), dry_run)


@app.command("scan")
def scan_command() -> None:
    """Scan all supported installation sources."""
    items = _scan()
    console.print(software_table(items)) if items else console.print("No software found.")


@app.command("list")
def list_command() -> None:
    """List detected software (alias of scan)."""
    scan_command()


@app.command("remove")
def remove_command(
    name: Annotated[str, typer.Argument(help="Software name or installed package identifier.")],
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Preview only; make no changes.")] = False,
) -> None:
    """Analyze and remove one detected software item."""
    items = _scan()
    needle = normalize(name)
    matches = [item for item in items if needle in {normalize(item.name), *(normalize(v) for v in item.identifiers)}]
    if not matches:
        rules = RuleEngine().load()
        rule = next((candidate for candidate in rules if needle in {normalize(v) for v in candidate.patterns}), None)
        if not rule:
            console.print(f"[red]Software not found:[/] {name}")
            raise typer.Exit(1)
        matches = [Software(rule.name, {Source.RULE}, {rule.slug})]
    _confirm_and_remove(matches[0], dry_run)


@app.command("rules")
def rules_command() -> None:
    """List bundled cleanup rules."""
    for rule in RuleEngine().load():
        console.print(f"- {rule.name} [dim]({rule.slug})[/]")


@app.command("doctor")
def doctor_command() -> None:
    """Check the local environment and optional providers."""
    is_macos = platform.system() == "Darwin"
    python_ok = sys.version_info >= (3, 11)
    log_parent = Path.home() / "Library/Logs/CleanApp"
    nearest_existing = next((path for path in (log_parent, *log_parent.parents) if path.exists()), Path.home())
    log_writable = os.access(nearest_existing, os.W_OK | os.X_OK)
    console.print(f"{'✓' if is_macos else '✗'} Platform: {platform.system()} {platform.release()} (macOS required)")
    console.print(f"{'✓' if python_ok else '✗'} Python: {platform.python_version()} (3.11+ required)")
    console.print(f"{'✓' if log_writable else '✗'} Log directory: {log_parent}")
    console.print(f"✓ Rules: {len(RuleEngine().load())}")
    console.print("Optional package managers:")
    for command in ("brew", "npm", "pnpm", "pipx", "uv", "cargo", "go"):
        console.print(f"  {'✓' if shutil.which(command) else '-'} {command}")


if __name__ == "__main__":
    app()
