from pathlib import Path

import pytest

from cleanapp.models import ResidualIdentity, Rule, Software, Source
from cleanapp.residual_scanner import ResidualScanner, capture_identity


POE_RELATIVE_PATHS = (
    ("Library/Application Support/Poe", True),
    ("Library/Caches/com.quora.poe.electron", True),
    ("Library/Caches/com.quora.poe.electron.ShipIt", True),
    ("Library/HTTPStorages/com.quora.poe.electron", True),
    ("Library/Cookies/com.quora.poe.electron.binarycookies", False),
    ("Library/Preferences/com.quora.poe.electron.plist", False),
    ("Library/Preferences/ByHost/com.quora.poe.electron.ShipIt.TEST.plist", False),
)


def poe_identity() -> ResidualIdentity:
    return ResidualIdentity(
        frozenset({"Poe"}),
        frozenset({"com.quora.poe.electron"}),
        frozenset(),
        frozenset({"Poe"}),
        frozenset({Source.APPLICATION}),
    )


def write_bundle(path: Path, **values: str) -> None:
    import plistlib

    info = path / "Contents/Info.plist"
    info.parent.mkdir(parents=True)
    info.write_bytes(plistlib.dumps(values))


def test_capture_identity_reads_main_and_embedded_bundle_metadata(tmp_path: Path) -> None:
    app = tmp_path / "Poe.app"
    write_bundle(
        app,
        CFBundleIdentifier="com.quora.poe.electron",
        CFBundleName="Poe",
        CFBundleExecutable="Poe",
    )
    helper = app / "Contents/Frameworks/Poe Helper.app"
    write_bundle(
        helper,
        CFBundleIdentifier="com.quora.poe.electron.helper",
        CFBundleExecutable="Poe Helper",
    )

    identity = capture_identity(
        Software("Poe", {Source.APPLICATION}, {"Poe"}, {app}),
        None,
    )

    assert identity.bundle_ids == frozenset({
        "com.quora.poe.electron",
        "com.quora.poe.electron.helper",
    })
    assert {"Poe", "Poe Helper"} <= identity.executables


@pytest.mark.parametrize("source", list(Source))
def test_capture_identity_supports_every_source(source: Source) -> None:
    identity = capture_identity(Software("Example Tool", {source}, {"example-tool"}), None)
    assert identity.sources == frozenset({source})
    assert "Example Tool" in identity.names


def test_capture_identity_includes_rule_metadata() -> None:
    rule = Rule(
        "example",
        "Example Desktop",
        aliases=["Example"],
        kill=["example-helper"],
        packages={"npm": ["@vendor/example"]},
    )
    identity = capture_identity(Software("Example", {Source.RULE}, {"example"}), rule)
    assert {"Example Desktop", "Example", "example"} <= identity.names
    assert "example-helper" in identity.executables
    assert "@vendor/example" in identity.package_ids


def test_scan_discovers_seven_poe_groups_without_a_rule(tmp_path: Path) -> None:
    expected = set()
    for relative, is_directory in POE_RELATIVE_PATHS:
        path = tmp_path / relative
        if is_directory:
            path.mkdir(parents=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("poe", encoding="utf-8")
        expected.add(path)

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(poe_identity())
    assert {candidate.path for candidate in scan.confirmed} == expected


def test_scan_never_enters_unmatched_chrome_directory(tmp_path: Path, monkeypatch) -> None:
    google = tmp_path / "Library/Application Support/Google"
    chrome = google / "Chrome/Default/IndexedDB"
    chrome.mkdir(parents=True)
    website_data = chrome / "https_poe.com_0.indexeddb.leveldb"
    website_data.mkdir()
    visited: list[Path] = []
    original = Path.iterdir

    def tracking_iterdir(path: Path):
        visited.append(path)
        return original(path)

    monkeypatch.setattr(Path, "iterdir", tracking_iterdir)
    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(poe_identity())
    assert website_data.exists()
    assert not scan.confirmed
    assert all(path != google and google not in path.parents for path in visited)


def test_custom_xdg_root_replaces_default(tmp_path: Path, monkeypatch) -> None:
    custom = tmp_path / "custom-config"
    default = tmp_path / ".config"
    (custom / "example-tool").mkdir(parents=True)
    (default / "example-tool").mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(custom))
    identity = ResidualIdentity(
        frozenset({"example-tool"}),
        frozenset(),
        frozenset({"example-tool"}),
        frozenset(),
        frozenset({Source.NPM}),
    )
    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)
    assert {item.path for item in scan.confirmed} == {custom / "example-tool"}


def package_identity(package_id: str) -> ResidualIdentity:
    return ResidualIdentity(
        frozenset(),
        frozenset(),
        frozenset({package_id}),
        frozenset(),
        frozenset({Source.NPM}),
    )


def test_package_id_confirms_exact_raw_basename(tmp_path: Path, monkeypatch) -> None:
    config = tmp_path / "config"
    candidate = config / "example"
    candidate.mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(package_identity("example"))

    assert {item.path for item in scan.confirmed} == {candidate}


@pytest.mark.parametrize("non_exact_name", ("example.plist", "Example"))
def test_package_id_rejects_non_exact_basename(
    tmp_path: Path,
    monkeypatch,
    non_exact_name: str,
) -> None:
    config = tmp_path / "config"
    candidate = config / non_exact_name
    candidate.mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(package_identity("example"))

    assert candidate not in {item.path for item in scan.confirmed}


def test_captured_package_id_does_not_bypass_exact_matching(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config = tmp_path / "config"
    non_exact = {config / "Example", config / "example.plist"}
    for candidate in non_exact:
        candidate.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    identity = capture_identity(
        Software("Different Display", {Source.NPM}, {"example"}),
        None,
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert non_exact.isdisjoint(item.path for item in scan.confirmed)


def test_captured_scoped_package_confirms_exact_unscoped_leaf(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config = tmp_path / "config"
    candidate = config / "example"
    candidate.mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    identity = capture_identity(
        Software("Different Display", {Source.NPM}, {"@vendor/example"}),
        None,
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert {item.path for item in scan.confirmed} == {candidate}
