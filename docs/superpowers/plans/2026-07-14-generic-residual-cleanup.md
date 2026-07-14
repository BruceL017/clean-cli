# Generic Residual Cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a generic, bounded, identity-linked residual cleanup pass to every existing CleanApp uninstall source, with a second confirmation and a fresh third verification scan.

**Architecture:** Capture a target identity before the primary uninstall, then enumerate only direct children of approved user, XDG, and `/Library` roots. Keep discovery, deletion, presentation, and CLI orchestration separate: `ResidualScanner` never mutates, `Remover.remove_residuals()` never invokes package managers, and scan #3 alone determines the final residual status.

**Tech Stack:** Python 3.11+, pathlib/plistlib/stat, pytest 8, Typer, Rich, Hatchling, uv.

## Global Constraints

- Apply the workflow to every current `Source`: Application, Homebrew formula/cask, npm/pnpm, pipx/uv, Cargo/Go, and YAML rules.
- Enumerate direct children of approved roots only; never recursively search `$HOME`, Documents, projects, browser profiles, or unrelated application directories.
- Preserve Chrome's `Google/Chrome/.../https_poe.com...` website data by never entering the unmatched `Google` child.
- Delete only `ResidualScan.confirmed` candidates after an explicit second `y/Y`; review-only items are display-only.
- Never invoke `sudo`, Homebrew, npm, pnpm, pipx, uv, Cargo, Go, or another provider action from residual deletion.
- Record and recheck device, inode, and file type; unlink symlinks without following their targets.
- Always run a fresh scan #3 after a real primary uninstall, including rejection, zero candidates, and partial failure.
- `--dry-run` performs no mutation, has no residual deletion prompt, and does not claim post-removal verification.
- Keep providers, YAML rules, and existing `Remover.remove()` behavior unchanged in the first implementation.
- Keep dependencies unchanged and preserve Python 3.11–3.14, wheel, and `uvx --from . cleanapp --version` compatibility.
- Commit author and committer email must be `253661133+BruceL017@users.noreply.github.com`; verify after every commit.

## File Map

- `cleanapp/models.py`: residual identity, candidate, and scan result contracts.
- `cleanapp/residual_scanner.py`: pre-delete identity capture, approved-root resolution, direct-child discovery, matching, classification, deduplication, and process/inaccessible-root reporting.
- `cleanapp/remover.py`: stat-verified deletion of already-confirmed residual candidates only.
- `cleanapp/reporter.py`: scan #2 groups and truthful scan #3 final status.
- `cleanapp/cli.py`: dry-run and real three-stage orchestration shared by interactive and named removal.
- `tests/test_residual_scanner.py`: identity, bounded traversal, Poe, Chrome isolation, XDG, classification, system scope, and inaccessible-root behavior.
- `tests/test_analyzer_remover.py`: residual deletion, symlink, TOCTOU, continuation, and no-package-manager behavior.
- `tests/test_reporter.py`: grouped scan and success-wording gates.
- `tests/test_cli.py`: confirmation and scan sequencing.
- `README.md`, `README.zh-CN.md`: user-facing workflow and safety boundary.

---

### Task 1: Residual Models and Pre-delete Identity Capture

**Files:**
- Modify: `cleanapp/models.py`
- Create: `cleanapp/residual_scanner.py`
- Create: `tests/test_residual_scanner.py`

**Interfaces:**
- Consumes: `Software`, `Rule`, and all `Source` values.
- Produces: `ResidualIdentity`, `ResidualCandidate`, `ResidualScan`, and `capture_identity(software: Software, rule: Rule | None) -> ResidualIdentity`.

- [ ] **Step 1: Write failing identity tests**

Add fixtures that create an application bundle and embedded helper before deletion:

```python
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
```

- [ ] **Step 2: Run the tests and verify RED**

Run:

```bash
uv run --python 3.11 --extra dev pytest tests/test_residual_scanner.py -q
```

Expected: collection fails because `ResidualIdentity` and `cleanapp.residual_scanner` do not exist.

- [ ] **Step 3: Add the residual data contracts**

Add exactly these models to `cleanapp/models.py`:

```python
@dataclass(frozen=True, slots=True)
class ResidualIdentity:
    names: frozenset[str]
    bundle_ids: frozenset[str]
    package_ids: frozenset[str]
    executables: frozenset[str]
    sources: frozenset[Source]
    owned_paths: frozenset[Path] = frozenset()


@dataclass(frozen=True, slots=True)
class ResidualCandidate:
    path: Path
    evidence: str
    system_level: bool
    device: int
    inode: int
    file_type: int


@dataclass(slots=True)
class ResidualScan:
    confirmed: list[ResidualCandidate] = field(default_factory=list)
    review_only: list[ResidualCandidate] = field(default_factory=list)
    inaccessible_roots: list[Path] = field(default_factory=list)
    running_pids: list[int] = field(default_factory=list)
```

