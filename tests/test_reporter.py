from __future__ import annotations

from pathlib import Path
import stat

import pytest
from rich.console import Console

from cleanapp.models import (
    Analysis,
    CleanupResult,
    ResidualCandidate,
    ResidualScan,
    Software,
    Source,
)
from cleanapp.reporter import (
    show_preview,
    show_residual_scan,
    show_result,
    show_verification_result,
)


SUCCESS = "No confirmed residuals remain in the supported, successfully scanned locations."


def residual_candidate(
    path: Path,
    evidence: str,
    *,
    system_level: bool = False,
) -> ResidualCandidate:
    metadata = path.lstat()
    return ResidualCandidate(
        path=path,
        evidence=evidence,
        system_level=system_level,
        device=metadata.st_dev,
        inode=metadata.st_ino,
        file_type=stat.S_IFMT(metadata.st_mode),
    )


def synthetic_candidate(path: Path, evidence: str = "exact identity") -> ResidualCandidate:
    return ResidualCandidate(path, evidence, False, 1, 2, stat.S_IFREG)


def rendered(console: Console) -> str:
    return console.export_text()


def test_show_residual_scan_groups_candidates_with_measurement_and_status(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    confirmed_path = tmp_path / "confirmed"
    confirmed_path.write_text("x", encoding="utf-8")
    review_path = tmp_path / "review"
    review_path.mkdir()
    (review_path / "data").write_text("x", encoding="utf-8")
    scan = ResidualScan(
        confirmed=[residual_candidate(confirmed_path, "bundle identifier com.vendor.app")],
        review_only=[
            residual_candidate(review_path, "display name only", system_level=True),
        ],
        inaccessible_roots=[tmp_path / "blocked"],
    )
    monkeypatch.setattr(
        "cleanapp.reporter.permission_limited",
        lambda paths: [review_path] if paths == [review_path] else [],
    )

    console = Console(record=True, width=140)
    show_residual_scan(console, scan, "Residual scan #2")
    output = rendered(console)
    unwrapped_output = output.replace("\n", "")

    assert "Residual scan #2" in output
    assert "Confirmed deletable" in output
    assert "Review only (will NOT be deleted by Y)" in output
    assert "Unverified" in output
    assert "[user]" in output
    assert "[admin]" in output
    assert "1 B, 1 files, 0 folders" in output
    assert "1 B, 1 files, 1 folders" in output
    assert "permission: available" in output
    assert "permission: limited" in output
    assert "bundle identifier com.vendor.app" in output
    assert "display name only" in output
    assert str(tmp_path / "blocked") in unwrapped_output
    assert "permission denied or unreadable" in unwrapped_output


def test_show_residual_scan_displays_unknown_when_measurement_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_path = tmp_path / "candidate"
    candidate_path.mkdir()
    child = candidate_path / "data"
    child.write_text("x", encoding="utf-8")
    scan = ResidualScan(
        confirmed=[residual_candidate(candidate_path, "exact package identity")],
    )
    original_lstat = Path.lstat

    def fail_child_lstat(path: Path) -> object:
        if path == child:
            raise PermissionError("cannot measure child")
        return original_lstat(path)

    monkeypatch.setattr(Path, "lstat", fail_child_lstat)
    console = Console(record=True, width=140)
    show_residual_scan(console, scan, "Residual scan #2")
    output = rendered(console)

    assert "unknown size, unknown file/folder counts" in output
    assert "0 B, 1 files, 1 folders" not in output
    assert str(candidate_path) in output
    assert "exact package identity" in output


def test_show_residual_scan_preserves_brackets_in_inaccessible_path() -> None:
    path = Path("/tmp/[name]")
    console = Console(record=True, width=140)

    show_residual_scan(
        console,
        ResidualScan(inaccessible_roots=[path]),
        "Residual scan #2",
    )

    assert str(path) in rendered(console)


def test_verification_success_requires_all_verified_dimensions_empty() -> None:
    console = Console(record=True, width=140)
    show_verification_result(
        console,
        "Example",
        CleanupResult("Example", False),
        None,
        ResidualScan(),
        [],
    )

    assert SUCCESS in rendered(console)


@pytest.mark.parametrize(
    ("primary", "residual", "scan", "original"),
    (
        (
            CleanupResult("Example", False),
            None,
            ResidualScan(confirmed=[synthetic_candidate(Path("/confirmed"))]),
            [],
        ),
        (
            CleanupResult("Example", False),
            None,
            ResidualScan(review_only=[synthetic_candidate(Path("/review"))]),
            [],
        ),
        (
            CleanupResult("Example", False),
            None,
            ResidualScan(inaccessible_roots=[Path("/blocked")]),
            [],
        ),
        (
            CleanupResult("Example", False),
            None,
            ResidualScan(),
            [Path("/remaining")],
        ),
        (
            CleanupResult("Example", False),
            None,
            ResidualScan(running_pids=[123]),
            [],
        ),
        (
            CleanupResult("Example", False, failures=["primary failed"]),
            None,
            ResidualScan(),
            [],
        ),
        (
            CleanupResult("Example", False),
            CleanupResult("Example", False, failures=["residual failed"]),
            ResidualScan(),
            [],
        ),
    ),
    ids=(
        "confirmed residual",
        "manual review",
        "inaccessible root",
        "original path",
        "running PID",
        "primary failure",
        "residual failure",
    ),
)
def test_verification_never_claims_success_when_incomplete(
    primary: CleanupResult,
    residual: CleanupResult | None,
    scan: ResidualScan,
    original: list[Path],
) -> None:
    console = Console(record=True, width=140)
    show_verification_result(console, "Example", primary, residual, scan, original)

    assert SUCCESS not in rendered(console)


def test_verification_reports_each_remaining_dimension() -> None:
    scan = ResidualScan(
        confirmed=[synthetic_candidate(Path("/confirmed"), "confirmed evidence")],
        review_only=[synthetic_candidate(Path("/review"), "review evidence")],
        inaccessible_roots=[Path("/blocked")],
        running_pids=[123, 456],
    )
    console = Console(record=True, width=140)
    show_verification_result(
        console,
        "Example",
        CleanupResult("Example", False),
        None,
        scan,
        [Path("/original")],
    )
    output = rendered(console)

    assert "Confirmed residual paths" in output
    assert "/confirmed" in output
    assert "Manual-review paths" in output
    assert "/review" in output
    assert "Inaccessible roots" in output
    assert "/blocked" in output
    assert "Original planned paths still present" in output
    assert "/original" in output
    assert "Running PIDs" in output
    assert "123" in output
    assert "456" in output
    assert "Verification scan was incomplete" in output


def test_verification_reports_primary_and_residual_failures_separately() -> None:
    primary = CleanupResult("Example", False, failures=["brew uninstall failed"])
    residual = CleanupResult("Example", False, failures=["delete residual failed"])
    console = Console(record=True, width=140)
    show_verification_result(console, "Example", primary, residual, ResidualScan(), [])
    output = rendered(console)

    assert "Primary cleanup failures" in output
    assert "brew uninstall failed" in output
    assert "Residual cleanup failures" in output
    assert "delete residual failed" in output
    assert SUCCESS not in output


def test_verification_preserves_brackets_in_paths_and_failures() -> None:
    inaccessible = Path("/tmp/[inaccessible]")
    original = Path("/tmp/[original]")
    primary = CleanupResult("Example", False, failures=["failed [detail]"])
    residual = CleanupResult("Example", False, failures=["residual [detail]"])
    console = Console(record=True, width=140)

    show_verification_result(
        console,
        "Example",
        primary,
        residual,
        ResidualScan(inaccessible_roots=[inaccessible]),
        [original],
    )
    output = rendered(console)

    assert str(inaccessible) in output
    assert str(original) in output
    assert "failed [detail]" in output
    assert "residual [detail]" in output


def test_verification_reports_manual_review_without_deletion_claim(tmp_path: Path) -> None:
    path = tmp_path / ".go"
    path.mkdir()
    console = Console(record=True, width=140)
    show_verification_result(
        console,
        "go",
        CleanupResult("go", False),
        None,
        ResidualScan(review_only=[residual_candidate(path, "short name")]),
        [],
    )
    output = rendered(console)

    assert "All confirmed residuals were removed, but manual-review items remain." in output
    assert str(path) in output
    assert SUCCESS not in output


def test_existing_dry_run_preview_and_result_rendering_are_preserved(tmp_path: Path) -> None:
    target = tmp_path / "Example.app"
    analysis = Analysis(
        software=Software("Example", {Source.APPLICATION}, paths={target}),
        rule=None,
        paths=[target],
        running_pids=[],
        file_count=2,
        directory_count=1,
        total_bytes=1024,
    )
    console = Console(record=True, width=140)

    show_preview(console, analysis)
    show_result(console, CleanupResult("Example", True))
    output = rendered(console)

    assert "Software: Example" in output
    assert "Estimated: 2 files, 1 folders, 1.0 KB" in output
    assert f"1. {target}" in output
    assert "Example Dry run completed" in output
    assert "No process, package, or file was changed." in output
    assert "Remaining: no paths, no running process" in output
