from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
from typing import Callable

from .models import Software, Source

log = logging.getLogger("cleanapp.providers")


def _run(command: list[str], timeout: float = 12) -> subprocess.CompletedProcess[str] | None:
    if not shutil.which(command[0]):
        return None
    try:
        return subprocess.run(command, text=True, capture_output=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Provider command failed %s: %s", command, exc)
        return None


def applications() -> list[Software]:
    found: list[Software] = []
    for root in (Path("/Applications"), Path.home() / "Applications"):
        if not root.is_dir():
            continue
        try:
            entries = root.iterdir()
            for path in entries:
                if path.suffix.casefold() == ".app":
                    found.append(Software(path.stem, {Source.APPLICATION}, {path.stem}, {path}))
        except PermissionError as exc:
            log.warning("Cannot scan %s: %s", root, exc)
    return found


def homebrew() -> list[Software]:
    found: list[Software] = []
    for kind, source in (("formula", Source.HOMEBREW_FORMULA), ("cask", Source.HOMEBREW_CASK)):
        result = _run(["brew", "list", f"--{kind}", "-1"])
        if result and result.returncode == 0:
            found.extend(Software(line, {source}, {line}) for line in result.stdout.splitlines() if line.strip())
    return found


def _simple_lines(command: list[str], source: Source) -> list[Software]:
    result = _run(command)
    if not result or result.returncode != 0:
        return []
    return [Software(line.strip(), {source}, {line.strip()}) for line in result.stdout.splitlines() if line.strip()]


def npm() -> list[Software]:
    result = _run(["npm", "ls", "-g", "--depth=0", "--json"])
    if not result:
        return []
    try:
        names = (json.loads(result.stdout or "{}").get("dependencies") or {}).keys()
        return [Software(name, {Source.NPM}, {name}) for name in names]
    except (json.JSONDecodeError, AttributeError):
        log.warning("Could not parse npm output")
        return []


def pnpm() -> list[Software]:
    result = _run(["pnpm", "list", "-g", "--depth=0", "--json"])
    if not result:
        return []
    try:
        payload = json.loads(result.stdout or "[]")
        rows = payload if isinstance(payload, list) else [payload]
        names = {name for row in rows for key in ("dependencies", "devDependencies")
                 for name in (row.get(key) or {}).keys()}
        return [Software(name, {Source.PNPM}, {name}) for name in names]
    except (json.JSONDecodeError, AttributeError):
        log.warning("Could not parse pnpm output")
        return []


def pipx() -> list[Software]:
    result = _run(["pipx", "list", "--json"])
    if not result:
        return []
    try:
        names = (json.loads(result.stdout).get("venvs") or {}).keys()
        return [Software(name, {Source.PIPX}, {name}) for name in names]
    except (json.JSONDecodeError, AttributeError):
        return []


def uv() -> list[Software]:
    result = _run(["uv", "tool", "list"])
    if not result or result.returncode != 0:
        return []
    names = [line.split()[0] for line in result.stdout.splitlines()
             if line and not line[0].isspace() and not line.startswith("- ")]
    return [Software(name, {Source.UV}, {name}) for name in names]


def cargo() -> list[Software]:
    root = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo")) / "bin"
    ignored = {"cargo", "rustc", "rustdoc", "rustfmt", "rustup", "clippy-driver"}
    if not root.is_dir():
        return []
    return [Software(path.name, {Source.CARGO}, {path.name}, {path}) for path in root.iterdir()
            if path.is_file() and path.name not in ignored]


def go() -> list[Software]:
    roots: list[Path] = []
    gobin = os.environ.get("GOBIN")
    if gobin:
        roots.append(Path(gobin))
    gopath = os.environ.get("GOPATH")
    roots.append(Path(gopath).expanduser() / "bin" if gopath else Path.home() / "go/bin")
    found: list[Software] = []
    for root in dict.fromkeys(roots):
        if root.is_dir():
            found.extend(Software(path.name, {Source.GO}, {path.name}, {path})
                         for path in root.iterdir() if path.is_file())
    return found


PROVIDERS: dict[str, Callable[[], list[Software]]] = {
    "Applications": applications,
    "Homebrew": homebrew,
    "npm": npm,
    "pnpm": pnpm,
    "pipx": pipx,
    "uv": uv,
    "Cargo": cargo,
    "Go": go,
}
