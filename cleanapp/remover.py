from __future__ import annotations

import logging
from pathlib import Path
import shutil
import stat
import subprocess
import time

import psutil

from .models import Analysis, CleanupResult, ResidualCandidate, Source
from .residual_scanner import is_approved_residual_path
from .safety import UnsafePathError, validate_deletion

log = logging.getLogger("cleanapp.remover")

PACKAGE_COMMANDS = {
    "brew": ["brew", "uninstall", "{package}"],
    "cask": ["brew", "uninstall", "--cask", "{package}"],
    "npm": ["npm", "uninstall", "-g", "{package}"],
    "pnpm": ["pnpm", "remove", "-g", "{package}"],
    "pipx": ["pipx", "uninstall", "{package}"],
    "uv": ["uv", "tool", "uninstall", "{package}"],
    "cargo": ["cargo", "uninstall", "{package}"],
}


class Remover:
    def remove(self, analysis: Analysis, dry_run: bool = False) -> CleanupResult:
        started = time.monotonic()
        result = CleanupResult(analysis.software.name, dry_run)
        log.info("Cleanup started name=%s dry_run=%s paths=%d pids=%d", analysis.software.name, dry_run, len(analysis.paths), len(analysis.running_pids))
        if not dry_run:
            self._stop_processes(analysis.running_pids, result)
            self._remove_packages(analysis, result)
            # Applications first, then other paths; failures never abort the loop.
            ordered = sorted(analysis.paths, key=lambda p: (p.suffix.casefold() != ".app", str(p)))
            for path in ordered:
                self._remove_path(path, result)
        result.remaining_paths = [path for path in analysis.paths if path.exists() or path.is_symlink()]
        from .analyzer import matching_pids
        result.remaining_processes = matching_pids(analysis.rule, analysis.software)
        result.duration_seconds = time.monotonic() - started
        log.info(
            "Cleanup finished name=%s dry_run=%s files=%d directories=%d failures=%d remaining_paths=%d remaining_pids=%d duration=%.3f",
            result.name, dry_run, result.deleted_files, result.deleted_directories, len(result.failures),
            len(result.remaining_paths), len(result.remaining_processes), result.duration_seconds,
        )
        return result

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
            except (OSError, UnsafePathError) as exc:
                result.failures.append(f"delete {candidate.path}: {exc}")
                continue
            self._remove_path(safe, result)
        result.remaining_paths = [
            candidate.path
            for candidate in candidates
            if candidate.path.exists() or candidate.path.is_symlink()
        ]
        result.duration_seconds = time.monotonic() - started
        return result

    @staticmethod
    def _stop_processes(pids: list[int], result: CleanupResult) -> None:
        processes: list[psutil.Process] = []
        for pid in pids:
            try:
                process = psutil.Process(pid)
                process.terminate()
                processes.append(process)
            except (psutil.AccessDenied, psutil.NoSuchProcess) as exc:
                result.failures.append(f"stop PID {pid}: {exc}")
        _, alive = psutil.wait_procs(processes, timeout=3)
        for process in alive:
            try:
                process.kill()
            except (psutil.AccessDenied, psutil.NoSuchProcess) as exc:
                result.failures.append(f"kill PID {process.pid}: {exc}")
        _, survivors = psutil.wait_procs(alive, timeout=2)
        for process in survivors:
            result.failures.append(f"process PID {process.pid} is still running")
        result.stopped_processes = len(processes) - len(survivors)

    @staticmethod
    def _remove_packages(analysis: Analysis, result: CleanupResult) -> None:
        source_values = {source.value.casefold() for source in analysis.software.sources}
        packages_by_manager = dict(analysis.rule.packages) if analysis.rule else {}
        source_managers = {
            Source.HOMEBREW_FORMULA: "brew",
            Source.HOMEBREW_CASK: "cask",
            Source.NPM: "npm",
            Source.PNPM: "pnpm",
            Source.PIPX: "pipx",
            Source.UV: "uv",
            Source.CARGO: "cargo",
        }
        # Rules provide authoritative package IDs. For an unrecognized tool,
        # the provider's installed identifier is still sufficient for a normal
        # package-manager uninstall.
        for source, manager in source_managers.items():
            if source in analysis.software.sources and manager not in packages_by_manager:
                packages_by_manager[manager] = sorted(analysis.software.identifiers)
        for manager, packages in packages_by_manager.items():
            template = PACKAGE_COMMANDS.get(manager)
            if not template or not shutil.which(template[0]):
                continue
            # A rule may describe several install methods. Only invoke one detected for this item.
            if manager == "cask":
                detected = any("cask" in value for value in source_values)
            else:
                detected = any(manager in value for value in source_values)
            if not detected:
                continue
            for package in packages:
                command = [part.format(package=package) for part in template]
                try:
                    proc = subprocess.run(command, text=True, capture_output=True, timeout=120, check=False)
                    if proc.returncode == 0:
                        result.package_actions.append(" ".join(command))
                    else:
                        reason = proc.stderr.strip() or f"exit {proc.returncode}"
                        message = f"{' '.join(command)}: {reason}"
                        log.error(message)
                        result.failures.append(message)
                except (OSError, subprocess.SubprocessError) as exc:
                    message = f"{' '.join(command)}: {exc}"
                    log.error(message)
                    result.failures.append(message)

    @staticmethod
    def _remove_path(path: Path, result: CleanupResult) -> None:
        try:
            safe = validate_deletion(path)
            if safe.is_symlink() or safe.is_file():
                size = safe.lstat().st_size
                safe.unlink(missing_ok=True)
                log.info("Deleted file %s", safe)
                result.deleted_files += 1
                result.released_bytes += size
            elif safe.is_dir():
                from .analyzer import measure
                files, directories, size = measure([safe])
                shutil.rmtree(safe)
                log.info("Deleted directory %s", safe)
                result.deleted_files += files
                result.deleted_directories += directories
                result.released_bytes += size
        except (OSError, UnsafePathError) as exc:
            message = f"delete {path}: {exc}"
            log.error(message)
            result.failures.append(message)
