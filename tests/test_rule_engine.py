from pathlib import Path

from cleanapp.models import Software, Source
from cleanapp.rule_engine import RuleEngine


def test_bundled_rules_meet_definition_of_done() -> None:
    rules = RuleEngine().load()
    assert len(rules) >= 10
    assert all(rule.name and rule.path_patterns for rule in rules)


def test_matches_installed_identifier() -> None:
    software = Software("anthropic ai claude code", {Source.NPM}, {"@anthropic-ai/claude-code"})
    rule = RuleEngine.match(software, RuleEngine().load())
    assert rule is not None
    assert rule.slug == "claude"

