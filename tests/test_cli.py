from typer.testing import CliRunner
import platform

from cleanapp.cli import app

runner = CliRunner()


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