- [ ] **Step 4: Implement minimal identity capture**

Create `cleanapp/residual_scanner.py` with these helpers and behavior:

```python
from __future__ import annotations

from pathlib import Path
import plistlib

from .analyzer import expand_pattern
from .models import ResidualIdentity, Rule, Software, Source


PACKAGE_SOURCES = {
    Source.HOMEBREW_FORMULA,
    Source.HOMEBREW_CASK,
    Source.NPM,
    Source.PNPM,
    Source.PIPX,
    Source.UV,
    Source.CARGO,
}


def _bundle_paths(software: Software, rule: Rule | None) -> set[Path]:
    paths = set(software.paths)
    if rule:
        for pattern in rule.path_patterns:
            paths.update(expand_pattern(pattern))
    return {path for path in paths if path.suffix.casefold() == ".app" and path.is_dir()}


def capture_identity(software: Software, rule: Rule | None) -> ResidualIdentity:
    names = {software.name, *software.identifiers}
    package_ids = set(software.identifiers) if software.sources & PACKAGE_SOURCES else set()
    executables = {path.name for path in software.paths if path.is_file() or path.is_symlink()}
    bundle_ids: set[str] = set()
    owned_paths = {path.absolute() for path in software.paths}

    if rule:
        names.update((rule.name, rule.slug, *rule.aliases))
        executables.update(rule.kill)
        package_ids.update(package for values in rule.packages.values() for package in values)
        for pattern in rule.path_patterns:
            owned_paths.update(
                path.absolute()
                for path in expand_pattern(pattern)
                if path.exists() or path.is_symlink()
            )

    # Read the main Contents/Info.plist directly. Enumerate only direct children
    # of Contents/Frameworks (.app), XPCServices (.xpc), PlugIns (.appex), and
    # Library/LoginItems (.app); retain embedded metadata only when its bundle ID
    # equals or starts with the main bundle ID followed by `.`, `-`, or `_`.

    return ResidualIdentity(
        frozenset(value for value in names if value),
        frozenset(bundle_ids),
        frozenset(value for value in package_ids if value),
        frozenset(value for value in executables if value),
        frozenset(software.sources),
        frozenset(owned_paths),
    )
```

Do not recursively traverse an app bundle. Foreign framework/resource metadata such as shared Sparkle or Sentry identities is discarded. Capture absolute, non-resolved `Software.paths` and concrete existing rule-expanded paths in `owned_paths`; never add them to package IDs.

- [ ] **Step 5: Verify GREEN and regressions**

Run:

```bash
uv run --python 3.11 --extra dev pytest tests/test_residual_scanner.py tests/test_analyzer_remover.py tests/test_providers.py -q
```

Expected: all selected tests pass.

- [ ] **Step 6: Commit the identity module**

```bash
git config user.email "253661133+BruceL017@users.noreply.github.com"
git add cleanapp/models.py cleanapp/residual_scanner.py tests/test_residual_scanner.py
git commit -m "Add residual identity capture"
test "$(git log -1 --format='%ae')" = "253661133+BruceL017@users.noreply.github.com"
```

---

### Task 2: Approved-root Discovery and Strong Matching

**Files:**
- Modify: `cleanapp/residual_scanner.py`
- Modify: `tests/test_residual_scanner.py`

**Interfaces:**
- Consumes: `ResidualIdentity` from Task 1.
- Produces: `ResidualScanner(home: Path | None = None, system_roots: tuple[Path, ...] | None = None)` and `scan(identity: ResidualIdentity) -> ResidualScan` with confirmed Poe candidates.

- [ ] **Step 1: Write failing bounded-discovery tests**

Add one fixture containing the seven observed Poe groups:

```python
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
    chrome = tmp_path / "Library/Application Support/Google/Chrome/Default/IndexedDB"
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
    assert all("Google/Chrome" not in str(path) for path in visited)


def test_custom_xdg_root_replaces_default(tmp_path: Path, monkeypatch) -> None:
    custom = tmp_path / "custom-config"
    default = tmp_path / ".config"
    (custom / "example-tool").mkdir(parents=True)
    (default / "example-tool").mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(custom))
    identity = ResidualIdentity(
        frozenset({"example-tool"}), frozenset(), frozenset({"example-tool"}),
        frozenset(), frozenset({Source.NPM}),
    )
    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)
    assert {item.path for item in scan.confirmed} == {custom / "example-tool"}
```

- [ ] **Step 2: Run tests and verify RED**

```bash
uv run --python 3.11 --extra dev pytest tests/test_residual_scanner.py -q
```

