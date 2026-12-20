"""Repository hygiene checks: sensitive and generated paths must be gitignored."""
from __future__ import annotations

import fnmatch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GITIGNORE = ROOT / ".gitignore"

REQUIRED_IGNORED = [
    "dist-bundle/sentinel.zip",
    "infra/pre-req/03-clickhouse-rhel/rpms/clickhouse.rpm",
    "config/secrets.local.env",
    "config/sentinel.env",
    "backend/sentinel.env",
    "backend/sentinel.dev.env",
    "config/local-users.yaml",
    "backend/.venv/lib/python.py",
    "backend/sentinel/__pycache__/main.pyc",
    "backend/sentinel/main.pyc",
    "backend/sentinel_dev.db",
    "backend/build/lib/x.py",
    "backend/sentinel.egg-info/PKG-INFO",
    "probe-state.json",
    "frontend/test-results/report.json",
    "frontend/dist/index.html",
    "logs/api.log",
]


def _load_patterns() -> list[str]:
    patterns: list[str] = []
    for raw in GITIGNORE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        patterns.append(line)
    return patterns


def _matches_gitignore(rel_path: str, patterns: list[str]) -> bool:
    norm = rel_path.replace("\\", "/").lstrip("/")
    name = norm.rsplit("/", 1)[-1]
    parts = norm.split("/")
    for pat in patterns:
        rooted = pat.startswith("/")
        p = pat.lstrip("/")
        if p.endswith("/"):
            dir_pat = p.rstrip("/")
            if dir_pat.startswith("**/"):
                sub = dir_pat[3:]
                if any(fnmatch.fnmatch(part, sub) for part in parts[:-1]):
                    return True
            else:
                if fnmatch.fnmatch(norm, dir_pat) or fnmatch.fnmatch(norm, dir_pat + "/*"):
                    return True
        elif p.startswith("**/"):
            sub = p[3:]
            if fnmatch.fnmatch(norm, p) or fnmatch.fnmatch(name, sub) or sub in parts:
                return True
        elif "/" in p:
            if fnmatch.fnmatch(norm, p):
                return True
        else:
            if rooted and (norm == p or norm.startswith(p + "/")):
                return True
            if not rooted and (fnmatch.fnmatch(name, p) or any(fnmatch.fnmatch(part, p) for part in parts[:-1])):
                return True
    return False


def test_required_paths_are_gitignored():
    assert GITIGNORE.is_file(), "Root .gitignore is missing"
    patterns = _load_patterns()
    missing = [p for p in REQUIRED_IGNORED if not _matches_gitignore(p, patterns)]
    assert not missing, f"Paths not matched by root .gitignore: {missing}"
