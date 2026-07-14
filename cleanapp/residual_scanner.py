from __future__ import annotations

import os
from pathlib import Path
import plistlib
import stat
import unicodedata

import psutil

from .analyzer import expand_pattern
from .models import ResidualCandidate, ResidualIdentity, ResidualScan, Rule, Software, Source


PACKAGE_SOURCES = {
    Source.HOMEBREW_FORMULA,
    Source.HOMEBREW_CASK,
    Source.NPM,
    Source.PNPM,
    Source.PIPX,
    Source.UV,
    Source.CARGO,
}

USER_LIBRARY_ROOTS = (
    "Application Support",
    "Caches",
    "Preferences",
    "Preferences/ByHost",
    "Logs",
    "HTTPStorages",
    "Cookies",
    "WebKit",
    "Saved Application State",
    "Containers",
    "Group Containers",
    "Application Scripts",
    "LaunchAgents",
    "Services",
    "PreferencePanes",
    "QuickLook",
)

SYSTEM_ROOTS = (
    Path("/Library/Application Support"),
    Path("/Library/Caches"),
    Path("/Library/Preferences"),
    Path("/Library/Logs"),
    Path("/Library/LaunchAgents"),
    Path("/Library/LaunchDaemons"),
    Path("/Library/PrivilegedHelperTools"),
    Path("/Library/Frameworks"),
    Path("/Library/PreferencePanes"),
    Path("/Library/QuickLook"),
    Path("/Library/Spotlight"),
    Path("/Library/Internet Plug-Ins"),
    Path("/Library/Audio/Plug-Ins"),
    Path("/Library/Extensions"),
)

XDG_ROOTS = {
    "XDG_CONFIG_HOME": ".config",
    "XDG_CACHE_HOME": ".cache",
    "XDG_DATA_HOME": ".local/share",
    "XDG_STATE_HOME": ".local/state",
}

STANDARD_SUFFIXES = (".app", ".plist", ".savedstate", ".binarycookies")
PLATFORM_MANAGED_USER_ROOTS = {
    "Application Scripts",
    "Group Containers",
    "PreferencePanes",
    "QuickLook",
}
PLATFORM_MANAGED_SYSTEM_SUFFIXES = (
    "/Audio/Plug-Ins",
    "/Extensions",
    "/Internet Plug-Ins",
    "/PreferencePanes",
    "/QuickLook",
    "/Spotlight",
)
PROTECTED_HOME_ENTRIES = {
    ".zshrc",
    ".bashrc",
    ".bash_profile",
    ".profile",
    ".gitconfig",
    ".ssh",
    ".gnupg",
    ".aws",
    ".kube",
}
SHARED_HOME_ENTRIES = {".cargo", ".npm", ".pnpm-store", ".rustup", "go"}
SHARED_CACHE_ENTRIES = {"cargo", "go-build", "npm", "pip", "pnpm", "uv"}
SHARED_LIBRARY_CACHE_ENTRIES = {"Homebrew"}
PLATFORM_MANAGED_ROOT_NAMES = {"Extensions", "Spotlight"}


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

    if rule:
        names.update((rule.name, rule.slug, *rule.aliases))
        executables.update(rule.kill)
        package_ids.update(package for values in rule.packages.values() for package in values)

    for app in _bundle_paths(software, rule):
        for info_path in (app / "Contents").rglob("Info.plist"):
            try:
                payload = plistlib.loads(info_path.read_bytes())
            except (OSError, plistlib.InvalidFileException):
                continue
            bundle_id = payload.get("CFBundleIdentifier")
            if isinstance(bundle_id, str) and bundle_id:
                bundle_ids.add(bundle_id)
            for key in ("CFBundleName", "CFBundleDisplayName"):
                value = payload.get(key)
                if isinstance(value, str) and value:
                    names.add(value)
            executable = payload.get("CFBundleExecutable")
            if isinstance(executable, str) and executable:
                executables.add(executable)

    return ResidualIdentity(
        frozenset(value for value in names if value),
        frozenset(bundle_ids),
        frozenset(value for value in package_ids if value),
        frozenset(value for value in executables if value),
        frozenset(software.sources),
    )


def _bundle_evidence(name: str, bundle_ids: frozenset[str]) -> str | None:
    for bundle_id in bundle_ids:
        if name == bundle_id or any(
            name.startswith(bundle_id + boundary) for boundary in (".", "-", "_")
        ):
            return f"bundle identifier {bundle_id}"
    return None


def _human_basename(name: str) -> str:
    value = name[1:] if name.startswith(".") else name
    normalized = unicodedata.normalize("NFC", value).casefold()
    for suffix in STANDARD_SUFFIXES:
        if normalized.endswith(suffix) and len(normalized) > len(suffix):
            return normalized[: -len(suffix)]
    if name.startswith(".") and normalized.endswith("rc") and len(normalized) > 2:
        return normalized[:-2]
    return normalized