Expected: failures because `ResidualScanner` does not exist.

- [ ] **Step 3: Add approved-root resolution**

Define the approved relative roots and system roots exactly as the design specifies:

```python
USER_LIBRARY_ROOTS = (
    "Application Support", "Caches", "Preferences", "Preferences/ByHost",
    "Logs", "HTTPStorages", "Cookies", "WebKit", "Saved Application State",
    "Containers", "Group Containers", "Application Scripts", "LaunchAgents",
    "Services", "PreferencePanes", "QuickLook",
)

SYSTEM_ROOTS = (
    Path("/Library/Application Support"), Path("/Library/Caches"),
    Path("/Library/Preferences"), Path("/Library/Logs"),
    Path("/Library/LaunchAgents"), Path("/Library/LaunchDaemons"),
    Path("/Library/PrivilegedHelperTools"), Path("/Library/Frameworks"),
    Path("/Library/PreferencePanes"), Path("/Library/QuickLook"),
    Path("/Library/Spotlight"), Path("/Library/Internet Plug-Ins"),
    Path("/Library/Audio/Plug-Ins"), Path("/Library/Extensions"),
)

XDG_ROOTS = {
    "XDG_CONFIG_HOME": ".config",
    "XDG_CACHE_HOME": ".cache",
    "XDG_DATA_HOME": ".local/share",
    "XDG_STATE_HOME": ".local/state",
}
```

`ResidualScanner._roots()` tracks lexical/display roots separately from canonical physical roots for user Library roots, effective XDG roots, `~/.local/bin`, `$HOME` direct entries, and injected/default system roots. A custom XDG variable replaces, rather than supplements, its default. Merge kinds and system scope by case-insensitive physical identity, scan one display root per physical root, and reject roots resolving below `/System` or `/usr`.

- [ ] **Step 4: Implement direct-child scanning and strong matching**

Implement `scan()` so that it calls `root.iterdir()` once per root and never calls `iterdir`, `walk`, `glob`, or `rglob` on an unmatched child. Use `lstat()` and store `st_dev`, `st_ino`, and `stat.S_IFMT(st_mode)` in each candidate.

The initial strong matcher must implement these exact cases:

```python
def _bundle_evidence(name: str, bundle_ids: frozenset[str]) -> str | None:
    for bundle_id in bundle_ids:
        if name == bundle_id or any(name.startswith(bundle_id + boundary) for boundary in (".", "-", "_")):
            return f"bundle identifier {bundle_id}"
    return None
```

Human-name comparisons use `unicodedata.normalize("NFC", value).casefold()` and strip only defined leading-dot / standard suffix forms. Bundle identifier comparison remains byte-exact.

- Exact bundle-ID basename and boundary suffixes are confirmed.
- Exact full display name is confirmed only when `bundle_ids` or `package_ids` provides a second signal.
- Exact package basename or unscoped package leaf is confirmed in approved XDG/application-data roots.
- `~/.local/bin` confirms a matching regular executable only for exact `owned_paths` equality, and confirms a matching symlink only when its non-strict lexical target is equal to or below an owned installation path. Other basename matches are review-only.
- `$HOME` considers direct hidden entries only; it does not recurse.
- `Group Containers`, `/Library/Extensions`, and other platform-managed extension roots are not confirmed in this task.

After scanning, sort candidates by case-folded path. Parent-child collapsing is added in Task 3.

- [ ] **Step 5: Verify GREEN and direct-child isolation**

```bash
uv run --python 3.11 --extra dev pytest tests/test_residual_scanner.py -q
```

Expected: Poe, Chrome isolation, and XDG tests pass.

- [ ] **Step 6: Commit approved-root discovery**

```bash
git add cleanapp/residual_scanner.py tests/test_residual_scanner.py
git commit -m "Add bounded residual discovery"
test "$(git log -1 --format='%ae')" = "253661133+BruceL017@users.noreply.github.com"
```

---

### Task 3: Conservative Classification, Exclusions, and Scan Completeness

**Files:**
- Modify: `cleanapp/residual_scanner.py`
- Modify: `tests/test_residual_scanner.py`

**Interfaces:**
- Consumes: Task 2 discovery output.
- Produces: complete `confirmed`, `review_only`, `inaccessible_roots`, and `running_pids`; `is_approved_residual_path(path: Path) -> bool` for the deletion boundary.

- [ ] **Step 1: Write failing safety-classification tests**

Add focused tests:

