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
