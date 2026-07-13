from __future__ import annotations

import fnmatch
import os
from pathlib import Path

import psutil

from .models import Analysis, Rule, Software
from .safety import UnsafePathError, validate_deletion


def expand_pattern(pattern: str) -> list[Path]:
    expanded = os.path.expandvars(os.path.expanduser(pattern))
    if not any(char in expanded for char in "*?["):
        return [Path(expanded)]
    candidate = Path(expanded)
    # Glob only within the explicit parent; safety validation is applied afterwards.
    parent = candidate
    while any(char in parent.name for char in "*?["):
        parent = parent.parent
    if not parent.is_dir():
        return []
    relative = str(candidate.relative_to(parent))
    return [path for path in parent.rglob("*") if fnmatch.fnmatch(str(path.relative_to(parent)), relative)]


def measure(paths: list[Path]) -> tuple[int, int, int]:
    files = directories = total = 0
    seen: set[Path] = set()
    for path in paths:
        try:
            if path in seen or not path.exists():
                continue
            seen.add(path)
            if path.is_symlink() or path.is_file():
                files += 1
                total += path.lstat().st_size
            elif path.is_dir():
                directories += 1
                for root, dirs, names in os.walk(path, followlinks=False):
                    directories += len(dirs)
                    for name in names:
                        child = Path(root, name)
                        files += 1
                        try:
                            total += child.lstat().st_size
                        except OSError:
                            pass
        except OSError:
            continue
    return files, directories, total


def permission_limited(paths: list[Path]) -> list[Path]:
    """Return paths whose parent directory is not writable by this process.

    Deleting a filesystem entry requires write and search permission on its
    parent. This is a preflight hint only: macOS ACLs and privacy controls can
    still reject an operation after this check.
    """
    limited: list[Path] = []
    for path in paths:
        parent = path.parent
        if not os.access(parent, os.W_OK | os.X_OK):
            limited.append(path)
    return limited


def matching_pids(rule: Rule | None, software: Software) -> list[int]:
    needles = [value.casefold() for value in (rule.kill if rule else [software.name]) if value]
    matched: list[int] = []
    excluded: set[int] = {os.getpid()}
    try:
        current = psutil.Process()
        excluded.update(parent.pid for parent in current.parents())
    except (psutil.AccessDenied, psutil.NoSuchProcess):
        pass
    for process in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if process.info["pid"] in excluded:
                continue
            # Compare process identity, not arbitrary user arguments. Otherwise
            # `cleanapp remove Claude` could match and terminate its own shell.
            cmdline = process.info.get("cmdline") or []
            identities = [process.info.get("name") or ""]
            identities.extend(Path(part).name for part in cmdline[:2])
            haystack = " ".join(identities).casefold()
            if any(needle in haystack for needle in needles):
                matched.append(process.info["pid"])
        except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
    return matched


class Analyzer:
    def analyze(self, software: Software, rule: Rule | None) -> Analysis:
        candidates = set(software.paths)
        if rule:
            for pattern in rule.path_patterns:
                candidates.update(expand_pattern(pattern))
        paths: list[Path] = []
        for candidate in candidates:
            try:
                safe = validate_deletion(candidate)
            except UnsafePathError:
                continue
            if safe.exists() or safe.is_symlink():
                paths.append(safe)
        paths.sort(key=lambda value: str(value).casefold())
        files, directories, total = measure(paths)
        return Analysis(
            software,
            rule,
            paths,
            matching_pids(rule, software),
            files,
            directories,
            total,
            permission_limited(paths),
        )
