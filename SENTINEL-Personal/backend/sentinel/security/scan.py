"""Offline Trivy SBOM scanning and CVE finding lifecycle."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
from typing import Any

from sqlalchemy import Float, Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from sentinel.db import Base, UtcDateTime


class CveFindingRow(Base):
    """Persisted CVE finding per host & package (closed rather than deleted when fixed)."""

    __tablename__ = "cve_findings"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    host: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    app: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    package: Mapped[str] = mapped_column(Text, nullable=False)
    installed: Mapped[str] = mapped_column(Text, nullable=False)
    fixed: Mapped[str | None] = mapped_column(Text, nullable=True)
    cve: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    cvss: Mapped[float | None] = mapped_column(Float, nullable=True)
    first_seen: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    last_seen: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)


def parse_trivy_results(doc: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for res in doc.get("Results", []):
        for v in res.get("Vulnerabilities") or []:
            cvss_score: float | None = None
            cvss_map = v.get("CVSS") or {}
            for src_data in cvss_map.values():
                if isinstance(src_data, dict) and src_data.get("V3Score") is not None:
                    cvss_score = float(src_data["V3Score"])
                    break
            out.append(
                {
                    "cve": str(v.get("VulnerabilityID", "")),
                    "package": str(v.get("PkgName", "")),
                    "installed": str(v.get("InstalledVersion", "")),
                    "fixed": str(v.get("FixedVersion")) if v.get("FixedVersion") else None,
                    "severity": str(v.get("Severity", "UNKNOWN")).upper(),
                    "cvss": cvss_score,
                }
            )
    return out


def scan_sbom_file(sbom_path: Path, trivy_bin: str = "trivy", cache_dir: Path | None = None) -> list[dict[str, Any]]:
    cmd = [trivy_bin, "sbom", "--offline-scan", "--skip-db-update", "--format", "json"]
    if cache_dir is not None:
        cmd.extend(["--cache-dir", str(cache_dir)])
    cmd.append(str(sbom_path))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"trivy exited {proc.returncode}")
    doc = json.loads(proc.stdout or "{}")
    return parse_trivy_results(doc)


def trivy_db_age_days(cache_dir: Path, now: datetime) -> int | None:
    meta = cache_dir / "metadata.json"
    if not meta.is_file():
        meta = cache_dir / "db" / "metadata.json"
    if not meta.is_file():
        return None
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
        updated_raw = data.get("UpdatedAt")
        if not updated_raw:
            return None
        updated = datetime.fromisoformat(str(updated_raw).replace("Z", "+00:00"))
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        return max(0, int((now - updated).total_seconds() // 86400))
    except Exception:
        return None


def sync_host_findings(
    session: Session,
    host: str,
    app: str,
    findings: list[dict[str, Any]],
    now: datetime,
) -> None:
    existing = {
        r.id: r
        for r in session.scalars(select(CveFindingRow).where(CveFindingRow.host == host)).all()
    }
    seen_ids: set[str] = set()
    for f in findings:
        fid = hashlib.sha256(f"{host}:{f['package']}:{f['cve']}".encode("utf-8")).hexdigest()[:24]
        seen_ids.add(fid)
        row = existing.get(fid)
        if row is None:
            session.add(
                CveFindingRow(
                    id=fid,
                    host=host,
                    app=app,
                    package=f["package"],
                    installed=f["installed"],
                    fixed=f.get("fixed"),
                    cve=f["cve"],
                    severity=f["severity"],
                    cvss=f.get("cvss"),
                    first_seen=now,
                    last_seen=now,
                    closed_at=None,
                )
            )
        else:
            row.installed = f["installed"]
            row.fixed = f.get("fixed")
            row.severity = f["severity"]
            row.cvss = f.get("cvss")
            row.last_seen = now
            row.closed_at = None

    for fid, row in existing.items():
        if fid not in seen_ids and row.closed_at is None:
            row.closed_at = now
    session.commit()