def _is_platform_managed(root: Path, kinds: frozenset[str]) -> bool:
    if any(
        kind.removeprefix("library:") in PLATFORM_MANAGED_USER_ROOTS
        for kind in kinds
        if kind.startswith("library:")
    ):
        return True
    if "system" not in kinds:
        return False
    if root.name in PLATFORM_MANAGED_ROOT_NAMES:
        return True
    root_text = str(root)
    return any(root_text.endswith(suffix) for suffix in PLATFORM_MANAGED_SYSTEM_SUFFIXES)


def _normalized_alphanumeric(value: str) -> str:
    return "".join(
        character
        for character in unicodedata.normalize("NFC", value).casefold()
        if character.isalnum()
    )


def _is_short(value: str) -> bool:
    return len(_normalized_alphanumeric(value)) < 4


def _is_cache_root(root: Path, kinds: frozenset[str]) -> bool:
    return (
        "xdg:XDG_CACHE_HOME" in kinds
        or "library:Caches" in kinds
        or ("system" in kinds and root.name == "Caches")
    )


def _is_excluded(path: Path, root: Path, kinds: frozenset[str]) -> bool:
    if (
        "home" in kinds
        and path.name in PROTECTED_HOME_ENTRIES | SHARED_HOME_ENTRIES
    ):
        return True
    if (
        _is_cache_root(root, kinds)
        and path.name in SHARED_CACHE_ENTRIES | SHARED_LIBRARY_CACHE_ENTRIES
    ):
        return True
    return False


def _contains_path(parent: Path, child: Path) -> bool:
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return parent != child


def _approved_roots(home: Path | None = None) -> tuple[Path, ...]:
    current_home = home or Path.home()
    roots = [current_home / "Library" / relative for relative in USER_LIBRARY_ROOTS]
    for variable, default in XDG_ROOTS.items():
        configured = os.environ.get(variable)
        roots.append(Path(configured).expanduser() if configured else current_home / default)
    roots.extend((current_home / ".local/bin", current_home, *SYSTEM_ROOTS))
    return tuple(dict.fromkeys(Path(os.path.abspath(str(root))) for root in roots))


def is_approved_residual_path(path: Path) -> bool:
    """Return whether *path* is exactly one level below an approved scan root."""
    candidate = Path(os.path.abspath(os.path.expanduser(str(path))))
    roots = _approved_roots()
    if candidate in roots or candidate.parent not in roots:
        return False

    home = Path(os.path.abspath(str(Path.home())))
    if candidate.parent == home:
        return (
            candidate.name.startswith(".")
            and candidate.name not in PROTECTED_HOME_ENTRIES | SHARED_HOME_ENTRIES
        )
    configured_cache = os.environ.get("XDG_CACHE_HOME")
    cache_root = (
        Path(configured_cache).expanduser()
        if configured_cache
        else home / XDG_ROOTS["XDG_CACHE_HOME"]
    )
    cache_root = Path(os.path.abspath(str(cache_root)))
    default_cache_roots = {
        cache_root,
        home / "Library/Caches",
        Path("/Library/Caches"),
    }
    if (
        candidate.parent in default_cache_roots
        and candidate.name in SHARED_CACHE_ENTRIES | SHARED_LIBRARY_CACHE_ENTRIES
    ):
        return False
    if candidate.parent.is_relative_to(home / "Library"):
        relative = str(candidate.parent.relative_to(home / "Library"))
        if relative in PLATFORM_MANAGED_USER_ROOTS:
            return False
    if candidate.parent in SYSTEM_ROOTS and _is_platform_managed(
        candidate.parent,
        frozenset({"system"}),
    ):
        return False
    return True


def _matching_pids(identity: ResidualIdentity) -> list[int]:
    exact_signals = {
        unicodedata.normalize("NFC", value).casefold()
        for value in identity.names | identity.executables
        if value
    }
    substring_signals = {
        _normalized_alphanumeric(value)
        for value in exact_signals
        if not _is_short(value)
    }
    matched: list[int] = []
    for process in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cmdline = process.info.get("cmdline") or []
            process_names = [process.info.get("name") or ""]
            process_names.extend(Path(part).name for part in cmdline[:2])
            process_names = [
                unicodedata.normalize("NFC", value).casefold()
                for value in process_names
                if value
            ]
            normalized_process_names = [
                _normalized_alphanumeric(value) for value in process_names
            ]
            exact_match = any(
                signal == process_name
                for signal in exact_signals
                for process_name in process_names
            )
            substring_match = any(
                signal in process_name
                for signal in substring_signals
                for process_name in normalized_process_names
            )
            if exact_match or substring_match:
                matched.append(process.info["pid"])
        except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
    return sorted(set(matched))


