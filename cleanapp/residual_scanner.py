from __future__ import annotations

from dataclasses import dataclass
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

EMBEDDED_BUNDLE_ROOTS = (
    ("Contents/Frameworks", ".app"),
    ("Contents/XPCServices", ".xpc"),
    ("Contents/PlugIns", ".appex"),
    ("Contents/Library/LoginItems", ".app"),
)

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
    ".local",
    ".config",
    ".cache",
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


@dataclass(frozen=True, slots=True)
class _ApprovedRoot:
    display: Path
    physical: Path
    aliases: frozenset[Path]
    system_level: bool
    kinds: frozenset[str]


def _absolute(path: Path) -> Path:
    return Path(os.path.abspath(os.path.expanduser(str(path))))


def _path_key(path: Path) -> str:
    return unicodedata.normalize("NFC", str(path)).casefold()


def _same_or_below(path: Path, root: Path) -> bool:
    path_parts = tuple(
        unicodedata.normalize("NFC", part).casefold() for part in path.parts
    )
    root_parts = tuple(
        unicodedata.normalize("NFC", part).casefold() for part in root.parts
    )
    return path_parts[:len(root_parts)] == root_parts


def _physical(path: Path) -> Path:
    return Path(os.path.realpath(_absolute(path)))


def _is_system_protected_root(path: Path) -> bool:
    return _same_or_below(path, Path("/System")) or _same_or_below(path, Path("/usr"))


def _name_in(name: str, values: set[str]) -> bool:
    normalized = unicodedata.normalize("NFC", name).casefold()
    return normalized in {
        unicodedata.normalize("NFC", value).casefold() for value in values
    }


def _root_specs(
    home: Path,
    system_roots: tuple[Path, ...],
) -> tuple[_ApprovedRoot, ...]:
    roots: list[tuple[Path, bool, str]] = [
        (home / "Library" / relative, False, f"library:{relative}")
        for relative in USER_LIBRARY_ROOTS
    ]
    for variable, default in XDG_ROOTS.items():
        configured = os.environ.get(variable)
        root = Path(configured).expanduser() if configured else home / default
        roots.append((root, False, f"xdg:{variable}"))
    roots.extend((
        (home / ".local/bin", False, "local-bin"),
        (home, False, "home"),
    ))
    roots.extend((root, True, "system") for root in system_roots)

    merged: dict[str, tuple[Path, Path, set[Path], bool, set[str]]] = {}
    order: list[str] = []
    for root, system_level, kind in roots:
        lexical = _absolute(root)
        physical = _physical(lexical)
        if _is_system_protected_root(physical):
            continue
        key = _path_key(physical)
        current = merged.get(key)
        if current is None:
            merged[key] = (lexical, physical, {lexical}, system_level, {kind})
            order.append(key)
            continue
        display, canonical, aliases, current_system_level, kinds = current
        aliases.add(lexical)
        kinds.add(kind)
        merged[key] = (
            display,
            canonical,
            aliases,
            current_system_level or system_level,
            kinds,
        )
    return tuple(
        _ApprovedRoot(
            merged[key][0],
            merged[key][1],
            frozenset(merged[key][2]),
            merged[key][3],
            frozenset(merged[key][4]),
        )
        for key in order
    )


def _contains_approved_root(path: Path, roots: tuple[_ApprovedRoot, ...]) -> bool:
    return any(
        _same_or_below(alias, path)
        for root in roots
        for alias in root.aliases
    )


def _bundle_paths(software: Software, rule: Rule | None) -> set[Path]:
    paths = set(software.paths)
    if rule:
        for pattern in rule.path_patterns:
            paths.update(expand_pattern(pattern))
    return {path for path in paths if path.suffix.casefold() == ".app" and path.is_dir()}


def _read_bundle_info(info_path: Path) -> dict[object, object] | None:
    try:
        payload = plistlib.loads(info_path.read_bytes())
    except (OSError, plistlib.InvalidFileException):
        return None
    return payload if isinstance(payload, dict) else None


