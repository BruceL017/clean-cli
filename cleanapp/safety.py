from __future__ import annotations

import os
from pathlib import Path


PROTECTED = {
    Path("/"), Path("/Applications"), Path("/Library"), Path("/System"), Path("/Users"),
    Path("/bin"), Path("/dev"), Path("/etc"), Path("/opt"), Path("/private"),
    Path("/sbin"), Path("/tmp"), Path("/usr"), Path("/var"), Path.home(),
    Path.home() / "Library", Path.home() / ".config", Path.home() / ".cache",
}


class UnsafePathError(ValueError):
    pass


def canonical(path: Path) -> Path:
    # abspath normalizes `..` without dereferencing the final symlink. Deletion
    # must unlink a symlink, never silently turn it into deletion of its target.
    return Path(os.path.abspath(os.path.expanduser(str(path))))


def validate_deletion(path: Path) -> Path:
    raw = str(path)
    if any(char in raw for char in "*?[]{}"):
        raise UnsafePathError(f"wildcards are not allowed: {path}")
    resolved = canonical(path)
    protected = {canonical(item) for item in PROTECTED}
    if resolved in protected:
        raise UnsafePathError(f"protected path: {resolved}")
    # Never touch Apple's system roots or a direct child of /usr.
    if resolved.is_relative_to(Path("/System")) or resolved.is_relative_to(Path("/usr")):
        raise UnsafePathError(f"system path: {resolved}")
    if len(resolved.parts) < 3:
        raise UnsafePathError(f"path is too broad: {resolved}")
    # Also validate the destination of an existing symlink. This allows safely
    # unlinking a specific link but rejects links aimed into protected roots.
    if resolved.is_symlink():
        target = resolved.resolve(strict=False)
        if target in protected or target.is_relative_to(Path("/System")) or target.is_relative_to(Path("/usr")):
            raise UnsafePathError(f"symlink targets a system path: {resolved} -> {target}")
    return resolved
