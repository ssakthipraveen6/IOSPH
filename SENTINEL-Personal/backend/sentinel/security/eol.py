"""End-of-life (EOL) version checker against offline versions/eol.yaml."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml


def load_eol_map(path: Path | None = None) -> dict[str, dict[str, str]]:
    target = path or (Path(__file__).resolve().parents[3] / "inventory" / "versions" / "eol.yaml")
    if not target.is_file():
        return {}
    return yaml.safe_load(target.read_text(encoding="utf-8")) or {}


def check_eol(product: str, version: str, eol_map: dict[str, dict[str, str]], now: datetime) -> dict[str, Any]:
    prod_map = eol_map.get(product.lower(), {})
    major = str(version).split(".", 1)[0]
    eol_date_str = prod_map.get(version) or prod_map.get(major)
    if not eol_date_str:
        return {"product": product, "version": version, "eol": False, "eol_date": None}
    eol_dt = datetime.fromisoformat(str(eol_date_str)).replace(tzinfo=timezone.utc)
    return {
        "product": product,
        "version": version,
        "eol": now >= eol_dt,
        "eol_date": str(eol_date_str),
    }
