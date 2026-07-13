from pathlib import Path

from cleanapp.models import Software, Source
from cleanapp.scanner import Scanner


def test_scanner_deduplicates_sources(monkeypatch) -> None:
    monkeypatch.setattr("cleanapp.scanner.PROVIDERS", {
        "apps": lambda: [Software("Cursor", {Source.APPLICATION}, {"cursor"}, {Path("/Applications/Cursor.app")})],
        "brew": lambda: [Software("cursor", {Source.HOMEBREW_CASK}, {"cursor"})],
    })
    items = Scanner().scan(include_running=False)
    assert len(items) == 1
    assert items[0].sources == {Source.APPLICATION, Source.HOMEBREW_CASK}


def test_scanner_deduplicates_known_rule_aliases(monkeypatch) -> None:
    monkeypatch.setattr("cleanapp.scanner.PROVIDERS", {
        "apps": lambda: [Software("iTerm", {Source.APPLICATION}, {"iTerm"}, {Path("/Applications/iTerm.app")})],
        "brew": lambda: [Software("iterm2", {Source.HOMEBREW_CASK}, {"iterm2"})],
    })
    items = Scanner().scan(include_running=False)
    assert len(items) == 1
    assert items[0].name == "iTerm2"
    assert items[0].sources == {Source.APPLICATION, Source.HOMEBREW_CASK}


def test_short_names_do_not_substring_match_running_processes(monkeypatch) -> None:
    monkeypatch.setattr("cleanapp.scanner.PROVIDERS", {
        "brew": lambda: [Software("go", {Source.HOMEBREW_FORMULA}, {"go"})],
    })
    monkeypatch.setattr("cleanapp.scanner.running_names", lambda: {"googlechrome"})
    assert Scanner().scan()[0].running is False
