from pathlib import Path

from cleanapp.analyzer import Analyzer, permission_limited
from cleanapp.models import Analysis, CleanupResult, Rule, Software, Source
from cleanapp.remover import Remover


def test_analyze_and_remove_directory(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "example-data"
    data.mkdir()
    (data / "one.txt").write_text("hello", encoding="utf-8")
    nested = data / "nested"
    nested.mkdir()
    (nested / "two.txt").write_text("world", encoding="utf-8")
    software = Software("Example", {Source.RULE}, {"example"})
    rule = Rule("example", "Example", remove=[str(data)])
    monkeypatch.setattr("cleanapp.analyzer.matching_pids", lambda *_: [])

    analysis = Analyzer().analyze(software, rule)
    assert analysis.file_count == 2
    assert analysis.directory_count == 2
    result = Remover().remove(analysis)
    assert not data.exists()
    assert result.deleted_files == 2
    assert result.deleted_directories == 2
    assert result.failures == []


def test_dry_run_changes_nothing(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "keep.txt"
    target.write_text("keep", encoding="utf-8")
    software = Software("Keep", {Source.RULE}, {"keep"}, {target})
    monkeypatch.setattr("cleanapp.analyzer.matching_pids", lambda *_: [])
    analysis = Analyzer().analyze(software, None)
    result = Remover().remove(analysis, dry_run=True)
    assert target.exists()
    assert result.dry_run
    assert result.deleted_files == 0


def test_removing_symlink_preserves_target(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "target.txt"
    target.write_text("keep", encoding="utf-8")
    link = tmp_path / "app-link"
    link.symlink_to(target)
    software = Software("Link", {Source.RULE}, {"link"}, {link})
    monkeypatch.setattr("cleanapp.analyzer.matching_pids", lambda *_: [])
    result = Remover().remove(Analyzer().analyze(software, None))
    assert not link.exists()
    assert target.read_text(encoding="utf-8") == "keep"
    assert result.failures == []


def test_unknown_npm_package_uses_detected_identifier(monkeypatch) -> None:
    software = Software("example cli", {Source.NPM}, {"@vendor/example-cli"})
    analysis = Analysis(software, None, [], [], 0, 0, 0)
    result = CleanupResult(software.name, False)
    commands: list[list[str]] = []
    monkeypatch.setattr("cleanapp.remover.shutil.which", lambda _: "/fake/npm")

    def fake_run(command, **kwargs):
        import subprocess
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("cleanapp.remover.subprocess.run", fake_run)
    Remover._remove_packages(analysis, result)
    assert commands == [["npm", "uninstall", "-g", "@vendor/example-cli"]]
    assert result.package_actions == ["npm uninstall -g @vendor/example-cli"]


def test_permission_preflight_checks_parent(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "protected.app"
    target.mkdir()
    monkeypatch.setattr("cleanapp.analyzer.os.access", lambda path, mode: path != tmp_path)
    assert permission_limited([target]) == [target]
