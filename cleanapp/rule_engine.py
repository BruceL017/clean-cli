from __future__ import annotations

from importlib.resources import files
from pathlib import Path
import re

import yaml

from .models import Rule, Software


def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


class RuleEngine:
    def __init__(self, rules_dir: Path | None = None) -> None:
        self.rules_dir = rules_dir

    def load(self) -> list[Rule]:
        root = self.rules_dir or Path(str(files("cleanapp").joinpath("rules")))
        loaded: list[Rule] = []
        for path in sorted(root.glob("*.yaml")):
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            packages = {key: list(value or []) for key, value in (data.get("packages") or {}).items()}
            # Support the flat package syntax shown in the original design document.
            for key in ("brew", "cask", "npm", "pnpm", "pipx", "uv", "cargo", "go"):
                if data.get(key):
                    packages.setdefault(key, []).extend(data[key])
            loaded.append(Rule(
                slug=path.stem,
                name=data["name"],
                aliases=list(data.get("aliases") or []),
                kill=list(data.get("kill") or []),
                remove=list(data.get("remove") or []),
                cache=list(data.get("cache") or []),
                logs=list(data.get("logs") or []),
                launch=list(data.get("launch") or []),
                helpers=list(data.get("helpers") or []),
                packages=packages,
            ))
        return loaded

    @staticmethod
    def match(software: Software, rules: list[Rule]) -> Rule | None:
        candidates = {normalize(software.name), *(normalize(item) for item in software.identifiers)}
        best: tuple[int, Rule] | None = None
        for rule in rules:
            patterns = {normalize(item) for item in rule.patterns if item}
            scores = [len(pattern) for pattern in patterns for candidate in candidates
                      if pattern and (pattern == candidate or (len(pattern) >= 4 and pattern in candidate))]
            if scores and (best is None or max(scores) > best[0]):
                best = (max(scores), rule)
        return best[1] if best else None

