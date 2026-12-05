"""Generate example Excel dashboard workbooks for jenkins and artifactory."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook


def _write_jenkins(out_dir: Path) -> Path:
    wb = Workbook()

    ws_builds = wb.active
    ws_builds.title = "Builds"
    ws_builds.append(["day", "passed", "failed", "env"])
    start = date(2026, 11, 1)
    for i in range(30):
        d = start + timedelta(days=i)
        ws_builds.append([d, 110 + (i % 7) * 5, 2 + (i % 4), "prod"])
    for i in range(10):
        d = start + timedelta(days=20 + i)
        ws_builds.append([d, 35 + (i % 5) * 3, 1 + (i % 3), "staging"])

    ws_jobs = wb.create_sheet("Jobs")
    ws_jobs.append(["job", "runs", "failed", "avg_minutes"])
    jobs = [
        ("deploy-api", 140, 14, 18.5),
        ("build-ui", 220, 11, 9.2),
        ("integration-suite", 95, 9, 27.4),
        ("db-migrate", 45, 7, 12.0),
        ("nightly-scan", 30, 6, 34.1),
        ("mobile-ios", 60, 5, 22.8),
        ("mobile-android", 64, 4, 19.6),
        ("billing-worker", 180, 4, 6.4),
        ("auth-service", 155, 3, 5.1),
        ("gateway-proxy", 130, 3, 4.8),
        ("search-indexer", 85, 2, 14.3),
        ("report-pdf", 40, 2, 11.7),
        ("docs-site", 75, 1, 2.3),
        ("lint-check", 310, 1, 1.8),
        ("tag-release", 28, 0, 3.0),
    ]
    for row in jobs:
        ws_jobs.append(list(row))

    ws_charts = wb.create_sheet("_charts")
    ws_charts.append(["chart", "title", "sheet", "type", "x", "y", "sort_by", "sort_dir", "top_n", "unit"])
    ws_charts.append(["daily-builds", "Daily builds", "Builds", "line", "day", "passed,failed", "", "desc", "", "builds"])
    ws_charts.append(["top-failed", "Top failed jobs", "Jobs", "bar", "job", "failed", "failed", "desc", 10, "failures"])
    ws_charts.append(["slowest", "Slowest jobs", "Jobs", "bar", "job", "avg_minutes", "avg_minutes", "desc", 5, "min"])
    ws_charts.append(["failed-share", "Failed share", "Jobs", "pie", "job", "failed", "failed", "desc", 5, ""])

    out = out_dir / "jenkins.xlsx"
    wb.save(out)
    return out


def _write_artifactory(out_dir: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Repositories"
    ws.append(["repo", "artifacts", "size_gb"])
    for row in [
        ("docker-local", 4200, 185.4),
        ("maven-releases", 12800, 92.1),
        ("npm-private", 6400, 24.8),
        ("pypi-local", 1900, 11.2),
        ("helm-charts", 840, 3.5),
    ]:
        ws.append(list(row))

    out = out_dir / "artifactory.xlsx"
    wb.save(out)
    return out


def main() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    out_dir = repo_root / "excel-dashboards-example"
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_jenkins(out_dir)
    _write_artifactory(out_dir)
    print(f"Wrote example workbooks to {out_dir}")


if __name__ == "__main__":
    main()
