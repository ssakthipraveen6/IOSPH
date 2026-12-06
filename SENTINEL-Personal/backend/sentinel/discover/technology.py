"""Technology detection from observed host process executable names."""
from __future__ import annotations

from pathlib import Path
import yaml

DEFAULT_TECH_RULES: dict[str, list[str]] = {
    "java": ["java", "java.exe", "javaw.exe"],
    "postgres": ["postgres", "postgres.exe"],
    "nginx": ["nginx", "nginx.exe"],
    "httpd": ["httpd", "apache2"],
    "tomcat": ["tomcat", "catalina"],
    "node": ["node", "node.exe"],
    "python": ["python", "python3", "python.exe"],
    "dotnet": ["dotnet", "dotnet.exe", "w3wp.exe"],
    "sqlservr": ["sqlservr", "sqlservr.exe"],
    "oracle": ["oracle", "tnslsnr"],
}


def load_technologies_file(path: Path) -> dict[str, list[str]]:
    if not path.exists():
        return dict(DEFAULT_TECH_RULES)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return dict(DEFAULT_TECH_RULES)
    out: dict[str, list[str]] = {}
    for tech, procs in raw.items():
        if isinstance(procs, list):
            out[str(tech)] = [str(p).lower() for p in procs]
    return out or dict(DEFAULT_TECH_RULES)


def detect(process_names: list[str], rules: dict[str, list[str]] | None = None) -> list[str]:
    """Return sorted technology names matched by ``process_names``."""
    table = rules or DEFAULT_TECH_RULES
    lowered = {p.lower().rsplit("/", 1)[-1].rsplit("\\", 1)[-1] for p in process_names if p}
    found: list[str] = []
    for tech, candidates in table.items():
        cand_set = {c.lower() for c in candidates}
        if lowered & cand_set:
            found.append(tech)
    return sorted(found)