def _bundle_id(payload: dict[object, object]) -> str | None:
    value = payload.get("CFBundleIdentifier")
    return value if isinstance(value, str) and value else None


def _is_linked_bundle_id(bundle_id: str, main_bundle_id: str) -> bool:
    return bundle_id == main_bundle_id or any(
        bundle_id.startswith(main_bundle_id + boundary)
        for boundary in (".", "-", "_")
    )


def _add_bundle_metadata(
    payload: dict[object, object],
    names: set[str],
    executables: set[str],
    bundle_ids: set[str],
) -> None:
    bundle_id = _bundle_id(payload)
    if bundle_id:
        bundle_ids.add(bundle_id)
    for key in ("CFBundleName", "CFBundleDisplayName"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            names.add(value)
    executable = payload.get("CFBundleExecutable")
    if isinstance(executable, str) and executable:
        executables.add(executable)


def capture_identity(software: Software, rule: Rule | None) -> ResidualIdentity:
    names = {software.name, *software.identifiers}
    package_ids = set(software.identifiers) if software.sources & PACKAGE_SOURCES else set()
    executables = {path.name for path in software.paths if path.is_file() or path.is_symlink()}
    bundle_ids: set[str] = set()
    owned_paths = {_absolute(path) for path in software.paths}

    if rule:
        names.update((rule.name, rule.slug, *rule.aliases))
        executables.update(rule.kill)
        package_ids.update(package for values in rule.packages.values() for package in values)
        for pattern in rule.path_patterns:
            owned_paths.update(
                _absolute(path)
                for path in expand_pattern(pattern)
                if path.exists() or path.is_symlink()
            )

    for app in _bundle_paths(software, rule):
        main_payload = _read_bundle_info(app / "Contents/Info.plist")
        if main_payload is None:
            continue
        main_bundle_id = _bundle_id(main_payload)
        _add_bundle_metadata(main_payload, names, executables, bundle_ids)
        if main_bundle_id is None:
            continue
        for relative, suffix in EMBEDDED_BUNDLE_ROOTS:
            root = app / relative
            try:
                children = list(root.iterdir())
            except OSError:
                continue
            for child in children:
                if child.suffix.casefold() != suffix:
                    continue
                payload = _read_bundle_info(child / "Contents/Info.plist")
                if payload is None:
                    continue
                bundle_id = _bundle_id(payload)
                if bundle_id and _is_linked_bundle_id(bundle_id, main_bundle_id):
                    _add_bundle_metadata(payload, names, executables, bundle_ids)

    return ResidualIdentity(
        frozenset(value for value in names if value),
        frozenset(bundle_ids),
        frozenset(value for value in package_ids if value),
        frozenset(value for value in executables if value),
        frozenset(software.sources),
        frozenset(owned_paths),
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
    if _name_in(root.name, PLATFORM_MANAGED_ROOT_NAMES):
        return True
    root_text = unicodedata.normalize("NFC", str(root)).casefold()
    return any(
        root_text.endswith(unicodedata.normalize("NFC", suffix).casefold())
        for suffix in PLATFORM_MANAGED_SYSTEM_SUFFIXES
    )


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
        or ("system" in kinds and root.name.casefold() == "caches")
    )


def _is_excluded(path: Path, root: Path, kinds: frozenset[str]) -> bool:
    if (
        "home" in kinds
        and _name_in(path.name, PROTECTED_HOME_ENTRIES | SHARED_HOME_ENTRIES)
    ):
        return True
    if (
        _is_cache_root(root, kinds)
        and _name_in(path.name, SHARED_CACHE_ENTRIES | SHARED_LIBRARY_CACHE_ENTRIES)
    ):
        return True
    return False


def _contains_path(parent: Path, child: Path) -> bool:
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return parent != child


def _collapse_candidates(
    confirmed: list[ResidualCandidate],
    review_only: list[ResidualCandidate],
) -> tuple[list[ResidualCandidate], list[ResidualCandidate]]:
    confirmed_paths = {candidate.path for candidate in confirmed}
    return (
        [
            candidate for candidate in confirmed
            if not any(
                _contains_path(parent, candidate.path)
                for parent in confirmed_paths
            )
        ],
        [
            candidate for candidate in review_only
            if not any(
                _contains_path(parent, candidate.path)
                for parent in confirmed_paths
            )
        ],
    )


def _physical_directory_contains_approved_root(
    path: Path,
    metadata: os.stat_result,
    roots: tuple[_ApprovedRoot, ...],
) -> bool:
    if not stat.S_ISDIR(metadata.st_mode):
        return False
    physical = _physical(path)
    return any(_same_or_below(root.physical, physical) for root in roots)


def _exact_owned_path(path: Path, owned_paths: frozenset[Path]) -> bool:
    path_key = _path_key(_absolute(path))
    return any(path_key == _path_key(_absolute(owned)) for owned in owned_paths)


def _symlink_target_is_owned(path: Path, owned_paths: frozenset[Path]) -> bool:
    try:
        raw_target = os.readlink(path)
    except OSError:
        return False
    target = Path(raw_target)
    if not target.is_absolute():
        target = path.parent / target
    target = _absolute(target)
    return any(_same_or_below(target, _absolute(owned)) for owned in owned_paths)


def is_approved_residual_path(path: Path) -> bool:
    """Return whether *path* is exactly one level below an approved scan root."""
    candidate = _absolute(path)
    home = _absolute(Path.home())
    roots = _root_specs(home, SYSTEM_ROOTS)
    parent_key = _path_key(candidate.parent)
    physical_parent_key = _path_key(_physical(candidate.parent))
    root = next(
        (
            item
            for item in roots
            if physical_parent_key == _path_key(item.physical)
            and any(parent_key == _path_key(alias) for alias in item.aliases)
        ),
        None,
    )
    if root is None:
        return False

    if _contains_approved_root(candidate, roots):
        return False
    try:
        metadata = candidate.lstat()
    except OSError:
        return False
    if _physical_directory_contains_approved_root(candidate, metadata, roots):
        return False

    if "home" in root.kinds:
        return (
            candidate.name.startswith(".")
            and not _name_in(
                candidate.name,
                PROTECTED_HOME_ENTRIES | SHARED_HOME_ENTRIES,
            )
        )
    if _is_excluded(candidate, root.physical, root.kinds):
        return False
    if _is_platform_managed(root.physical, root.kinds):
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

    def _roots(self) -> tuple[_ApprovedRoot, ...]:
        return _root_specs(self.home, self.system_roots)

    def scan(self, identity: ResidualIdentity) -> ResidualScan:
        result = ResidualScan()
        roots = self._roots()
        for root in roots:
            try:
                children = list(root.display.iterdir())
            except FileNotFoundError:
                continue
            except OSError:
                if root.display not in result.inaccessible_roots:
                    result.inaccessible_roots.append(root.display)
                continue

            for path in children:
                if _is_excluded(path, root.physical, root.kinds):
                    continue
                if _contains_approved_root(path, roots):
                    continue
                try:
                    metadata = path.lstat()
                except OSError:
                    if root.display not in result.inaccessible_roots:
                        result.inaccessible_roots.append(root.display)
                    continue
                evidence, confirmed = self._match(path, metadata, root.kinds, identity)
                if evidence is None:
                    continue
                if _physical_directory_contains_approved_root(path, metadata, roots):
                    continue
                candidate = ResidualCandidate(
                    path,
                    evidence,
                    root.system_level,
                    metadata.st_dev,
                    metadata.st_ino,
                    stat.S_IFMT(metadata.st_mode),
                )
                if confirmed and not _is_platform_managed(root.physical, root.kinds):
                    result.confirmed.append(candidate)
                else:
                    result.review_only.append(candidate)

        result.confirmed, result.review_only = _collapse_candidates(
            result.confirmed,
            result.review_only,
        )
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
                if stat.S_ISLNK(metadata.st_mode):
                    owned = _symlink_target_is_owned(path, identity.owned_paths)
                else:
                    owned = _exact_owned_path(path, identity.owned_paths)
                return f"executable {name}", owned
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
