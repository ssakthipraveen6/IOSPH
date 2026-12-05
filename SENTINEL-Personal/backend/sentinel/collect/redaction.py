"""Shared log redaction rules (feeds both gateway OTTL and AI redactor)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

import yaml


@dataclass
class RedactionRule:
    name: str
    pattern: str
    enabled: bool = True

    def compile(self) -> re.Pattern[str]:
        return re.compile(self.pattern)


def load_redaction_rules(path: Path | None = None) -> list[RedactionRule]:
    target = path or (Path(__file__).resolve().parents[3] / "config" / "redaction.yaml")
    if not target.is_file():
        return []
    raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    return [RedactionRule(**item) for item in raw.get("rules", []) if item.get("enabled", True)]


def redact_text(text: str, rules: list[RedactionRule] | None = None) -> str:
    active = rules if rules is not None else load_redaction_rules()
    out = text
    for r in active:
        out = r.compile().sub(f"***{r.name}***", out)
    return out


MAX_RE2_REPEAT = 1000
_REPEAT = re.compile(r"\{(\d+)(?:,(\d*))?\}")


def check_re2_compatible(rule: RedactionRule) -> None:
    """Raise ValueError if the pattern would be rejected by the collector's Go RE2 engine."""
    for m in _REPEAT.finditer(rule.pattern):
        for part in m.groups():
            if part and int(part) > MAX_RE2_REPEAT:
                raise ValueError(f"redaction rule {rule.name}: repeat count {part} > {MAX_RE2_REPEAT} (RE2 limit)")
    for bad in ("(?<=", "(?<!", "(?=", "(?!"):
        if bad in rule.pattern:
            raise ValueError(f"redaction rule {rule.name}: look-around {bad} is not supported by RE2")
    if re.search(r"\\[1-9]", rule.pattern):
        raise ValueError(f"redaction rule {rule.name}: back-references are not supported by RE2")


def ottl_redaction_statements(rules: list[RedactionRule] | None = None) -> list[str]:
    """OTTL statements that mask every rule in the body and in string attributes.

    ``replace_all_patterns`` covers top-level string attributes; the parsed Avi
    record lives in the ``avi`` map attribute and is covered separately.
    """
    active = rules if rules is not None else load_redaction_rules()
    stmts: list[str] = []
    for r in active:
        check_re2_compatible(r)
        pat = r.pattern.replace("\\", "\\\\").replace('"', '\\"')
        repl = f"***{r.name}***"
        stmts.append(f'replace_pattern(body, "{pat}", "{repl}") where IsString(body)')
        stmts.append(f'replace_all_patterns(attributes, "value", "{pat}", "{repl}")')
        stmts.append(f'replace_all_patterns(attributes["avi"], "value", "{pat}", "{repl}") where IsMap(attributes["avi"])')
    return stmts