```python
def test_short_go_name_is_review_only_and_home_go_is_not_deleted(tmp_path: Path) -> None:
    target = tmp_path / ".go"
    target.mkdir()
    identity = ResidualIdentity(
        frozenset({"go"}), frozenset(), frozenset(), frozenset({"go"}),
        frozenset({Source.GO}),
    )
    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)
    assert not scan.confirmed
    assert {item.path for item in scan.review_only} == {target}


@pytest.mark.parametrize("relative", (
    ".cargo", ".npm", ".pnpm-store", "go",
    ".cache/uv", ".cache/pip", ".cache/go-build",
))
def test_shared_package_stores_are_excluded(tmp_path: Path, relative: str) -> None:
    target = tmp_path / relative
    target.mkdir(parents=True)
    identity = ResidualIdentity(
        frozenset({target.name}), frozenset(), frozenset({target.name}),
        frozenset({target.name}), frozenset({Source.NPM}),
    )
    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)
    assert target not in {item.path for item in (*scan.confirmed, *scan.review_only)}


def test_parent_candidate_collapses_child_candidate(tmp_path: Path) -> None:
    parent = tmp_path / "Library/Application Support/Example"
    child_root = parent / "nested-root"
    child = child_root / "com.vendor.example"
    child.mkdir(parents=True)
    scanner = ResidualScanner(home=tmp_path, system_roots=(child_root,))
    identity = ResidualIdentity(
        frozenset({"Example"}), frozenset({"com.vendor.example"}),
        frozenset(), frozenset(), frozenset({Source.APPLICATION}),
    )
    scan = scanner.scan(identity)
    assert {item.path for item in scan.confirmed} == {parent}


def test_system_candidate_is_marked_admin_scoped(tmp_path: Path) -> None:
    system_root = tmp_path / "Library/LaunchAgents"
    target = system_root / "com.vendor.example.plist"
    target.parent.mkdir(parents=True)
    target.write_text("label", encoding="utf-8")
    identity = ResidualIdentity(
        frozenset({"Example"}), frozenset({"com.vendor.example"}),
        frozenset(), frozenset(), frozenset({Source.APPLICATION}),
    )
    scan = ResidualScanner(home=tmp_path / "home", system_roots=(system_root,)).scan(identity)
    assert scan.confirmed[0].system_level is True


def test_unreadable_root_is_reported_and_other_roots_continue(tmp_path: Path, monkeypatch) -> None:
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
        frozenset({"Example"}), frozenset({"com.vendor.example"}),
        frozenset(), frozenset(), frozenset({Source.APPLICATION}),
    )
    scan = ResidualScanner(home=tmp_path, system_roots=()).scan(identity)
    assert blocked in scan.inaccessible_roots
    assert target in {item.path for item in scan.confirmed}
```

- [ ] **Step 2: Run tests and verify RED**

```bash
uv run --python 3.11 --extra dev pytest tests/test_residual_scanner.py -q
```

Expected: failures for short-name classification, exclusions, deduplication, system scope, or inaccessible-root reporting.

- [ ] **Step 3: Implement conservative policy**

Add exact exclusions for protected shell/security entries and shared package roots:

```python
PROTECTED_HOME_ENTRIES = {
    ".local", ".config", ".cache", ".zshrc", ".bashrc", ".bash_profile", ".profile", ".gitconfig",
    ".ssh", ".gnupg", ".aws", ".kube",
}
SHARED_HOME_ENTRIES = {".cargo", ".npm", ".pnpm-store", ".rustup", "go"}
SHARED_CACHE_ENTRIES = {"cargo", "go-build", "npm", "pip", "pnpm", "uv"}
PLATFORM_MANAGED_ROOT_NAMES = {"Extensions", "Spotlight"}
```

Apply these rules:

- Names whose normalized alphanumeric form is shorter than four characters are review-only when the short name is the only ownership signal; an exact full application name with a separate bundle/package identity remains confirmed.
- Display-name-only and direct-home-dotfile matches are review-only without a bundle/package second signal.
- `Group Containers` and platform-managed roots are review-only, never confirmed.
- Protected and shared entries are excluded entirely.
- HOME candidates equal to or containing any approved root are excluded with case-insensitive comparisons, including custom nested XDG roots.
- Physical-root aliases inherit merged cache, platform-managed, and system-scope policy and cannot produce duplicate physical candidates.
- A nonexistent approved root is skipped. Any other `OSError` while checking or enumerating an existing root appends that root to `inaccessible_roots` and scanning continues.
- Collapse any candidate whose path is below an already-selected confirmed parent.
- Populate `running_pids` by comparing process name and the first two command basenames to exact case-folded names/executables; substring matching is allowed only for normalized signals of length at least four.

Implement `is_approved_residual_path()` by requiring the configured lexical parent and canonical physical parent to match a currently approved root. Never resolve the final candidate entry; use `lstat()` so a candidate symlink is unlinked rather than followed.

- [ ] **Step 4: Verify GREEN and full scanner regression**

