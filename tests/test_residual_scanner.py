from pathlib import Path
import stat

import pytest

import cleanapp.residual_scanner as residual_scanner
from cleanapp.models import ResidualCandidate, ResidualIdentity, Rule, Software, Source
from cleanapp.residual_scanner import (
    ResidualScanner,
    capture_identity,
    is_approved_residual_path,
)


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


@pytest.mark.parametrize(
    ("relative", "bundle_id"),
    (
        ("Contents/Frameworks/Example Helper.app", "com.vendor.example.helper"),
        ("Contents/XPCServices/Example Service.xpc", "com.vendor.example.service"),
        ("Contents/PlugIns/Example Extension.appex", "com.vendor.example-extension"),
        ("Contents/Library/LoginItems/Example Login.app", "com.vendor.example_login"),
    ),
)
def test_capture_identity_reads_only_supported_linked_direct_children(
    tmp_path: Path,
    relative: str,
    bundle_id: str,
) -> None:
    app = tmp_path / "Example.app"
    write_bundle(
        app,
        CFBundleIdentifier="com.vendor.example",
        CFBundleName="Example",
        CFBundleExecutable="Example",
    )
    embedded = app / relative
    write_bundle(
        embedded,
        CFBundleIdentifier=bundle_id,
        CFBundleName="Example Component",
        CFBundleExecutable="Example Component",
    )

    identity = capture_identity(
        Software("Example", {Source.APPLICATION}, {"Example"}, {app}),
        None,
    )

    assert bundle_id in identity.bundle_ids
    assert "Example Component" in identity.names
    assert "Example Component" in identity.executables


@pytest.mark.parametrize(
    "relative",
    (
        "Contents/Frameworks/Sparkle.framework/Resources/Sparkle.app",
        "Contents/Frameworks/Nested/Sentry.app",
        "Contents/Resources/Sentry.bundle",
    ),
)
def test_capture_identity_discards_foreign_nested_bundle_metadata(
    tmp_path: Path,
    relative: str,
) -> None:
    captured = []
    for app_name in ("Alpha", "Beta"):
        app = tmp_path / f"{app_name}.app"
        write_bundle(
            app,
            CFBundleIdentifier=f"com.vendor.{app_name.casefold()}",
            CFBundleName=app_name,
            CFBundleExecutable=app_name,
        )
        foreign = app / relative
        write_bundle(
            foreign,
            CFBundleIdentifier="org.sparkle-project.Sparkle",
            CFBundleName="Sentry",
            CFBundleExecutable="Sparkle",
        )
        captured.append(capture_identity(
            Software(app_name, {Source.APPLICATION}, {app_name}, {app}),
            None,
        ))

    for identity in captured:
        assert "org.sparkle-project.Sparkle" not in identity.bundle_ids
        assert "Sentry" not in identity.names
        assert "Sparkle" not in identity.executables


@pytest.mark.parametrize(
    "relative",
    (
        "Contents/Frameworks/Sparkle.app",
        "Contents/XPCServices/Sentry.xpc",
        "Contents/PlugIns/Sentry.appex",
        "Contents/Library/LoginItems/Sparkle.app",
    ),
)
def test_capture_identity_discards_foreign_supported_direct_children(
    tmp_path: Path,
    relative: str,
) -> None:
    app = tmp_path / "Example.app"
    write_bundle(
        app,
        CFBundleIdentifier="com.vendor.example",
        CFBundleName="Example",
        CFBundleExecutable="Example",
    )
    foreign = app / relative
    write_bundle(
        foreign,
        CFBundleIdentifier="org.sparkle-project.Sparkle",
        CFBundleName="Sentry",
        CFBundleExecutable="Sparkle",
    )

    identity = capture_identity(
        Software("Example", {Source.APPLICATION}, {"Example"}, {app}),
        None,
    )

    assert identity.bundle_ids == frozenset({"com.vendor.example"})
    assert "Sentry" not in identity.names
    assert "Sparkle" not in identity.executables


