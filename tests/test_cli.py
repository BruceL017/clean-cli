from dataclasses import dataclass, field
from pathlib import Path
import platform
import stat

import pytest
from typer.testing import CliRunner

import cleanapp.cli as cli
from cleanapp.cli import app
from cleanapp.models import (
    Analysis,
    CleanupResult,
    ResidualCandidate,
    ResidualIdentity,
    ResidualScan,
    Software,
    Source,
)

runner = CliRunner()


@dataclass
class RemoveHarness:
    software: Software
    identity: ResidualIdentity
    analysis: Analysis
    scans: list[ResidualScan]
    primary_result: CleanupResult
    residual_result: CleanupResult
    events: list[str] = field(default_factory=list)
    primary_calls: list[bool] = field(default_factory=list)
    residual_calls: list[list[ResidualCandidate]] = field(default_factory=list)
    shown_scans: list[tuple[str, ResidualScan]] = field(default_factory=list)
    verification_calls: list[
        tuple[str, CleanupResult, CleanupResult | None, ResidualScan, list[Path]]
    ] = field(default_factory=list)
    scan_calls: int = 0


def candidate(path: Path, evidence: str = "exact identity") -> ResidualCandidate:
    return ResidualCandidate(path, evidence, False, 1, 2, stat.S_IFREG)


def scan_with_candidate(path: Path | None = None) -> ResidualScan:
    return ResidualScan(confirmed=[candidate(path or Path("/virtual/example-residual"))])


def install_remove_harness(
    monkeypatch: pytest.MonkeyPatch,
    *,
    scans: list[ResidualScan],
    analysis_paths: list[Path] | None = None,
    primary_result: CleanupResult | None = None,
    residual_result: CleanupResult | None = None,
) -> RemoveHarness:
    software = Software("Example", {Source.APPLICATION}, {"com.example.app"})
    identity = ResidualIdentity(
        frozenset({"example"}),
        frozenset({"com.example.app"}),
        frozenset(),
        frozenset({"example"}),
        frozenset({Source.APPLICATION}),
    )
    harness = RemoveHarness(
        software=software,
        identity=identity,
        analysis=Analysis(software, None, list(analysis_paths or []), [], 0, 0, 0),
        scans=scans,
        primary_result=primary_result or CleanupResult("Example", False),
        residual_result=residual_result or CleanupResult("Example", False),
    )

    class FakeRuleEngine:
        def load(self):
            return []

        @staticmethod
        def match(item, rules):
            return None

    class FakeAnalyzer:
        def analyze(self, item, rule):
            harness.events.append("analyze")
            return harness.analysis

    class FakeRemover:
        def remove(self, analysis, dry_run=False):
            assert harness.events[0] == "capture"
            harness.events.append("primary")
            harness.primary_calls.append(dry_run)
            return harness.primary_result

        def remove_residuals(self, name, candidates):
            harness.events.append("residual deletion")
            harness.residual_calls.append(list(candidates))
            return harness.residual_result

    class FakeResidualScanner:
        def scan(self, captured_identity):
            assert captured_identity is harness.identity
            index = harness.scan_calls
            if harness.primary_calls == [True]:
                harness.events.append("current scan")
            else:
                harness.events.append(f"scan #{index + 2}")
            harness.scan_calls += 1
            return harness.scans[index]

    def fake_capture_identity(item, rule):
        assert item is harness.software
        harness.events.append("capture")
        return harness.identity

    def fake_show_residual_scan(output_console, scan, heading):
        if heading == "Residual scan #2":
            harness.events.append("display scan #2")
        else:
            harness.events.append("display current scan")
        harness.shown_scans.append((heading, scan))

    def fake_show_verification_result(
        output_console,
        name,
        primary,
        residual,
        verification,
        original_remaining,
    ):
        harness.events.append("renderer")
        harness.verification_calls.append(
            (name, primary, residual, verification, list(original_remaining))
        )

    actual_prompt = cli.typer.prompt

    def recording_prompt(text, *args, **kwargs):
        if str(text).startswith("Delete ") and "confirmed residual paths" in str(text):
            harness.events.append("residual prompt")
        return actual_prompt(text, *args, **kwargs)

    monkeypatch.setattr(cli, "RuleEngine", FakeRuleEngine)
    monkeypatch.setattr(cli, "Analyzer", FakeAnalyzer)
    monkeypatch.setattr(cli, "Remover", FakeRemover)
    monkeypatch.setattr(cli, "ResidualScanner", FakeResidualScanner, raising=False)
    monkeypatch.setattr(cli, "capture_identity", fake_capture_identity, raising=False)
    monkeypatch.setattr(cli, "show_preview", lambda *args, **kwargs: None)
    monkeypatch.setattr(cli, "show_result", lambda *args, **kwargs: None)
    monkeypatch.setattr(cli, "show_residual_scan", fake_show_residual_scan, raising=False)
    monkeypatch.setattr(cli, "show_verification_result", fake_show_verification_result, raising=False)
    monkeypatch.setattr(cli.typer, "prompt", recording_prompt)
    monkeypatch.setattr(cli, "configure_logging", lambda: None)
    monkeypatch.setattr(cli, "_scan", lambda: [harness.software])
    return harness