```bash
uv run --python 3.11 --extra dev pytest tests/test_residual_scanner.py tests/test_scanner.py tests/test_safety.py -q
```

Expected: all selected tests pass.

- [ ] **Step 5: Commit conservative classification**

```bash
git add cleanapp/residual_scanner.py tests/test_residual_scanner.py
git commit -m "Harden residual candidate classification"
test "$(git log -1 --format='%ae')" = "253661133+BruceL017@users.noreply.github.com"
```

---

### Task 4: Stat-verified Residual Deletion

**Files:**
- Modify: `cleanapp/remover.py`
- Modify: `tests/test_analyzer_remover.py`

**Interfaces:**
- Consumes: `list[ResidualCandidate]` from a user-confirmed scan #2.
- Produces: `Remover.remove_residuals(name: str, candidates: list[ResidualCandidate]) -> CleanupResult`.

- [ ] **Step 1: Write failing residual-deletion tests**

Add a candidate helper and the safety cases:

```python
def residual_candidate(path: Path) -> ResidualCandidate:
    import stat
    metadata = path.lstat()
    return ResidualCandidate(
        path, "test identity", False,
        metadata.st_dev, metadata.st_ino, stat.S_IFMT(metadata.st_mode),
    )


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
    target.unlink()
    target.write_text("new", encoding="utf-8")
    monkeypatch.setattr("cleanapp.remover.is_approved_residual_path", lambda _: True)
    result = Remover().remove_residuals("Example", [candidate])
    assert target.read_text(encoding="utf-8") == "new"
    assert any("changed after preview" in failure for failure in result.failures)


def test_remove_residuals_continues_after_one_failure(tmp_path: Path, monkeypatch) -> None:
    changed = tmp_path / "changed"
    good = tmp_path / "good"
    changed.write_text("old", encoding="utf-8")
    good.write_text("delete", encoding="utf-8")
    changed_candidate = residual_candidate(changed)
    good_candidate = residual_candidate(good)
    changed.unlink()
    changed.write_text("replacement", encoding="utf-8")
    monkeypatch.setattr("cleanapp.remover.is_approved_residual_path", lambda _: True)
    result = Remover().remove_residuals("Example", [changed_candidate, good_candidate])
    assert changed.exists()
    assert not good.exists()
    assert len(result.failures) == 1


def test_remove_residuals_never_invokes_package_manager(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "example"
    target.write_text("delete", encoding="utf-8")
    monkeypatch.setattr("cleanapp.remover.is_approved_residual_path", lambda _: True)
    monkeypatch.setattr(Remover, "_remove_packages", lambda *_: pytest.fail("package manager rerun"))
    result = Remover().remove_residuals("Example", [residual_candidate(target)])
    assert not result.package_actions
```

- [ ] **Step 2: Run tests and verify RED**

```bash
uv run --python 3.11 --extra dev pytest tests/test_analyzer_remover.py -q
```

Expected: failure because `remove_residuals` does not exist.

- [ ] **Step 3: Implement the minimal deletion boundary**

Import `stat`, `ResidualCandidate`, and `is_approved_residual_path`, then add:

```python
def remove_residuals(self, name: str, candidates: list[ResidualCandidate]) -> CleanupResult:
    started = time.monotonic()
    result = CleanupResult(name, False)
    for candidate in candidates:
        try:
            safe = validate_deletion(candidate.path)
            if not is_approved_residual_path(safe):
                raise UnsafePathError(f"outside approved residual roots: {safe}")
            current = safe.lstat()
            identity = (current.st_dev, current.st_ino, stat.S_IFMT(current.st_mode))
            previewed = (candidate.device, candidate.inode, candidate.file_type)
            if identity != previewed:
                raise UnsafePathError(f"changed after preview: {safe}")
            self._remove_path(safe, result)
        except (OSError, UnsafePathError) as exc:
            result.failures.append(f"delete {candidate.path}: {exc}")
    result.remaining_paths = [
        candidate.path for candidate in candidates
        if candidate.path.exists() or candidate.path.is_symlink()
    ]
    result.duration_seconds = time.monotonic() - started
    return result
```

Do not call `_stop_processes()` or `_remove_packages()` in this method. If `_remove_path()` already appended a failure, avoid appending a duplicate around that call.

- [ ] **Step 4: Verify GREEN and remover regressions**

```bash
uv run --python 3.11 --extra dev pytest tests/test_analyzer_remover.py tests/test_safety.py -q
```

Expected: all selected tests pass.

- [ ] **Step 5: Commit residual deletion**

```bash
git add cleanapp/remover.py tests/test_analyzer_remover.py
git commit -m "Add safe residual deletion"
test "$(git log -1 --format='%ae')" = "253661133+BruceL017@users.noreply.github.com"
```

