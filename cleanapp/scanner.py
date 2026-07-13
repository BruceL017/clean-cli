from __future__ import annotations

import logging
import re

import psutil

from .models import Software
from .providers import PROVIDERS
from .rule_engine import RuleEngine, normalize

log = logging.getLogger("cleanapp.scanner")


def _display_name(value: str) -> str:
    plain = value.rsplit("/", 1)[-1]
    return re.sub(r"[-_]+", " ", plain).strip()


def running_names() -> set[str]:
    names: set[str] = set()
    for process in psutil.process_iter(["name", "cmdline"]):
        try:
            if process.info["name"]:
                names.add(normalize(process.info["name"]))
            cmdline = process.info.get("cmdline") or []
            if cmdline:
                names.add(normalize(cmdline[0].rsplit("/", 1)[-1]))
        except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
    return names


class Scanner:
    def scan(self, include_running: bool = True) -> list[Software]:
        log.info("Starting scan across %d providers", len(PROVIDERS))
        merged: dict[str, Software] = {}
        for provider_name, provider in PROVIDERS.items():
            try:
                items = provider()
            except Exception as exc:  # A broken optional provider must not stop scanning.
                log.exception("Provider %s failed: %s", provider_name, exc)
                continue
            log.info("Provider %s returned %d items", provider_name, len(items))
            for item in items:
                keys = {normalize(item.name), *(normalize(identifier) for identifier in item.identifiers)}
                existing_key = next((key for key in keys if key in merged), None)
                if existing_key:
                    current = merged[existing_key]
                    current.sources.update(item.sources)
                    current.identifiers.update(item.identifiers)
                    current.paths.update(item.paths)
                    for key in keys:
                        merged[key] = current
                else:
                    item.name = _display_name(item.name)
                    for key in keys:
                        merged[key] = item
        unique = list({id(value): value for value in merged.values()}.values())
        # Exact identifiers deduplicate most entries. Rules bridge known aliases
        # such as the iTerm.app bundle and the Homebrew `iterm2` cask.
        rules = RuleEngine().load()
        by_rule: dict[str, Software] = {}
        consolidated: list[Software] = []
        for software in unique:
            rule = RuleEngine.match(software, rules)
            if not rule:
                consolidated.append(software)
                continue
            current = by_rule.get(rule.slug)
            if current:
                current.sources.update(software.sources)
                current.identifiers.update(software.identifiers)
                current.paths.update(software.paths)
            else:
                software.name = rule.name
                by_rule[rule.slug] = software
                consolidated.append(software)
        if include_running:
            active = running_names()
            for software in consolidated:
                tokens = {normalize(software.name), *(normalize(i) for i in software.identifiers)}
                software.running = any(token and (token == process or (len(token) >= 4 and token in process))
                                       for token in tokens for process in active)
        result = sorted(consolidated, key=lambda item: item.name.casefold())
        log.info("Scan completed with %d unique items", len(result))
        return result