def test_capture_identity_records_existing_source_and_rule_owned_paths(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source-tool"
    source.write_text("tool", encoding="utf-8")
    concrete_rule_path = tmp_path / "rule-tool"
    concrete_rule_path.write_text("tool", encoding="utf-8")
    missing_rule_path = tmp_path / "missing-tool"
    rule = Rule(
        "example",
        "Example",
        remove=[str(concrete_rule_path), str(missing_rule_path)],
    )

    identity = capture_identity(
        Software("Example", {Source.NPM}, {"example"}, {source}),
        rule,
    )

    assert identity.owned_paths == frozenset({source.absolute(), concrete_rule_path.absolute()})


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


def test_merged_application_and_cask_identity_confirms_all_poe_groups(
    tmp_path: Path,
) -> None:
    app = tmp_path / "Applications/Poe.app"
    write_bundle(
        app,
        CFBundleIdentifier="com.quora.poe.electron",
        CFBundleName="Poe",
        CFBundleExecutable="Poe",
    )
    home = tmp_path / "home"
    expected = set()
    for relative, is_directory in POE_RELATIVE_PATHS:
        path = home / relative
        if is_directory:
            path.mkdir(parents=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("poe", encoding="utf-8")
        expected.add(path)
    identity = capture_identity(
        Software(
            "Poe",
            {Source.APPLICATION, Source.HOMEBREW_CASK},
            {"Poe"},
            {app},
        ),
        None,
    )

    scan = ResidualScanner(home=home, system_roots=()).scan(identity)

    assert identity.package_ids == frozenset({"Poe"})
    assert identity.bundle_ids == frozenset({"com.quora.poe.electron"})
    assert {candidate.path for candidate in scan.confirmed} == expected
    assert not scan.review_only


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


def test_short_go_name_is_review_only_and_home_go_is_not_deleted(tmp_path: Path) -> None:
    target = tmp_path / ".go"
    target.mkdir()
    identity = ResidualIdentity(
        frozenset({"go"}),
        frozenset(),
        frozenset(),
        frozenset({"go"}),
        frozenset({Source.GO}),
    )
    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)
    assert not scan.confirmed
    assert {item.path for item in scan.review_only} == {target}


@pytest.mark.parametrize(("relative", "source"), (
    (".cargo", Source.CARGO),
    (".npm", Source.NPM),
    (".pnpm-store", Source.PNPM),
    (".rustup", Source.CARGO),
    ("go", Source.GO),
    (".cache/cargo", Source.CARGO),
    (".cache/npm", Source.NPM),
    (".cache/pnpm", Source.PNPM),
    (".cache/uv", Source.UV),
    (".cache/pip", Source.PIPX),
    (".cache/go-build", Source.GO),
))
def test_shared_package_stores_are_excluded(
    tmp_path: Path,
    relative: str,
    source: Source,
) -> None:
    target = tmp_path / relative
    target.mkdir(parents=True)
    identity = ResidualIdentity(
        frozenset({target.name}),
        frozenset(),
        frozenset({target.name}),
        frozenset({target.name}),
        frozenset({source}),
    )
    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)
    assert target not in {item.path for item in (*scan.confirmed, *scan.review_only)}