---

### Task 5: Residual Scan and Verification Reporting

**Files:**
- Modify: `cleanapp/reporter.py`
- Create: `tests/test_reporter.py`

**Interfaces:**
- Consumes: scan #2/#3, primary result, optional residual result, and original remaining paths.
- Produces: `show_residual_scan(...)` and `show_verification_result(...)`; preserves existing `show_preview()` and `show_result()` for the primary dry run.

- [ ] **Step 1: Write failing reporter tests**

Use `Console(record=True, width=140)` and assert the independent status dimensions:

```python
def test_show_residual_scan_groups_confirmed_review_and_unverified(tmp_path: Path) -> None:
    confirmed_path = tmp_path / "confirmed"
    review_path = tmp_path / "review"
    confirmed_path.write_text("x", encoding="utf-8")
    review_path.write_text("x", encoding="utf-8")
    scan = ResidualScan(
        confirmed=[residual_candidate(confirmed_path, "bundle identifier com.vendor.app")],
        review_only=[residual_candidate(review_path, "display name only")],
        inaccessible_roots=[tmp_path / "blocked"],
    )
    console = Console(record=True, width=140)
    show_residual_scan(console, scan, "Residual scan #2")
    output = console.export_text()
    assert "Confirmed deletable" in output
    assert "Review only (will NOT be deleted by Y)" in output
    assert "Unverified" in output
    assert "bundle identifier com.vendor.app" in output


def test_verification_success_requires_all_verified_dimensions_empty() -> None:
    console = Console(record=True, width=140)
    show_verification_result(
        console, "Example", CleanupResult("Example", False), None,
        ResidualScan(), [],
    )
    assert "No confirmed residuals remain in the supported, successfully scanned locations." in console.export_text()


@pytest.mark.parametrize("scan,original", (
    (ResidualScan(inaccessible_roots=[Path("/blocked")]), []),
    (ResidualScan(running_pids=[123]), []),
    (ResidualScan(), [Path("/remaining")]),
))
def test_verification_never_claims_success_when_incomplete(scan: ResidualScan, original: list[Path]) -> None:
    console = Console(record=True, width=140)
    show_verification_result(
        console, "Example", CleanupResult("Example", False), None, scan, original,
    )
    assert "No confirmed residuals remain" not in console.export_text()


def test_verification_reports_manual_review_without_deletion_claim(tmp_path: Path) -> None:
    path = tmp_path / ".go"
    path.mkdir()
    console = Console(record=True, width=140)
    show_verification_result(
        console, "go", CleanupResult("go", False), None,
        ResidualScan(review_only=[residual_candidate(path, "short name")]), [],
    )
    output = console.export_text()
    assert "manual-review items remain" in output
    assert str(path) in output
```

- [ ] **Step 2: Run tests and verify RED**

```bash
uv run --python 3.11 --extra dev pytest tests/test_reporter.py -q
```

Expected: import failures for the two new reporter functions.

- [ ] **Step 3: Implement grouped scan rendering**

Add:

```python
def show_residual_scan(console: Console, scan: ResidualScan, heading: str) -> None:
    console.print(f"\n[bold]{heading}[/]")
    console.print("\n[bold]Confirmed deletable:[/]")
    _show_candidates(console, scan.confirmed)
    console.print("\n[bold]Review only (will NOT be deleted by Y):[/]")
    _show_candidates(console, scan.review_only)
    console.print("\n[bold]Unverified:[/]")
    if not scan.inaccessible_roots:
        console.print("[dim]None[/]")
    for root in scan.inaccessible_roots:
        console.print(f"- {root} — permission denied or unreadable")
```

`_show_candidates()` computes file/directory count and bytes at display time with existing `measure([candidate.path])`, labels `system_level` as `[admin]` and user paths as `[user]`, adds whether `permission_limited([path])` is true, and includes `candidate.evidence`. A measurement error prints unknown size rather than changing classification.

- [ ] **Step 4: Implement truthful final rendering**

`show_verification_result(console, name, primary, residual, verification, original_remaining)` must:

- print primary failures and residual failures in separate labeled groups;
- list fresh confirmed residuals, review-only paths, inaccessible roots, original paths still present, and running PIDs;
- print the approved success sentence only when confirmed candidates, review-only candidates, inaccessible roots, original remaining paths, and running PIDs are all empty and neither result contains failures;
- when only review-only items remain, state: `All confirmed residuals were removed, but manual-review items remain.`;
- when inaccessible roots exist, state that the scan was incomplete;
- never print the old comprehensive-sounding `Remaining: no paths` line.

- [ ] **Step 5: Verify GREEN and reporter regressions**

