from datetime import date, datetime, timezone
import os
import shutil
from pathlib import Path

import yaml

from fastapi.testclient import TestClient

from sentinel.auth.session import SESSION_COOKIE, sign_session
from tests.api.test_env_toggle import PROD, STG, _app
from tests.api.test_validation2_fixes import _auth_client
from tests.exceldash.conftest import make_workbook


def _viewer_client(app) -> TestClient:
    c = TestClient(app)
    cookie = sign_session(
        {
            "username": "viewer1",
            "display_name": "Viewer",
            "role": "viewer",
            "groups": ["sentinel-viewers"],
            "checked_at": datetime.now(timezone.utc).isoformat(),
        },
        app.state.settings.session_secret,
    )
    c.cookies.set(SESSION_COOKIE, cookie)
    return c


def _prod_only_bitbucket(tmp_path, monkeypatch):
    """A copy of the example inventory where bitbucket has no staging items, so it is PROD only."""
    src = Path(__file__).parents[3] / "fixtures/inventory-example"
    inv = tmp_path / "inv"
    shutil.copytree(src, inv)
    bb = yaml.safe_load((inv / "apps" / "bitbucket.yaml").read_text(encoding="utf-8"))
    bb["components"] = [c for c in bb["components"] if c.get("env") != "staging"]
    bb["node_groups"] = [g for g in bb.get("node_groups", []) if g.get("env") != "staging"]
    (inv / "apps" / "bitbucket.yaml").write_text(yaml.safe_dump(bb), encoding="utf-8")
    monkeypatch.setenv("SENTINEL_INVENTORY_DIR", str(inv))


def _seed_files(dash_dir):
    make_workbook(
        dash_dir,
        "jenkins.xlsx",
        {
            "Jobs": [
                ["job", "runs", "failed", "env"],
                ["deploy-api", 100, 12, "all"],
                ["build-ui", 80, 9, "all"],
                ["lint", 50, 2, "staging"],
            ]
        },
    )
    make_workbook(
        dash_dir,
        "bitbucket.xlsx",
        {
            "Repos": [
                ["repo", "prs"],
                ["core", 42],
            ]
        },
    )


def test_lists_only_apps_in_env(tmp_path, monkeypatch):
    _prod_only_bitbucket(tmp_path, monkeypatch)
    dash_dir = tmp_path / "dash"
    dash_dir.mkdir()
    _seed_files(dash_dir)
    monkeypatch.setenv("SENTINEL_EXCEL_DASHBOARDS_DIR", str(dash_dir))
    client = _auth_client(_app(tmp_path, monkeypatch))

    stg = {a["app"] for a in client.get("/api/excel-dashboards", headers=STG).json()["apps"]}
    prod = {a["app"] for a in client.get("/api/excel-dashboards", headers=PROD).json()["apps"]}
    assert stg == {"jenkins"}
    assert prod == {"jenkins", "bitbucket"}


def test_other_env_app_is_404_with_message(tmp_path, monkeypatch):
    _prod_only_bitbucket(tmp_path, monkeypatch)
    dash_dir = tmp_path / "dash"
    dash_dir.mkdir()
    _seed_files(dash_dir)
    monkeypatch.setenv("SENTINEL_EXCEL_DASHBOARDS_DIR", str(dash_dir))
    client = _auth_client(_app(tmp_path, monkeypatch))

    r = client.get("/api/excel-dashboards/bitbucket", headers=STG)
    assert r.status_code == 404
    assert "other environment" in r.json()["detail"]


def test_sort_query_reaches_charts(tmp_path, monkeypatch):
    dash_dir = tmp_path / "dash"
    dash_dir.mkdir()
    _seed_files(dash_dir)
    monkeypatch.setenv("SENTINEL_EXCEL_DASHBOARDS_DIR", str(dash_dir))
    client = _auth_client(_app(tmp_path, monkeypatch))

    r = client.get("/api/excel-dashboards/jenkins?sort_by=failed&sort_dir=asc&top_n=2", headers=STG)
    assert r.status_code == 200
    c = r.json()["charts"][0]
    assert c["sorted_by"] == "failed"
    assert c["sort_dir"] == "asc"
    assert c["rows_shown"] == 2
    assert c["labels"] == ["lint", "build-ui"]


def test_bad_query_is_422(tmp_path, monkeypatch):
    dash_dir = tmp_path / "dash"
    dash_dir.mkdir()
    _seed_files(dash_dir)
    monkeypatch.setenv("SENTINEL_EXCEL_DASHBOARDS_DIR", str(dash_dir))
    client = _auth_client(_app(tmp_path, monkeypatch))

    assert client.get("/api/excel-dashboards/jenkins?sort_dir=up", headers=STG).status_code == 422
    assert client.get("/api/excel-dashboards/jenkins?top_n=0", headers=STG).status_code == 422


def test_broken_file_keeps_last_good_copy(tmp_path, monkeypatch):
    dash_dir = tmp_path / "dash"
    dash_dir.mkdir()
    wb_path = make_workbook(
        dash_dir,
        "jenkins.xlsx",
        {"Builds": [["day", "passed"], [date(2026, 12, 1), 10]]},
    )
    monkeypatch.setenv("SENTINEL_EXCEL_DASHBOARDS_DIR", str(dash_dir))
    client = _auth_client(_app(tmp_path, monkeypatch))

    r1 = client.get("/api/excel-dashboards/jenkins", headers=STG)
    assert r1.status_code == 200
    assert len(r1.json()["charts"]) == 1
    assert r1.json()["error"] is None

    # Overwrite with broken bytes and advance mtime
    wb_path.write_bytes(b"corrupted xlsx bytes")
    st = wb_path.stat()
    os.utime(wb_path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))

    r2 = client.get("/api/excel-dashboards/jenkins", headers=STG)
    assert r2.status_code == 200
    assert len(r2.json()["charts"]) == 1
    assert str(r2.json()["error"]).startswith("cannot read")


