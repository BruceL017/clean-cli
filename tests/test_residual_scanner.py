from pathlib import Path

import pytest

from cleanapp.models import Rule, Software, Source
from cleanapp.residual_scanner import capture_identity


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
