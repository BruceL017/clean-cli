from dataclasses import replace
from pathlib import Path
import stat

import pytest

from cleanapp.analyzer import Analyzer, permission_limited
from cleanapp.models import Analysis, CleanupResult, ResidualCandidate, Rule, Software, Source
from cleanapp.remover import Remover


def residual_candidate(path: Path) -> ResidualCandidate:
    metadata = path.lstat()
    return ResidualCandidate(
        path,
        "test identity",
        False,
        metadata.st_dev,
        metadata.st_ino,
        stat.S_IFMT(metadata.st_mode),
    )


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


def test_remove_residuals_unlinks_symlink_without_deleting_target(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "target.txt"
    target.write_text("keep", encoding="utf-8")
    link = tmp_path / "example-link"
    link.symlink_to(target)
    monkeypatch.setattr("cleanapp.remover.is_approved_residual_path", lambda _: True)

    result = Remover().remove_residuals("Example", [residual_candidate(link)])

    assert not link.exists()
    assert target.read_text(encoding="utf-8") == "keep"
    assert not result.failures


def test_remove_residuals_refuses_replaced_inode(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "example.plist"
    target.write_text("old", encoding="utf-8")
    candidate = residual_candidate(target)
    target.rename(tmp_path / "old-example.plist")
    target.write_text("new", encoding="utf-8")
    monkeypatch.setattr("cleanapp.remover.is_approved_residual_path", lambda _: True)

    result = Remover().remove_residuals("Example", [candidate])

    assert target.read_text(encoding="utf-8") == "new"
    assert any("changed after preview" in failure for failure in result.failures)


@pytest.mark.parametrize(
    ("field", "value"),
    [("device", -1), ("file_type", stat.S_IFDIR)],
)
def test_remove_residuals_refuses_changed_stat_identity(
    tmp_path: Path,
    monkeypatch,
    field: str,
    value: int,
) -> None:
    target = tmp_path / "example.plist"
    target.write_text("keep", encoding="utf-8")
    candidate = replace(residual_candidate(target), **{field: value})
    monkeypatch.setattr("cleanapp.remover.is_approved_residual_path", lambda _: True)

    result = Remover().remove_residuals("Example", [candidate])

    assert target.read_text(encoding="utf-8") == "keep"
    assert any("changed after preview" in failure for failure in result.failures)


def test_remove_residuals_continues_after_one_failure(tmp_path: Path, monkeypatch) -> None:
    changed = tmp_path / "changed"
    good = tmp_path / "good"
    changed.write_text("old", encoding="utf-8")
    good.write_text("delete", encoding="utf-8")
    changed_candidate = residual_candidate(changed)
    good_candidate = residual_candidate(good)
    changed.rename(tmp_path / "old-changed")
    changed.write_text("replacement", encoding="utf-8")
    monkeypatch.setattr("cleanapp.remover.is_approved_residual_path", lambda _: True)

    result = Remover().remove_residuals("Example", [changed_candidate, good_candidate])

    assert changed.exists()
    assert not good.exists()
    assert len(result.failures) == 1


def test_remove_residuals_records_remove_path_failure_once_and_continues(
    tmp_path: Path,
    monkeypatch,
) -> None:
    blocked = tmp_path / "blocked"
    good = tmp_path / "good"
    blocked.write_text("keep", encoding="utf-8")
    good.write_text("delete", encoding="utf-8")
    original_unlink = Path.unlink

    def fake_unlink(path: Path, *args, **kwargs) -> None:
        if path == blocked:
            raise PermissionError("blocked")
        original_unlink(path, *args, **kwargs)

    monkeypatch.setattr("cleanapp.remover.is_approved_residual_path", lambda _: True)
    monkeypatch.setattr(Path, "unlink", fake_unlink)

    result = Remover().remove_residuals(
        "Example",
        [residual_candidate(blocked), residual_candidate(good)],
    )

    assert blocked.exists()
    assert not good.exists()
    assert len(result.failures) == 1


def test_remove_residuals_refuses_path_outside_approved_roots(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "example"
    target.write_text("keep", encoding="utf-8")
    monkeypatch.setattr("cleanapp.remover.is_approved_residual_path", lambda _: False)

    result = Remover().remove_residuals("Example", [residual_candidate(target)])

    assert target.read_text(encoding="utf-8") == "keep"
    assert any("outside approved residual roots" in failure for failure in result.failures)


def test_remove_residuals_never_stops_processes_or_invokes_package_manager(
    tmp_path: Path,
    monkeypatch,
) -> None:
    target = tmp_path / "example"
    target.write_text("delete", encoding="utf-8")
    monkeypatch.setattr("cleanapp.remover.is_approved_residual_path", lambda _: True)
    monkeypatch.setattr(Remover, "_stop_processes", lambda *_: pytest.fail("process stop"))
    monkeypatch.setattr(Remover, "_remove_packages", lambda *_: pytest.fail("package manager rerun"))

    result = Remover().remove_residuals("Example", [residual_candidate(target)])

    assert not target.exists()
    assert result.stopped_processes == 0
    assert not result.package_actions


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