def test_lock_and_unknown_files(tmp_path, monkeypatch):
    dash_dir = tmp_path / "dash"
    dash_dir.mkdir()
    _seed_files(dash_dir)
    (dash_dir / "~$jenkins.xlsx").write_bytes(b"lock")
    make_workbook(dash_dir, "ghost.xlsx", {"A": [["x"], [1]]})

    monkeypatch.setenv("SENTINEL_EXCEL_DASHBOARDS_DIR", str(dash_dir))
    app = _app(tmp_path, monkeypatch)

    viewer_client = _viewer_client(app)
    v_res = viewer_client.get("/api/excel-dashboards", headers=PROD).json()
    assert "unknown_files" not in v_res
    assert "~$jenkins" not in {a["app"] for a in v_res["apps"]}
    assert "ghost" not in {a["app"] for a in v_res["apps"]}

    admin_client = _auth_client(app)
    a_res = admin_client.get("/api/excel-dashboards", headers=PROD).json()
    assert "ghost.xlsx" in a_res["unknown_files"]
    assert "~$jenkins.xlsx" not in a_res["unknown_files"]

    make_workbook(tmp_path, "outside.xlsx", {"A": [["x"], [1]]})
    assert viewer_client.get("/api/excel-dashboards/..%5Coutside", headers=PROD).status_code == 404
    assert viewer_client.get("/api/excel-dashboards/ghost", headers=PROD).status_code == 404


def test_view_switch_off(tmp_path, monkeypatch):
    dash_dir = tmp_path / "dash"
    dash_dir.mkdir()
    _seed_files(dash_dir)
    monkeypatch.setenv("SENTINEL_EXCEL_DASHBOARDS_DIR", str(dash_dir))
    client = _auth_client(_app(tmp_path, monkeypatch))
    client.cookies.set("sentinel_csrf", "test-csrf")

    off = client.put(
        "/api/switches/view/excel-dashboards",
        json={"on": False, "reason": "disabled for test"},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert off.status_code == 200
    assert client.get("/api/excel-dashboards", headers=STG).status_code == 403
    assert client.get("/api/excel-dashboards/jenkins", headers=STG).status_code == 403


def test_page_sort_skips_charts_without_that_column(tmp_path, monkeypatch):
    """Sorting the page by a column only one sheet has leaves the other charts as they are (3 Dec 2026)."""
    from openpyxl import Workbook as XL

    wb = XL()
    ws = wb.active
    ws.title = "Jobs"
    ws.append(["job", "runs", "failed"])
    for i in range(6):
        ws.append([f"job-{i}", i, 10 - i])
    ws2 = wb.create_sheet("Latency")
    ws2.append(["region", "ms"])
    ws2.append(["emea", 30])
    ws2.append(["apac", 50])
    wb.save(tmp_path / "jenkins.xlsx")
    monkeypatch.setenv("SENTINEL_EXCEL_DASHBOARDS_DIR", str(tmp_path))
    from tests.api.test_env_toggle import PROD, _app
    from tests.api.test_validation2_fixes import _auth_client

    client = _auth_client(_app(tmp_path, monkeypatch))
    charts = client.get("/api/excel-dashboards/jenkins", params={"sort_by": "runs", "top_n": 2}, headers=PROD).json()["charts"]
    jobs = next(c for c in charts if c["chart"] == "jobs")
    lat = next(c for c in charts if c["chart"] == "latency")
    assert jobs["sorted_by"] == "runs" and jobs["rows_shown"] == 2
    assert lat["warnings"] == [] and lat["rows_shown"] == 2 and lat["sorted_by"] is None


def test_excel_stats_upload_and_visible_columns(tmp_path, monkeypatch):
    from io import BytesIO
    from openpyxl import Workbook as XL

    dash_dir = tmp_path / "dash"
    dash_dir.mkdir()
    cols_file = tmp_path / "visible.txt"
    cols_file.write_text("[default]\njob\nruns\n", encoding="utf-8")
    monkeypatch.setenv("SENTINEL_EXCEL_DASHBOARDS_DIR", str(dash_dir))
    monkeypatch.setenv("SENTINEL_EXCEL_VISIBLE_COLUMNS_FILE", str(cols_file))

    from tests.api.test_env_toggle import PROD, _app
    from tests.api.test_validation2_fixes import _auth_client

    client = _auth_client(_app(tmp_path, monkeypatch))
    client.cookies.set("sentinel_csrf", "test-csrf")

    wb = XL()
    ws = wb.active
    ws.title = "Jobs"
    ws.append(["job", "runs", "secret_col"])
    ws.append(["build-a", 12, "hidden"])
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)

    up = client.post(
        "/api/excel-dashboards/upload",
        params={"filename": "jenkins.xlsx"},
        content=buf.getvalue(),
        headers={"X-CSRF-Token": "test-csrf", "Content-Type": "application/octet-stream", **PROD},
    )
    assert up.status_code == 200
    assert up.json()["app"] == "jenkins"

    stats = client.get("/api/excel-dashboards/stats", headers=PROD).json()
    assert stats["total_apps"] == 1
    assert stats["visible_columns"] == ["job", "runs"]
    assert stats["apps"][0]["fields"] == ["job", "runs"]

    detail = client.get("/api/excel-dashboards/jenkins", headers=PROD).json()
    chart0 = detail["charts"][0]
    assert "secret_col" not in chart0["sortable"]
    assert chart0["labels"] == ["build-a"]
    assert [s["name"] for s in chart0["series"]] == ["runs"]