```bash
uv run --python 3.11 --extra dev pytest tests/test_reporter.py tests/test_cli.py -q
```

Expected: all selected tests pass.

- [ ] **Step 6: Commit reporting**

```bash
git add cleanapp/reporter.py tests/test_reporter.py
git commit -m "Report residual verification truthfully"
test "$(git log -1 --format='%ae')" = "253661133+BruceL017@users.noreply.github.com"
```

---

### Task 6: Three-stage CLI Orchestration

**Files:**
- Modify: `cleanapp/cli.py`
- Modify: `tests/test_cli.py`

**Interfaces:**
- Consumes: all Task 1–5 interfaces.
- Produces: the same workflow for interactive selection and `cleanapp remove NAME` through `_confirm_and_remove()`.

- [ ] **Step 1: Add failing CLI sequencing tests**

Create reusable fakes around the CLI import boundaries, then add these behaviors:

```python
@pytest.mark.parametrize("answer", ("y", "Y"))
def test_real_remove_accepts_y_or_upper_y_for_residuals(monkeypatch, answer: str) -> None:
    harness = install_remove_harness(monkeypatch, scans=[scan_with_candidate(), ResidualScan()])
    result = runner.invoke(app, ["remove", "example"], input=f"y\n{answer}\n")
    assert result.exit_code == 0
    assert harness.scan_calls == 2
    assert harness.residual_remove_calls == 1


def test_real_remove_preserves_residuals_when_second_answer_is_not_y(monkeypatch) -> None:
    candidate_scan = scan_with_candidate()
    harness = install_remove_harness(monkeypatch, scans=[candidate_scan, candidate_scan])
    result = runner.invoke(app, ["remove", "example"], input="y\nn\n")
    assert result.exit_code == 0
    assert harness.scan_calls == 2
    assert harness.residual_remove_calls == 0


def test_real_remove_skips_second_prompt_when_scan_two_has_no_confirmed_candidates(monkeypatch) -> None:
    harness = install_remove_harness(monkeypatch, scans=[ResidualScan(), ResidualScan()])
    result = runner.invoke(app, ["remove", "example"], input="y\n")
    assert result.exit_code == 0
    assert "Delete " not in result.stdout
    assert harness.scan_calls == 2


@pytest.mark.parametrize("first_scan", (scan_with_candidate(), ResidualScan()))
def test_real_remove_always_runs_fresh_scan_three(monkeypatch, first_scan: ResidualScan) -> None:
    harness = install_remove_harness(monkeypatch, scans=[first_scan, ResidualScan()])
    input_text = "y\nn\n" if first_scan.confirmed else "y\n"
    result = runner.invoke(app, ["remove", "example"], input=input_text)
    assert result.exit_code == 0
    assert harness.scan_calls == 2


def test_scan_three_runs_after_partial_residual_failure(monkeypatch) -> None:
    harness = install_remove_harness(
        monkeypatch,
        scans=[scan_with_candidate(), scan_with_candidate()],
        residual_result=CleanupResult("Example", False, failures=["delete failed"]),
    )
    result = runner.invoke(app, ["remove", "example"], input="y\ny\n")
    assert result.exit_code == 0
    assert harness.scan_calls == 2


def test_dry_run_has_one_current_scan_no_mutation_and_no_residual_prompt(monkeypatch) -> None:
    harness = install_remove_harness(monkeypatch, scans=[scan_with_candidate()])
    result = runner.invoke(app, ["remove", "example", "--dry-run"])
    assert result.exit_code == 0
    assert harness.scan_calls == 1
    assert harness.primary_dry_run_calls == 1
    assert harness.residual_remove_calls == 0
    assert "Delete " not in result.stdout
    assert "Post-removal verification scan was not performed" in result.stdout
```

The harness must assert that `capture_identity()` occurs before fake `Remover.remove()` and must avoid real process, filesystem, or package-manager access.

- [ ] **Step 2: Run tests and verify RED**

```bash
uv run --python 3.11 --extra dev pytest tests/test_cli.py -q
```

Expected: new sequencing tests fail because only one primary stage exists.

- [ ] **Step 3: Wire identity capture and dry run**

At the start of `_confirm_and_remove()`, call `capture_identity(software, rule)` before `Analyzer.analyze()` and any removal. For dry run:

```python
primary_result = Remover().remove(analysis, dry_run=True)
current_scan = ResidualScanner().scan(identity)
primary_paths = {path.absolute() for path in analysis.paths}
current_scan.confirmed = [item for item in current_scan.confirmed if item.path.absolute() not in primary_paths]
current_scan.review_only = [item for item in current_scan.review_only if item.path.absolute() not in primary_paths]
show_result(console, primary_result)
show_residual_scan(console, current_scan, "Currently detectable additional candidates")
console.print("Dry run only. Post-removal verification scan was not performed because no changes were made.")
return
```