def test_help() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "Safely scan" in result.stdout


def test_rules_command() -> None:
    result = runner.invoke(app, ["rules"])
    assert result.exit_code == 0
    assert "Claude" in result.stdout
    assert len([line for line in result.stdout.splitlines() if line.startswith("-")]) == 11


def test_scan_rejects_non_macos(monkeypatch) -> None:
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    result = runner.invoke(app, ["scan"])
    assert result.exit_code == 2
    assert "supports macOS only" in result.stdout


def test_doctor_reports_runtime() -> None:
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    assert "Python:" in result.stdout
    assert "Log directory:" in result.stdout
    assert "Optional package managers:" in result.stdout


@pytest.mark.parametrize(
    ("arguments", "input_text"),
    ((["remove", "example"], "y\n"), ([], "1\ny\n")),
    ids=("named", "interactive"),
)
def test_all_remove_entrypoints_capture_identity_before_analysis_and_primary_remove(
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    input_text: str,
) -> None:
    harness = install_remove_harness(
        monkeypatch,
        scans=[ResidualScan(), ResidualScan()],
    )

    result = runner.invoke(app, arguments, input=input_text)

    assert result.exit_code == 0
    assert harness.events[:3] == ["capture", "analyze", "primary"]
    assert harness.primary_calls == [False]
    assert harness.scan_calls == 2


def test_declining_primary_removal_skips_primary_remove_and_residual_scans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = install_remove_harness(monkeypatch, scans=[])

    result = runner.invoke(app, ["remove", "example"], input="n\n")

    assert result.exit_code == 1
    assert "Cancelled. Nothing was changed." in result.stdout
    assert harness.events == ["capture", "analyze"]
    assert harness.primary_calls == []
    assert harness.scan_calls == 0


@pytest.mark.parametrize("answer", ("y", "Y"))
def test_real_remove_accepts_y_or_upper_y_for_residuals(
    monkeypatch: pytest.MonkeyPatch,
    answer: str,
) -> None:
    harness = install_remove_harness(
        monkeypatch,
        scans=[scan_with_candidate(), ResidualScan()],
    )

    result = runner.invoke(app, ["remove", "example"], input=f"y\n{answer}\n")

    assert result.exit_code == 0
    assert harness.scan_calls == 2
    assert len(harness.residual_calls) == 1


@pytest.mark.parametrize("answer", ("n", "N", "yes", ""))
def test_real_remove_preserves_residuals_when_second_answer_is_not_y(
    monkeypatch: pytest.MonkeyPatch,
    answer: str,
) -> None:
    scan_two = scan_with_candidate()
    harness = install_remove_harness(
        monkeypatch,
        scans=[scan_two, scan_two],
    )

    result = runner.invoke(app, ["remove", "example"], input=f"y\n{answer}\n")

    assert result.exit_code == 0
    assert harness.scan_calls == 2
    assert harness.residual_calls == []
    assert harness.verification_calls[0][3] is scan_two
    assert harness.events == [
        "capture",
        "analyze",
        "primary",
        "scan #2",
        "display scan #2",
        "residual prompt",
        "scan #3",
        "renderer",
    ]


