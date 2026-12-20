"""Read-only Jenkins agent script parser (`agent.bat` / `agent.sh`).

Extracts ONLY `-url`/`-jnlpUrl`/`JENKINS_URL=`, `-name`, and optional `-workDir`.
The `-secret` value and any other tokens are NEVER captured into a variable, logged, or returned.
"""
from __future__ import annotations

from pathlib import Path
import re

_URL_RE = re.compile(r"(?:-url|-jnlpUrl)\s+[\"']?(https?://[^\s\"']+)[\"']?", re.IGNORECASE)
_ENV_URL_RE = re.compile(r"\bJENKINS_URL=[\"']?(https?://[^\s\"']+)[\"']?", re.IGNORECASE)
_NAME_RE = re.compile(r"-name\s+[\"']?([^\s\"']+)[\"']?", re.IGNORECASE)
_WORKDIR_RE = re.compile(r"-workDir\s+[\"']?([^\s\"']+)[\"']?", re.IGNORECASE)


def parse_agent_script(text: str) -> dict[str, str]:
    """Extract safe non-secret fields from a Jenkins agent launch script."""
    out: dict[str, str] = {}
    m_url = _URL_RE.search(text) or _ENV_URL_RE.search(text)
    if m_url:
        out["controller_url"] = m_url.group(1).rstrip("/")
    m_name = _NAME_RE.search(text)
    if m_name:
        out["agent"] = m_name.group(1)
    m_wd = _WORKDIR_RE.search(text)
    if m_wd:
        out["work_dir"] = m_wd.group(1)
    return out


def check_jenkins_agent_files(paths: list[str]) -> list[dict[str, object]]:
    """Inspect configured script paths; return safe metadata with ``file_ok`` flag."""
    results: list[dict[str, object]] = []
    for raw in paths:
        p = Path(raw)
        try:
            content = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            results.append({"path": raw, "file_ok": 0})
            continue
        parsed = parse_agent_script(content)
        results.append({"path": raw, "file_ok": 1, **parsed})
    return results