def test_shared_cache_exclusions_apply_to_custom_xdg_root(
    tmp_path: Path,
    monkeypatch,
) -> None:
    cache = tmp_path / "custom-cache"
    target = cache / "uv"
    target.mkdir(parents=True)
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    identity = ResidualIdentity(
        frozenset({"uv"}),
        frozenset(),
        frozenset({"uv"}),
        frozenset({"uv"}),
        frozenset({Source.UV}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert target not in {item.path for item in (*scan.confirmed, *scan.review_only)}


@pytest.mark.parametrize(
    "name",
    ("Homebrew", "npm", "pnpm", "cargo", "go-build", "uv"),
)
def test_shared_user_library_caches_are_excluded(tmp_path: Path, name: str) -> None:
    target = tmp_path / "Library/Caches" / name
    target.mkdir(parents=True)
    identity = ResidualIdentity(
        frozenset({name}),
        frozenset(),
        frozenset({name}),
        frozenset(),
        frozenset({Source.HOMEBREW_FORMULA}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert target not in {item.path for item in (*scan.confirmed, *scan.review_only)}


def test_shared_system_cache_is_excluded(tmp_path: Path) -> None:
    system_cache = tmp_path / "Library/Caches"
    target = system_cache / "Homebrew"
    target.mkdir(parents=True)
    identity = ResidualIdentity(
        frozenset({"Homebrew"}),
        frozenset(),
        frozenset({"Homebrew"}),
        frozenset(),
        frozenset({Source.HOMEBREW_FORMULA}),
    )

    scan = ResidualScanner(
        home=tmp_path / "home",
        system_roots=(system_cache,),
    ).scan(identity)

    assert target not in {item.path for item in (*scan.confirmed, *scan.review_only)}


def test_short_exact_package_match_is_review_only(tmp_path: Path, monkeypatch) -> None:
    config = tmp_path / "config"
    target = config / "go"
    target.mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(package_identity("go"))

    assert not scan.confirmed
    assert {item.path for item in scan.review_only} == {target}


def test_short_exact_executable_match_is_review_only(tmp_path: Path) -> None:
    target = tmp_path / ".local/bin/go"
    target.parent.mkdir(parents=True)
    target.write_text("binary", encoding="utf-8")
    target.chmod(0o755)
    identity = ResidualIdentity(
        frozenset({"go"}),
        frozenset(),
        frozenset(),
        frozenset({"go"}),
        frozenset({Source.GO}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert not scan.confirmed
    assert {item.path for item in scan.review_only} == {target}


def test_unrelated_regular_local_bin_executable_is_review_only(tmp_path: Path) -> None:
    target = tmp_path / ".local/bin/example"
    target.parent.mkdir(parents=True)
    target.write_text("unrelated", encoding="utf-8")
    target.chmod(0o755)
    identity = ResidualIdentity(
        frozenset({"Example"}),
        frozenset({"com.vendor.example"}),
        frozenset({"example"}),
        frozenset({"example"}),
        frozenset({Source.APPLICATION, Source.NPM}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert not scan.confirmed
    assert {item.path for item in scan.review_only} == {target}


def test_regular_local_bin_executable_requires_exact_owned_path(tmp_path: Path) -> None:
    target = tmp_path / ".local/bin/example"
    target.parent.mkdir(parents=True)
    target.write_text("owned", encoding="utf-8")
    target.chmod(0o755)
    identity = ResidualIdentity(
        frozenset({"Example"}),
        frozenset(),
        frozenset({"example"}),
        frozenset({"example"}),
        frozenset({Source.NPM}),
        frozenset({target.absolute()}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert {item.path for item in scan.confirmed} == {target}


def test_local_bin_symlink_outside_owned_paths_is_review_only(tmp_path: Path) -> None:
    owned_root = tmp_path / "owned-install"
    owned_root.mkdir()
    foreign = tmp_path / "foreign/example"
    foreign.parent.mkdir()
    foreign.write_text("foreign", encoding="utf-8")
    target = tmp_path / ".local/bin/example"
    target.parent.mkdir(parents=True)
    target.symlink_to(foreign)
    identity = ResidualIdentity(
        frozenset({"Example"}),
        frozenset({"com.vendor.example"}),
        frozenset({"example"}),
        frozenset({"example"}),
        frozenset({Source.APPLICATION, Source.NPM}),
        frozenset({owned_root.absolute()}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert not scan.confirmed
    assert {item.path for item in scan.review_only} == {target}


@pytest.mark.parametrize("remove_target", (False, True), ids=("existing", "dangling"))
def test_local_bin_symlink_into_owned_root_is_confirmed(
    tmp_path: Path,
    remove_target: bool,
) -> None:
    owned_root = tmp_path / "owned-install"
    executable = owned_root / "bin/example"
    executable.parent.mkdir(parents=True)
    executable.write_text("owned", encoding="utf-8")
    target = tmp_path / ".local/bin/example"
    target.parent.mkdir(parents=True)
    target.symlink_to(executable)
    if remove_target:
        executable.unlink()
    identity = ResidualIdentity(
        frozenset({"Example"}),
        frozenset(),
        frozenset({"example"}),
        frozenset({"example"}),
        frozenset({Source.NPM}),
        frozenset({owned_root.absolute()}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert {item.path for item in scan.confirmed} == {target}


def test_short_local_bin_name_is_confirmed_only_by_exact_ownership(tmp_path: Path) -> None:
    target = tmp_path / ".local/bin/go"
    target.parent.mkdir(parents=True)
    target.write_text("owned", encoding="utf-8")
    target.chmod(0o755)
    identity = ResidualIdentity(
        frozenset({"go"}),
        frozenset(),
        frozenset({"go"}),
        frozenset({"go"}),
        frozenset({Source.GO}),
        frozenset({target.absolute()}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert {item.path for item in scan.confirmed} == {target}


@pytest.mark.parametrize("name", (
    ".zshrc", ".bashrc", ".bash_profile", ".profile", ".gitconfig",
    ".ssh", ".gnupg", ".aws", ".kube",
))
def test_protected_home_entries_are_excluded(tmp_path: Path, name: str) -> None:
    target = tmp_path / name
    target.mkdir()
    identity = ResidualIdentity(
        frozenset({name.removeprefix(".").removesuffix("rc")}),
        frozenset({"com.vendor.example"}),
        frozenset(),
        frozenset(),
        frozenset({Source.APPLICATION}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert target not in {item.path for item in (*scan.confirmed, *scan.review_only)}


@pytest.mark.parametrize("name", (".local", ".LOCAL", ".config", ".CACHE"))
def test_home_entries_that_are_or_contain_approved_roots_are_excluded(
    tmp_path: Path,
    monkeypatch,
    name: str,
) -> None:
    target = tmp_path / name
    target.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    app_name = name.removeprefix(".")
    app = tmp_path / "Applications" / f"{app_name}.app"
    write_bundle(
        app,
        CFBundleIdentifier=f"com.vendor.{app_name.casefold()}",
        CFBundleName=app_name,
    )
    identity = capture_identity(
        Software(app_name, {Source.APPLICATION}, {app_name}, {app}),
        None,
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert target not in {item.path for item in (*scan.confirmed, *scan.review_only)}
    assert not is_approved_residual_path(target)


def test_home_entry_containing_custom_xdg_root_is_excluded(
    tmp_path: Path,
    monkeypatch,
) -> None:
    parent = tmp_path / ".vendor"
    configured = parent / "config"
    configured.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(configured))
    identity = ResidualIdentity(
        frozenset({"Vendor"}),
        frozenset({"com.example.vendor"}),
        frozenset(),
        frozenset(),
        frozenset({Source.APPLICATION}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert parent not in {item.path for item in (*scan.confirmed, *scan.review_only)}
    assert not is_approved_residual_path(parent)


def test_target_owned_hidden_home_entry_remains_eligible(tmp_path: Path) -> None:
    target = tmp_path / ".example"
    target.mkdir()
    identity = ResidualIdentity(
        frozenset({"Example"}),
        frozenset({"com.vendor.example"}),
        frozenset(),
        frozenset(),
        frozenset({Source.APPLICATION}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert {item.path for item in scan.confirmed} == {target}


def test_candidate_collapse_removes_children_of_confirmed_parent(tmp_path: Path) -> None:
    parent_path = tmp_path / "Example"
    child_path = parent_path / "child"
    review_path = parent_path / "review"
    parent = ResidualCandidate(parent_path, "parent", False, 1, 1, stat.S_IFDIR)
    child = ResidualCandidate(child_path, "child", False, 1, 2, stat.S_IFREG)
    review = ResidualCandidate(review_path, "review", False, 1, 3, stat.S_IFREG)

    confirmed, review_only = residual_scanner._collapse_candidates(
        [parent, child],
        [review],
    )

    assert confirmed == [parent]
    assert review_only == []


def test_shared_byhost_root_is_never_a_candidate(
    tmp_path: Path,
    monkeypatch,
) -> None:
    byhost = tmp_path / "Library/Preferences/ByHost"
    byhost.mkdir(parents=True)
    app = tmp_path / "Applications/ByHost.app"
    write_bundle(
        app,
        CFBundleIdentifier="com.vendor.byhost",
        CFBundleName="ByHost",
    )
    monkeypatch.setenv("HOME", str(tmp_path))
    identity = capture_identity(
        Software("ByHost", {Source.APPLICATION}, {"ByHost"}, {app}),
        None,
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert byhost not in {item.path for item in (*scan.confirmed, *scan.review_only)}
    assert not is_approved_residual_path(byhost)


def test_candidate_containing_nested_non_home_xdg_root_is_rejected(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_root = tmp_path / "config"
    candidate = config_root / "vendor"
    data_root = candidate / "data"
    data_root.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_root))
    monkeypatch.setenv("XDG_DATA_HOME", str(data_root))

    scan = ResidualScanner(home=tmp_path / "home", system_roots=()).scan(
        package_identity("vendor")
    )

    assert candidate not in {item.path for item in (*scan.confirmed, *scan.review_only)}
    assert not is_approved_residual_path(candidate)


def test_regular_directory_containing_physical_root_alias_is_rejected(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_root = tmp_path / "config"
    candidate = config_root / "example"
    physical_data_root = candidate / "data"
    physical_data_root.mkdir(parents=True)
    data_alias = tmp_path / "data-alias"
    data_alias.symlink_to(physical_data_root, target_is_directory=True)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_root))
    monkeypatch.setenv("XDG_DATA_HOME", str(data_alias))

    scan = ResidualScanner(home=tmp_path / "home", system_roots=()).scan(
        package_identity("example")
    )

    assert candidate not in {item.path for item in (*scan.confirmed, *scan.review_only)}
    assert not is_approved_residual_path(candidate)


def test_final_symlink_to_approved_physical_root_remains_unlinkable(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_root = tmp_path / "config"
    config_root.mkdir()
    data_root = tmp_path / "data"
    data_root.mkdir()
    candidate = config_root / "example"
    candidate.symlink_to(data_root, target_is_directory=True)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_root))
    monkeypatch.setenv("XDG_DATA_HOME", str(data_root))

    scan = ResidualScanner(home=tmp_path / "home", system_roots=()).scan(
        package_identity("example")
    )

    assert {item.path for item in scan.confirmed} == {candidate}
    assert is_approved_residual_path(candidate)


def test_deletion_boundary_rejects_candidate_lstat_failure(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_root = tmp_path / "config"
    candidate = config_root / "example"
    candidate.parent.mkdir()
    candidate.write_text("example", encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_root))
    original = Path.lstat

    def failing_lstat(path: Path):
        if path == candidate:
            raise PermissionError("denied")
        return original(path)

    monkeypatch.setattr(Path, "lstat", failing_lstat)

    assert not is_approved_residual_path(candidate)


def test_system_candidate_is_marked_admin_scoped(tmp_path: Path) -> None:
    system_root = tmp_path / "Library/LaunchAgents"
    target = system_root / "com.vendor.example.plist"
    target.parent.mkdir(parents=True)
    target.write_text("label", encoding="utf-8")
    identity = ResidualIdentity(
        frozenset({"Example"}),
        frozenset({"com.vendor.example"}),
        frozenset(),
        frozenset(),
        frozenset({Source.APPLICATION}),
    )
    scan = ResidualScanner(home=tmp_path / "home", system_roots=(system_root,)).scan(identity)
    assert scan.confirmed[0].system_level is True


def test_unreadable_root_is_reported_and_other_roots_continue(
    tmp_path: Path,
    monkeypatch,
) -> None:
    blocked = tmp_path / "Library/Caches"
    readable = tmp_path / "Library/Preferences"
    blocked.mkdir(parents=True)
    target = readable / "com.vendor.example.plist"
    target.parent.mkdir(parents=True)
    target.write_text("ok", encoding="utf-8")
    original = Path.iterdir

    def failing_iterdir(path: Path):
        if path == blocked:
            raise PermissionError("denied")
        return original(path)

    monkeypatch.setattr(Path, "iterdir", failing_iterdir)
    identity = ResidualIdentity(
        frozenset({"Example"}),
        frozenset({"com.vendor.example"}),
        frozenset(),
        frozenset(),
        frozenset({Source.APPLICATION}),
    )
    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)
    assert blocked in scan.inaccessible_roots
    assert target in {item.path for item in scan.confirmed}


def test_child_lstat_failure_marks_root_inaccessible_and_continues(
    tmp_path: Path,
    monkeypatch,
) -> None:
    root = tmp_path / "Library/Preferences"
    blocked = {root / "blocked-one", root / "blocked-two"}
    target = root / "com.vendor.example.plist"
    root.mkdir(parents=True)
    for path in blocked:
        path.write_text("blocked", encoding="utf-8")
    target.write_text("ok", encoding="utf-8")
    original = Path.lstat

    def failing_lstat(path: Path):
        if path in blocked:
            raise PermissionError("denied")
        return original(path)

    monkeypatch.setattr(Path, "lstat", failing_lstat)
    identity = ResidualIdentity(
        frozenset({"Example"}),
        frozenset({"com.vendor.example"}),
        frozenset(),
        frozenset(),
        frozenset({Source.APPLICATION}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert scan.inaccessible_roots.count(root) == 1
    assert target in {item.path for item in scan.confirmed}


def test_nonexistent_root_is_skipped_but_existing_file_root_is_reported(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "missing"
    not_directory = tmp_path / "not-directory"
    not_directory.write_text("file", encoding="utf-8")

    scan = ResidualScanner(
        home=tmp_path / "home",
        system_roots=(missing, not_directory),
    ).scan(poe_identity())

    assert missing not in scan.inaccessible_roots
    assert not_directory in scan.inaccessible_roots


def test_group_containers_and_platform_managed_roots_are_review_only(
    tmp_path: Path,
) -> None:
    group = tmp_path / "Library/Group Containers/com.vendor.example"
    extension_root = tmp_path / "Library/Extensions"
    extension = extension_root / "com.vendor.example"
    group.mkdir(parents=True)
    extension.mkdir(parents=True)
    identity = ResidualIdentity(
        frozenset({"Example"}),
        frozenset({"com.vendor.example"}),
        frozenset(),
        frozenset(),
        frozenset({Source.APPLICATION}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=(extension_root,)).scan(identity)

    assert not scan.confirmed
    assert {item.path for item in scan.review_only} == {group, extension}


def test_xdg_collision_preserves_system_scope(tmp_path: Path, monkeypatch) -> None:
    system_root = tmp_path / "Library/LaunchAgents"
    target = system_root / "com.quora.poe.electron.plist"
    target.parent.mkdir(parents=True)
    target.write_text("label", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(system_root))

    scan = ResidualScanner(
        home=tmp_path / "home",
        system_roots=(system_root,),
    ).scan(poe_identity())

    assert {item.path for item in scan.confirmed} == {target}
    assert scan.confirmed[0].system_level is True


def test_xdg_symlink_alias_preserves_system_scope_and_deduplicates(
    tmp_path: Path,
    monkeypatch,
) -> None:
    system_root = tmp_path / "Library/LaunchAgents"
    target = system_root / "com.quora.poe.electron.plist"
    target.parent.mkdir(parents=True)
    target.write_text("label", encoding="utf-8")
    alias = tmp_path / "xdg-config"
    alias.symlink_to(system_root, target_is_directory=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(alias))

    scan = ResidualScanner(
        home=tmp_path / "home",
        system_roots=(system_root,),
    ).scan(poe_identity())

    candidates = [*scan.confirmed, *scan.review_only]
    assert len(candidates) == 1
    assert candidates[0].system_level is True
    assert candidates[0].path.parent.resolve() == system_root.resolve()


def test_xdg_collision_preserves_platform_managed_review_only(
    tmp_path: Path,
    monkeypatch,
) -> None:
    extension_root = tmp_path / "Library/Extensions"
    target = extension_root / "com.quora.poe.electron"
    target.mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(extension_root))

    scan = ResidualScanner(
        home=tmp_path / "home",
        system_roots=(extension_root,),
    ).scan(poe_identity())

    assert not scan.confirmed
    assert {item.path for item in scan.review_only} == {target}
    assert scan.review_only[0].system_level is True


def test_xdg_symlink_alias_preserves_platform_managed_review_only(
    tmp_path: Path,
    monkeypatch,
) -> None:
    extension_root = tmp_path / "Library/Extensions"
    target = extension_root / "com.quora.poe.electron"
    target.mkdir(parents=True)
    alias = tmp_path / "xdg-config"
    alias.symlink_to(extension_root, target_is_directory=True)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(alias))
    monkeypatch.setattr(residual_scanner, "SYSTEM_ROOTS", (extension_root,))

    scan = ResidualScanner(
        home=tmp_path / "home",
        system_roots=(extension_root,),
    ).scan(poe_identity())

    assert not scan.confirmed
    assert len(scan.review_only) == 1
    assert scan.review_only[0].system_level is True
    assert not is_approved_residual_path(scan.review_only[0].path)


def test_xdg_symlink_alias_preserves_group_container_review_only(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    group_root = home / "Library/Group Containers"
    target = group_root / "com.quora.poe.electron"
    target.mkdir(parents=True)
    alias = tmp_path / "xdg-config"
    alias.symlink_to(group_root, target_is_directory=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(alias))

    scan = ResidualScanner(home=home, system_roots=()).scan(poe_identity())

    assert not scan.confirmed
    assert len(scan.review_only) == 1
    assert not is_approved_residual_path(scan.review_only[0].path)


def test_xdg_config_cache_collision_preserves_cache_exclusions(
    tmp_path: Path,
    monkeypatch,
) -> None:
    shared_root = tmp_path / "shared-root"
    target = shared_root / "uv"
    target.mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(shared_root))
    monkeypatch.setenv("XDG_CACHE_HOME", str(shared_root))
    identity = ResidualIdentity(
        frozenset({"uv"}),
        frozenset(),
        frozenset({"uv"}),
        frozenset(),
        frozenset({Source.UV}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert target not in {item.path for item in (*scan.confirmed, *scan.review_only)}


def test_xdg_symlink_alias_preserves_cache_exclusions(
    tmp_path: Path,
    monkeypatch,
) -> None:
    cache_root = tmp_path / "cache"
    target = cache_root / "uv"
    target.mkdir(parents=True)
    alias = tmp_path / "xdg-config"
    alias.symlink_to(cache_root, target_is_directory=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(alias))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache_root))
    identity = ResidualIdentity(
        frozenset({"uv"}),
        frozenset(),
        frozenset({"uv"}),
        frozenset(),
        frozenset({Source.UV}),
    )

    scan = ResidualScanner(home=tmp_path / "home", system_roots=()).scan(identity)

    assert target not in {item.path for item in (*scan.confirmed, *scan.review_only)}


def test_multiple_xdg_aliases_to_one_physical_root_produce_one_candidate(
    tmp_path: Path,
    monkeypatch,
) -> None:
    physical_root = tmp_path / "shared"
    target = physical_root / "example"
    target.mkdir(parents=True)
    config_alias = tmp_path / "config-link"
    data_alias = tmp_path / "data-link"
    config_alias.symlink_to(physical_root, target_is_directory=True)
    data_alias.symlink_to(physical_root, target_is_directory=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_alias))
    monkeypatch.setenv("XDG_DATA_HOME", str(data_alias))

    scan = ResidualScanner(home=tmp_path / "home", system_roots=()).scan(
        package_identity("example")
    )

    assert len(scan.confirmed) == 1
    assert scan.confirmed[0].path.parent.resolve() == physical_root.resolve()


def test_xdg_root_resolving_under_usr_is_never_scanned_or_approved(
    tmp_path: Path,
    monkeypatch,
) -> None:
    alias = tmp_path / "xdg-config"
    alias.symlink_to("/usr", target_is_directory=True)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(alias))
    visited: list[Path] = []
    original = Path.iterdir

    def tracking_iterdir(path: Path):
        visited.append(path)
        return original(path)

    monkeypatch.setattr(Path, "iterdir", tracking_iterdir)

    ResidualScanner(home=tmp_path / "home", system_roots=()).scan(
        package_identity("example")
    )

    assert alias not in visited
    assert Path("/usr") not in visited
    assert not is_approved_residual_path(alias / "example")


def test_running_pids_match_exact_and_distinctive_substrings(monkeypatch, tmp_path: Path) -> None:
    class FakeProcess:
        def __init__(self, pid: int, name: str, cmdline: list[str]) -> None:
            self.info = {"pid": pid, "name": name, "cmdline": cmdline}

    processes = (
        FakeProcess(101, "EXAMPLE TOOL", ["/Applications/Example Tool.app/Example Tool"]),
        FakeProcess(102, "python3", ["python3", "/opt/example-tool-helper"]),
        FakeProcess(103, "googlechrome", ["/Applications/Google Chrome.app/Google Chrome"]),
        FakeProcess(104, "go", ["/usr/local/bin/go"]),
        FakeProcess(105, "python3", ["python3", "script.py", "/opt/example-tool"]),
    )
    monkeypatch.setattr("cleanapp.residual_scanner.psutil.process_iter", lambda _: processes)
    identity = ResidualIdentity(
        frozenset({"Example Tool", "go"}),
        frozenset(),
        frozenset(),
        frozenset({"Example Tool"}),
        frozenset({Source.APPLICATION}),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)

    assert scan.running_pids == [101, 102, 104]


def test_running_pids_ignore_inaccessible_processes(monkeypatch, tmp_path: Path) -> None:
    import psutil

    class FailingProcess:
        @property
        def info(self):
            raise psutil.AccessDenied(201)

    monkeypatch.setattr(
        "cleanapp.residual_scanner.psutil.process_iter",
        lambda _: (FailingProcess(),),
    )

    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(poe_identity())

    assert not scan.running_pids


def test_approved_residual_path_requires_direct_child(
    tmp_path: Path,
    monkeypatch,
) -> None:
    xdg_root = tmp_path / "config"
    direct_child = xdg_root / "example"
    nested_child = direct_child / "nested"
    root_symlink = tmp_path / "config-link"
    nested_child.mkdir(parents=True)
    root_symlink.symlink_to(xdg_root, target_is_directory=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_root))

    assert is_approved_residual_path(direct_child)
    assert not is_approved_residual_path(xdg_root)
    assert not is_approved_residual_path(nested_child)
    assert not is_approved_residual_path(root_symlink / "example")
    assert not is_approved_residual_path(tmp_path.parent / "unrelated/example")


def test_approved_residual_path_preserves_excluded_and_managed_entries(
    tmp_path: Path,
    monkeypatch,
) -> None:
    cache = tmp_path / "custom-cache"
    (tmp_path / ".example").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))

    assert is_approved_residual_path(tmp_path / ".example")
    assert not is_approved_residual_path(tmp_path / "Documents")
    assert not is_approved_residual_path(tmp_path / ".ssh")
    assert not is_approved_residual_path(tmp_path / ".cargo")
    assert not is_approved_residual_path(cache / "uv")
    assert not is_approved_residual_path(tmp_path / "Library/Caches/Homebrew")
    assert not is_approved_residual_path(
        tmp_path / "Library/Group Containers/com.vendor.example"
    )
    assert not is_approved_residual_path(Path("/Library/Extensions/example.kext"))


@pytest.mark.parametrize(
    "name",
    ("Homebrew", "npm", "pnpm", "cargo", "go-build", "uv"),
)
def test_approved_residual_path_rejects_shared_default_caches(
    tmp_path: Path,
    monkeypatch,
    name: str,
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))

    assert not is_approved_residual_path(tmp_path / "Library/Caches" / name)
    assert not is_approved_residual_path(Path("/Library/Caches") / name)
