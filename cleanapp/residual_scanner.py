from __future__ import annotations

import os
from pathlib import Path
import plistlib
import stat
import unicodedata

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


def _is_platform_managed(root: Path, kind: str) -> bool:
    if kind.startswith("library:"):
        return kind.removeprefix("library:") in PLATFORM_MANAGED_USER_ROOTS
    if kind != "system":
        return False
    root_text = str(root)
    return any(root_text.endswith(suffix) for suffix in PLATFORM_MANAGED_SYSTEM_SUFFIXES)


class ResidualScanner:
    def __init__(
        self,
        home: Path | None = None,
        system_roots: tuple[Path, ...] | None = None,
    ) -> None:
        self.home = home or Path.home()
        self.system_roots = SYSTEM_ROOTS if system_roots is None else system_roots

    def _roots(self) -> tuple[tuple[Path, bool, str], ...]:
        roots: list[tuple[Path, bool, str]] = [
            (self.home / "Library" / relative, False, f"library:{relative}")
            for relative in USER_LIBRARY_ROOTS
        ]
        for variable, default in XDG_ROOTS.items():
            configured = os.environ.get(variable)
            root = Path(configured).expanduser() if configured else self.home / default
            roots.append((root, False, "xdg"))
        roots.extend((
            (self.home / ".local/bin", False, "local-bin"),
            (self.home, False, "home"),
        ))
        roots.extend((root, True, "system") for root in self.system_roots)

        unique: list[tuple[Path, bool, str]] = []
        seen: set[Path] = set()
        for root in roots:
            if root[0] not in seen:
                seen.add(root[0])
                unique.append(root)
        return tuple(unique)

    def scan(self, identity: ResidualIdentity) -> ResidualScan:
        result = ResidualScan()
        for root, system_level, kind in self._roots():
            try:
                children = list(root.iterdir())
            except (FileNotFoundError, NotADirectoryError, PermissionError):
                continue

            for path in children:
                try:
                    metadata = path.lstat()
                except OSError:
                    continue
                evidence, confirmed = self._match(path, metadata, kind, identity)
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
                if confirmed and not _is_platform_managed(root, kind):
                    result.confirmed.append(candidate)
                else:
                    result.review_only.append(candidate)

        result.confirmed.sort(key=lambda candidate: str(candidate.path).casefold())
        result.review_only.sort(key=lambda candidate: str(candidate.path).casefold())
        return result

    def _match(
        self,
        path: Path,
        metadata: os.stat_result,
        kind: str,
        identity: ResidualIdentity,
    ) -> tuple[str | None, bool]:
        name = path.name
        package_names = identity.package_ids | frozenset(
            package_id.rsplit("/", 1)[-1] for package_id in identity.package_ids
        )
        if kind == "local-bin":
            is_executable = stat.S_ISREG(metadata.st_mode) and bool(metadata.st_mode & 0o111)
            if name in identity.executables and (is_executable or stat.S_ISLNK(metadata.st_mode)):
                return f"executable {name}", True
            return None, False

        if kind == "home":
            if not name.startswith("."):
                return None, False
            display_name = _human_basename(name)
            for identity_name in identity.names - package_names:
                if display_name == unicodedata.normalize("NFC", identity_name).casefold():
                    second_signal = bool(identity.bundle_ids or identity.package_ids)
                    return f"display name {identity_name}", second_signal and len(display_name) >= 3
            return None, False

        bundle_evidence = _bundle_evidence(name, identity.bundle_ids)
        if bundle_evidence:
            return bundle_evidence, True

        normalized_name = _human_basename(name)
        if kind == "xdg" or kind.startswith("library:") or kind == "system":
            for package_id in identity.package_ids:
                package_leaf = package_id.rsplit("/", 1)[-1]
                if name in {package_id, package_leaf}:
                    return f"package identifier {package_id}", True

        for identity_name in identity.names - package_names:
            if normalized_name == unicodedata.normalize("NFC", identity_name).casefold():
                second_signal = bool(identity.bundle_ids or identity.package_ids)
                return f"display name {identity_name}", second_signal
        return None, False