class ResidualScanner:
    def __init__(
        self,
        home: Path | None = None,
        system_roots: tuple[Path, ...] | None = None,
    ) -> None:
        self.home = home or Path.home()
        self.system_roots = SYSTEM_ROOTS if system_roots is None else system_roots

    def _roots(self) -> tuple[tuple[Path, bool, frozenset[str]], ...]:
        roots: list[tuple[Path, bool, str]] = [
            (self.home / "Library" / relative, False, f"library:{relative}")
            for relative in USER_LIBRARY_ROOTS
        ]
        for variable, default in XDG_ROOTS.items():
            configured = os.environ.get(variable)
            root = Path(configured).expanduser() if configured else self.home / default
            roots.append((root, False, f"xdg:{variable}"))
        roots.extend((
            (self.home / ".local/bin", False, "local-bin"),
            (self.home, False, "home"),
        ))
        roots.extend((root, True, "system") for root in self.system_roots)

        merged: dict[Path, tuple[bool, set[str]]] = {}
        order: list[Path] = []
        for root, system_level, kind in roots:
            root = Path(os.path.abspath(os.path.expanduser(str(root))))
            current = merged.get(root)
            if current is None:
                merged[root] = (system_level, {kind})
                order.append(root)
                continue
            current_system_level, kinds = current
            kinds.add(kind)
            merged[root] = (current_system_level or system_level, kinds)
        return tuple(
            (root, merged[root][0], frozenset(merged[root][1]))
            for root in order
        )

    def scan(self, identity: ResidualIdentity) -> ResidualScan:
        result = ResidualScan()
        for root, system_level, kinds in self._roots():
            try:
                children = list(root.iterdir())
            except FileNotFoundError:
                continue
            except OSError:
                if root not in result.inaccessible_roots:
                    result.inaccessible_roots.append(root)
                continue

            for path in children:
                if _is_excluded(path, root, kinds):
                    continue
                try:
                    metadata = path.lstat()
                except OSError:
                    if root not in result.inaccessible_roots:
                        result.inaccessible_roots.append(root)
                    continue
                evidence, confirmed = self._match(path, metadata, kinds, identity)
                if evidence is None:
                    continue
                candidate = ResidualCandidate(
                    path,
                    evidence,
                    system_level,
                    metadata.st_dev,
                    metadata.st_ino,
                    stat.S_IFMT(metadata.st_mode),
                )
                if confirmed and not _is_platform_managed(root, kinds):
                    result.confirmed.append(candidate)
                else:
                    result.review_only.append(candidate)

        confirmed_paths = {candidate.path for candidate in result.confirmed}
        result.confirmed = [
            candidate for candidate in result.confirmed
            if not any(
                _contains_path(parent, candidate.path)
                for parent in confirmed_paths
            )
        ]
        result.review_only = [
            candidate for candidate in result.review_only
            if not any(
                _contains_path(parent, candidate.path)
                for parent in confirmed_paths
            )
        ]
        result.confirmed.sort(key=lambda candidate: str(candidate.path).casefold())
        result.review_only.sort(key=lambda candidate: str(candidate.path).casefold())
        result.inaccessible_roots.sort(key=lambda root: str(root).casefold())
        result.running_pids = _matching_pids(identity)
        return result

    def _match(
        self,
        path: Path,
        metadata: os.stat_result,
        kinds: frozenset[str],
        identity: ResidualIdentity,
    ) -> tuple[str | None, bool]:
        name = path.name
        package_names = identity.package_ids | frozenset(
            package_id.rsplit("/", 1)[-1] for package_id in identity.package_ids
        )
        if "local-bin" in kinds:
            is_executable = stat.S_ISREG(metadata.st_mode) and bool(metadata.st_mode & 0o111)
            if name in identity.executables and (is_executable or stat.S_ISLNK(metadata.st_mode)):
                second_signal = bool(identity.bundle_ids or identity.package_ids)
                return f"executable {name}", second_signal or not _is_short(name)
            return None, False

        if "home" in kinds:
            if not name.startswith("."):
                return None, False
            display_name = _human_basename(name)
            for identity_name in identity.names - package_names:
                if display_name == unicodedata.normalize("NFC", identity_name).casefold():
                    second_signal = bool(identity.bundle_ids or identity.package_ids)
                    return f"display name {identity_name}", second_signal
            return None, False

        bundle_evidence = _bundle_evidence(name, identity.bundle_ids)
        if bundle_evidence:
            return bundle_evidence, True

        normalized_name = _human_basename(name)
        if any(
            kind.startswith("xdg:") or kind.startswith("library:") or kind == "system"
            for kind in kinds
        ):
            for package_id in identity.package_ids:
                package_leaf = package_id.rsplit("/", 1)[-1]
                if name in {package_id, package_leaf}:
                    app_name_with_bundle = bool(identity.bundle_ids) and any(
                        normalized_name
                        == unicodedata.normalize("NFC", identity_name).casefold()
                        for identity_name in identity.names
                    )
                    return (
                        f"package identifier {package_id}",
                        app_name_with_bundle or not _is_short(name),
                    )

        for identity_name in identity.names - package_names:
            if normalized_name == unicodedata.normalize("NFC", identity_name).casefold():
                second_signal = bool(identity.bundle_ids or identity.package_ids)
                return f"display name {identity_name}", second_signal
        return None, False
