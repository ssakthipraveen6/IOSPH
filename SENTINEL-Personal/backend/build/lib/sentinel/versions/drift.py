from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal
import yaml

from sentinel.inventory.models import TargetVersion


@dataclass
class VersionItem:
    app: str
    role: str
    category: str
    host: str
    version: str


@dataclass
class DriftFinding:
    host: str
    category: str
    version: str
    expected: str
    reasons: list[str] = field(default_factory=list)


@dataclass
class CertInfo:
    fingerprint: str
    subject: str
    days_left: float
    location: str
    sig_alg: str = "sha256"
    tls_version: str = "TLS 1.3"
    app: str = ""
    host: str = ""


def drift(items: list[VersionItem], targets: list[TargetVersion]) -> list[DriftFinding]:
    """Detect peer drift (Rule A) and target drift (Rule B), deduplicated per host+category."""
    by_group: dict[tuple[str, str, str], list[VersionItem]] = defaultdict(list)
    for it in items:
        by_group[(it.app, it.role, it.category)].append(it)

    majority: dict[tuple[str, str, str], str] = {}
    for key, grp in by_group.items():
        counts = Counter(x.version for x in grp)
        majority[key] = counts.most_common(1)[0][0]

    findings: dict[tuple[str, str], DriftFinding] = {}

    for it in items:
        maj = majority[(it.app, it.role, it.category)]
        if it.version != maj:
            f = findings.setdefault(
                (it.host, it.category),
                DriftFinding(it.host, it.category, it.version, maj, []),
            )
            if "peer_drift" not in f.reasons:
                f.reasons.append("peer_drift")

        for t in targets:
            if t.category == it.category and (t.role is None or t.role == it.role):
                if it.version != t.version:
                    f = findings.setdefault(
                        (it.host, it.category),
                        DriftFinding(it.host, it.category, it.version, t.version, []),
                    )
                    f.expected = t.version
                    if "target_drift" not in f.reasons:
                        f.reasons.append("target_drift")

    return list(findings.values())


def load_eol_table(path: Path | None = None) -> dict[str, dict[str, date]]:
    p = path or (Path(__file__).resolve().parents[3] / "inventory" / "versions" / "eol.yaml")
    if not p.exists():
        return {}
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return {
        cat: {ver: date.fromisoformat(str(d)) for ver, d in vers.items()}
        for cat, vers in raw.items()
    }


def eol(
    category: str,
    version: str,
    today: date,
    table: dict[str, dict[str, date]] | None = None,
) -> Literal["ok", "near", "past"]:
    tbl = table if table is not None else load_eol_table()
    dt = tbl.get(category, {}).get(version)
    if dt is None:
        return "ok"
    days = (dt - today).days
    if days < 0:
        return "past"
    if days <= 180:
        return "near"
    return "ok"


def dedupe_certs(certs: list[CertInfo]) -> list[dict]:
    """Deduplicate certificates by fingerprint and flag SHA-1/MD5 signatures or TLS 1.0/1.1."""
    by_fp: dict[str, dict] = {}
    for c in certs:
        alg = c.sig_alg.lower()
        weak = "sha1" in alg or "md5" in alg or c.tls_version in ("TLS 1.0", "TLS 1.1")
        entry = by_fp.get(c.fingerprint)
        if entry is None:
            by_fp[c.fingerprint] = {
                "fingerprint": c.fingerprint,
                "subject": c.subject,
                "days_left": c.days_left,
                "locations": [c.location],
                "weak": weak,
                "apps": [c.app] if c.app else [],
                "hosts": [c.host] if c.host else [],
            }
        else:
            if c.location not in entry["locations"]:
                entry["locations"].append(c.location)
            if c.app and c.app not in entry["apps"]:
                entry["apps"].append(c.app)
            if c.host and c.host not in entry["hosts"]:
                entry["hosts"].append(c.host)
            entry["subject"] = entry["subject"] or c.subject
            entry["days_left"] = min(entry["days_left"], c.days_left)
            entry["weak"] = entry["weak"] or weak
    return sorted(by_fp.values(), key=lambda x: x["days_left"])