def test_residual_remove_receives_confirmed_candidates_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    confirmed = candidate(Path("/virtual/confirmed"))
    review_only = candidate(Path("/virtual/review"), "weak name match")
    harness = install_remove_harness(
        monkeypatch,
        scans=[
            ResidualScan(confirmed=[confirmed], review_only=[review_only]),
            ResidualScan(),
        ],
    )

    result = runner.invoke(app, ["remove", "example"], input="y\ny\n")

    assert result.exit_code == 0
    assert harness.residual_calls == [[confirmed]]
    assert review_only not in harness.residual_calls[0]


def test_real_remove_records_complete_order_and_final_renderer_arguments(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    surviving_original = tmp_path / "Example.app"
    surviving_original.mkdir()
    scan_two = scan_with_candidate()
    verification = ResidualScan()
    harness = install_remove_harness(
        monkeypatch,
        scans=[scan_two, verification],
        analysis_paths=[surviving_original],
    )

    result = runner.invoke(app, ["remove", "example"], input="y\ny\n")

    assert result.exit_code == 0
    assert harness.events == [
        "capture",
        "analyze",
        "primary",
        "scan #2",
        "display scan #2",
        "residual prompt",
        "residual deletion",
        "scan #3",
        "renderer",
    ]
    assert harness.verification_calls == [
        (
            harness.software.name,
            harness.primary_result,
            harness.residual_result,
            verification,
            [surviving_original],
        )
    ]


def test_real_remove_skips_second_prompt_without_confirmed_candidates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    review_only = candidate(Path("/virtual/review"), "weak name match")
    harness = install_remove_harness(
        monkeypatch,
        scans=[ResidualScan(review_only=[review_only]), ResidualScan()],
    )

    result = runner.invoke(app, ["remove", "example"], input="y\n")

    assert result.exit_code == 0
    assert "Delete " not in result.stdout
    assert harness.scan_calls == 2
    assert harness.residual_calls == []


def test_scan_three_runs_after_primary_cleanup_warnings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primary_result = CleanupResult("Example", False, failures=["primary warning"])
    verification = ResidualScan()
    harness = install_remove_harness(
        monkeypatch,
        scans=[ResidualScan(), verification],
        primary_result=primary_result,
    )

    result = runner.invoke(app, ["remove", "example"], input="y\n")

    assert result.exit_code == 0
    assert harness.scan_calls == 2
    assert harness.verification_calls == [
        (harness.software.name, primary_result, None, verification, []),
    ]


def test_scan_three_runs_after_partial_residual_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    residual_result = CleanupResult("Example", False, failures=["delete failed"])
    verification = scan_with_candidate(Path("/virtual/still-present"))
    harness = install_remove_harness(
        monkeypatch,
        scans=[scan_with_candidate(), verification],
        residual_result=residual_result,
    )

    result = runner.invoke(app, ["remove", "example"], input="y\ny\n")

    assert result.exit_code == 0
    assert harness.scan_calls == 2
    assert harness.verification_calls == [
        (
            harness.software.name,
            harness.primary_result,
            residual_result,
            verification,
            [],
        ),
    ]


def test_dry_run_has_one_current_scan_no_mutation_and_no_residual_prompt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    primary_path = tmp_path / "Example.app"
    duplicate_confirmed = candidate(primary_path, "duplicate confirmed")
    duplicate_review = candidate(primary_path, "duplicate review")
    extra_confirmed = candidate(tmp_path / "extra-confirmed")
    extra_review = candidate(tmp_path / "extra-review", "weak name match")
    current_scan = ResidualScan(
        confirmed=[duplicate_confirmed, extra_confirmed],
        review_only=[duplicate_review, extra_review],
    )
    harness = install_remove_harness(
        monkeypatch,
        scans=[current_scan],
        analysis_paths=[primary_path],
        primary_result=CleanupResult("Example", True),
    )

    result = runner.invoke(app, ["remove", "example", "--dry-run"])

    assert result.exit_code == 0
    assert harness.events == [
        "capture",
        "analyze",
        "primary",
        "current scan",
        "display current scan",
    ]
    assert harness.primary_calls == [True]
    assert harness.scan_calls == 1
    assert harness.residual_calls == []
    assert harness.verification_calls == []
    assert current_scan.confirmed == [extra_confirmed]
    assert current_scan.review_only == [extra_review]
    assert harness.shown_scans == [
        ("Currently detectable additional candidates", current_scan),
    ]
    assert "Delete " not in result.stdout
    assert (
        "Dry run only. Post-removal verification scan was not performed because no changes were made."
        in result.stdout
    )
