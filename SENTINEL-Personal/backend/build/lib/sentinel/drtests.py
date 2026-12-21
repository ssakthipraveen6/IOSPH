"""DR and restore tests of our tools, from the optional ``inventory/dr-tests.yaml``.

The team records each DR switchover or restore test there (date, RTO and RPO target and
what was achieved). The Leadership view shows the latest test per app and flags apps with
no passed test within ``max_age_days`` (default 180). No file means "not recorded yet".

    max_age_days: 180
    tests:
      - app: jenkins
        date: 2026-08-14
        kind: dr            # dr | restore
        passed: true
        rto_target_min: 240
        rto_actual_min: 190
        rpo_target_min: 60
        rpo_actual_min: 40
        notes: "Switched to site B, 32 agents reconnected"
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
import yaml

FILE_NAME = "dr-tests.yaml"


class DrTest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app: str
    date: date
    kind: Literal["dr", "restore"] = "dr"
    passed: bool = True
    rto_target_min: int | None = Field(default=None, ge=0)
    rto_actual_min: int | None = Field(default=None, ge=0)
    rpo_target_min: int | None = Field(default=None, ge=0)
    rpo_actual_min: int | None = Field(default=None, ge=0)
    notes: str = ""


class DrTestFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_age_days: int = Field(default=180, ge=1, le=3650)
    tests: list[DrTest] = Field(default_factory=list)


def load_dr_tests(dirs: list[Path]) -> tuple[DrTestFile | None, str | None, str | None]:
    """``(file, path, error)`` with the tests of every ``dr-tests.yaml`` in ``dirs`` merged
    (the stg_demo folder has its own). ``max_age_days`` comes from the first file. ``file``
    is None when no file exists or every file is invalid; ``error`` names a bad file."""
    merged: DrTestFile | None = None
    paths: list[str] = []
    errors: list[str] = []
    for d in dirs:
        p = Path(d) / FILE_NAME
        if not p.exists():
            continue
        try:
            raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            parsed = DrTestFile.model_validate(raw)
        except (yaml.YAMLError, ValidationError, OSError) as exc:
            errors.append(f"{p}: {exc}")
            continue
        paths.append(str(p))
        if merged is None:
            merged = parsed
        else:
            merged.tests.extend(parsed.tests)
    return merged, ", ".join(paths) or None, "; ".join(errors) or None


def dr_status(f: DrTestFile | None, apps: list[str], today: date | None = None) -> list[dict]:
    """Latest test per app, with ``ok`` = a passed test within max_age_days that met its targets."""
    today = today or datetime.now(timezone.utc).date()
    max_age = f.max_age_days if f else 180
    latest: dict[str, DrTest] = {}
    for t in (f.tests if f else []):
        if t.app in apps and (t.app not in latest or t.date > latest[t.app].date):
            latest[t.app] = t
    out = []
    for app in sorted(apps):
        t = latest.get(app)
        if t is None:
            out.append({"app": app, "date": None, "kind": None, "passed": None, "age_days": None,
                        "rto_target_min": None, "rto_actual_min": None, "rpo_target_min": None,
                        "rpo_actual_min": None, "met_targets": None, "ok": False,
                        "reason": "never tested (not in dr-tests.yaml)", "notes": ""})
            continue
        age = (today - t.date).days
        met = all(
            act is None or tgt is None or act <= tgt
            for act, tgt in ((t.rto_actual_min, t.rto_target_min), (t.rpo_actual_min, t.rpo_target_min))
        )
        ok = t.passed and met and age <= max_age
        reason = "" if ok else (
            "last test failed" if not t.passed else "missed RTO or RPO target" if not met else f"last test older than {max_age} days"
        )
        out.append({"app": app, "date": t.date.isoformat(), "kind": t.kind, "passed": t.passed, "age_days": age,
                    "rto_target_min": t.rto_target_min, "rto_actual_min": t.rto_actual_min,
                    "rpo_target_min": t.rpo_target_min, "rpo_actual_min": t.rpo_actual_min,
                    "met_targets": met, "ok": ok, "reason": reason, "notes": t.notes})
    return out
