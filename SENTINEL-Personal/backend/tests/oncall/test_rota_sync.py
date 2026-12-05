"""On-call rota read from the wiki (sync_rota job)."""
from datetime import date, datetime, timezone
import io

import httpx
import openpyxl
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import sentinel.models  # noqa: F401
from sentinel.config import Settings
from sentinel.db import Base
from sentinel.oncall.rota import OncallShiftRow
from sentinel.oncall.sync import last_sync, rota_format, sync_rota

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)


def _xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Date", "Region", "Primary", "Secondary", "Manager"])
    ws.append([datetime(2026, 12, 5), "Asia/Kolkata", "alice@corp", "bob@corp", "carol@corp"])
    ws.append([datetime(2026, 12, 6), "Asia/Kolkata", "dan@corp", "erin@corp", "carol@corp"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine)


def _settings(**kw) -> Settings:
    return Settings(rota_url="https://wiki.corp.local/download/attachments/42/oncall.xlsx", **kw)


def test_reads_the_workbook_with_a_bearer_token():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["auth"] = req.headers.get("authorization")
        return httpx.Response(200, content=_xlsx(), headers={"content-type": "application/octet-stream"})

    s = _session()
    status = sync_rota(_settings(), s, NOW, lambda name: f"secret-of-{name}", httpx.Client(transport=httpx.MockTransport(handler)))
    assert status["ok"] and status["saved"] == 2
    assert seen["auth"] == "Bearer secret-of-rota-token"
    rows = s.scalars(select(OncallShiftRow).order_by(OncallShiftRow.shift_date)).all()
    assert [(r.shift_date, r.primary) for r in rows] == [(date(2026, 12, 5), "alice@corp"), (date(2026, 12, 6), "dan@corp")]
    assert last_sync(s)["ok"] is True


def test_sign_in_page_instead_of_file_is_reported():
    def handler(_req):
        return httpx.Response(200, text="<html>login</html>", headers={"content-type": "text/html; charset=utf-8"})

    s = _session()
    status = sync_rota(_settings(), s, NOW, lambda n: "t", httpx.Client(transport=httpx.MockTransport(handler)))
    assert status["ok"] is False and "web page" in status["error"]
    assert last_sync(s)["error"] == status["error"]


def test_refused_token_and_basic_auth():
    def handler(req):
        assert req.headers["authorization"].startswith("Basic ")
        return httpx.Response(401)

    s = _session()
    status = sync_rota(_settings(rota_auth="basic"), s, NOW, lambda n: n, httpx.Client(transport=httpx.MockTransport(handler)))
    assert "refused" in status["error"]


def test_bad_rows_keep_the_old_rota():
    def handler(_req):
        return httpx.Response(200, content=b"Date,Region,Primary,Secondary,Manager\nsoon,APAC,a,b,c\n")

    s = _session()
    status = sync_rota(Settings(rota_url="https://wiki/x/rota.csv"), s, NOW, lambda n: "t", httpx.Client(transport=httpx.MockTransport(handler)))
    assert status["ok"] is False and "Row 2" in status["error"]
    assert s.scalars(select(OncallShiftRow)).all() == []


def test_format_from_url():
    assert rota_format("https://wiki/download/rota.CSV?version=3") == "csv"
    assert rota_format("https://wiki/download/attachments/1/rota.xlsx?api=v2") == "xlsx"
