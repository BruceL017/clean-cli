from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class Source(str, Enum):
    APPLICATION = "Application"
    HOMEBREW_FORMULA = "Homebrew formula"
    HOMEBREW_CASK = "Homebrew cask"
    NPM = "npm"
    PNPM = "pnpm"
    PIPX = "pipx"
    UV = "uv tool"
    CARGO = "Cargo"
    GO = "Go"
    RULE = "Rule"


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


@dataclass(slots=True)
class Software:
    name: str
    sources: set[Source] = field(default_factory=set)
    identifiers: set[str] = field(default_factory=set)
    paths: set[Path] = field(default_factory=set)
    running: bool = False

    @property
    def source_label(self) -> str:
        return ", ".join(sorted(source.value for source in self.sources)) or "Unknown"


@dataclass(slots=True)
class Rule:
    slug: str
    name: str
    aliases: list[str] = field(default_factory=list)
    kill: list[str] = field(default_factory=list)
    remove: list[str] = field(default_factory=list)
    cache: list[str] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    launch: list[str] = field(default_factory=list)
    helpers: list[str] = field(default_factory=list)
    packages: dict[str, list[str]] = field(default_factory=dict)

    @property
    def patterns(self) -> list[str]:
        return [self.name, self.slug, *self.aliases, *(p for values in self.packages.values() for p in values)]

    @property
    def path_patterns(self) -> list[str]:
        return [*self.remove, *self.cache, *self.logs, *self.launch, *self.helpers]


@dataclass(slots=True)
class Analysis:
    software: Software
    rule: Rule | None
    paths: list[Path]
    running_pids: list[int]
    file_count: int
    directory_count: int
    total_bytes: int
    permission_limited_paths: list[Path] = field(default_factory=list)


@dataclass(slots=True)
class CleanupResult:
    name: str
    dry_run: bool
    deleted_files: int = 0
    deleted_directories: int = 0
    released_bytes: int = 0
    stopped_processes: int = 0
    package_actions: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    remaining_paths: list[Path] = field(default_factory=list)
    remaining_processes: list[int] = field(default_factory=list)
    duration_seconds: float = 0.0