There is no second prompt in this branch.

- [ ] **Step 4: Wire the real three-stage flow**

After the unchanged first confirmation:

```python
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
        residual_result = remover.remove_residuals(software.name, scan_two.confirmed)

verification = scanner.scan(identity)
original_remaining = [
    path for path in analysis.paths if path.exists() or path.is_symlink()
]
show_verification_result(
    console, software.name, primary_result, residual_result,
    verification, original_remaining,
)
```

Do not return early after scan #2, residual refusal, or residual deletion failures. Declining the first primary prompt remains the only cancellation that skips all removal scans.

- [ ] **Step 5: Verify GREEN and full behavior regression**

```bash
uv run --python 3.11 --extra dev pytest tests/test_cli.py tests/test_reporter.py tests/test_analyzer_remover.py tests/test_residual_scanner.py -q
```

Expected: all selected tests pass.

- [ ] **Step 6: Commit CLI orchestration**

```bash
git add cleanapp/cli.py tests/test_cli.py
git commit -m "Wire three-stage residual cleanup"
test "$(git log -1 --format='%ae')" = "253661133+BruceL017@users.noreply.github.com"
```

---

### Task 7: User Documentation and Release Verification

**Files:**
- Modify: `README.md`
- Modify: `README.zh-CN.md`

**Interfaces:**
- Consumes: the finished CLI behavior.
- Produces: accurate one-command usage instructions and the final independently reviewable documentation commit.

- [ ] **Step 1: Update the concise README workflow**

Replace the old “unknown paths are not guessed” limitation with this exact promise in `README.md`:

```markdown
真实卸载采用三阶段流程：先执行已预览的应用或包管理器卸载，再在受支持的用户、XDG 和 `/Library` 位置中扫描与目标身份精确关联的残留；如发现可确认归属的残留，会列出清单并再次询问 `y/N`，最后重新扫描并报告结果。

CleanApp 只枚举受支持目录的直接子项，不递归搜索整个用户目录，也不会进入 Chrome、Safari、Firefox、Edge、VS Code 等其他应用的数据目录。弱匹配仅列为人工复核项，不会因一次 `Y` 被删除；工具不会自动调用 `sudo`。
```

Document that dry-run shows currently detectable extra candidates but cannot perform post-removal verification because it makes no changes.

- [ ] **Step 2: Update the detailed Chinese README**

Change the numbered removal flow to:

```markdown
1. 在删除前捕获应用、包和可执行文件身份。
2. 展示并确认主要卸载计划。
3. 停止相关进程、调用已检测到的包管理器并删除主要路径。
4. 扫描受支持位置中的残留并分为“可确认删除”“仅供复核”“无法验证”。
5. 仅在第二次输入 `y/Y` 后删除“可确认删除”项。
6. 无论第二次是否确认，都执行一次新的验证扫描。
7. 分别报告确认残留、人工复核项、无法访问的位置、原计划残留路径、进程和失败。
```

Update the project tree to include `residual_scanner.py`, explain that browser website data is isolated by direct-child scanning, and replace any statement that implies rule-only residual coverage.

- [ ] **Step 3: Run the complete fresh verification suite**

Run all commands and require exit code 0:

```bash
uv run --python 3.11 --extra dev python -m compileall -q cleanapp tests
uv run --python 3.11 --extra dev python -m pytest
uv pip check
rm -rf dist
uv build
uvx --from . cleanapp --version
uvx --from . cleanapp rules
uvx --from . cleanapp doctor
git diff --check
```

Expected: complete pytest suite has zero failures; source compiles; dependencies are consistent; sdist/wheel build; all clean-entry CLI startup commands exit 0; diff check is empty.

- [ ] **Step 4: Verify every acceptance item against evidence**

Map all 22 design-matrix items to named tests and confirm no provider, YAML rule, or dependency changed. Confirm `git status --short` contains only the two README files before this task's commit.

- [ ] **Step 5: Commit documentation**

```bash
git add README.md README.zh-CN.md
git commit -m "Document generic residual cleanup"
test "$(git log -1 --format='%ae')" = "253661133+BruceL017@users.noreply.github.com"
```

- [ ] **Step 6: Final branch verification before push and PR**

Run again from the committed tree:

```bash
uv run --python 3.11 --extra dev python -m pytest
uv run --python 3.11 --extra dev python -m compileall -q cleanapp tests
uv build
uvx --from . cleanapp --version
git diff --check origin/main...HEAD
git status --short --branch
git log --format='%h %s | %an <%ae>' origin/main..HEAD
```

Expected: tests/build/startup pass, working tree is clean, and every commit uses the required noreply email.
