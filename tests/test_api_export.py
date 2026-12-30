import json
import sqlite3
from datetime import datetime, timezone
from io import BytesIO

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.config import CABINETS, Settings
from app.exporter import build_xlsx
from app.main import XLSX_TYPE, create_app
from app.service import fetch_totals, make_snapshot


def test_xlsx_treats_untrusted_text_as_text():
    settings = Settings()
    as_of = datetime(2026, 12, 29, 9, tzinfo=timezone.utc)
    products, totals = fetch_totals(settings, as_of)
    row = make_snapshot(settings, as_of, products, totals, {})["rows"][0]
    row.update(sku="=2+2", name="+Очень длинное название", category="@SUM(A1)")
    row["cabinets"][0]["external_id"] = "-42"
    workbook = load_workbook(BytesIO(build_xlsx([row])))
    assert workbook.sheetnames == ["Закупка", "По кабинетам"]
    assert workbook.security.lockStructure
    assert workbook["Закупка"]["A2"].value == "=2+2"
    assert workbook["По кабинетам"]["E2"].value == "-42"
    for sheet in workbook:
        assert sheet.protection.sheet and sheet.auto_filter.ref and sheet.freeze_panes == "C2"
        assert sheet.column_dimensions["B"].width > 12
        assert all(cell.data_type != "f" and cell.hyperlink is None for row in sheet for cell in row)
    assert workbook["Закупка"]["B2"].data_type == "s"


def test_http_flow_and_sqlite_snapshots(tmp_path):
    db = tmp_path / "test.db"
    with TestClient(create_app(Settings(), db)) as client:
        assert client.get("/api/health").json() == {"status": "ok", "mode": "mock"}
        page = client.get("/")
        assert page.status_code == 200 and "План закупок" in page.text
        assert 'type="application/json">null' in page.text
        base = client.get("/api/procurement").json()
        assert len(base["rows"]) == base["summary"]["total_skus"] == 14
        assert all(len(row["cabinets"]) == 3 for row in base["rows"])
        assert all(cab.get("barcode") for row in base["rows"] for cab in row["cabinets"])
        bigger = client.get("/api/procurement", params={"target_days": 60}).json()
        assert bigger["summary"]["order_qty"] > base["summary"]["order_qty"]
        params = {"cabinet": CABINETS[1], "status": "CRITICAL", "target_days": 21}
        filtered = client.get("/api/procurement", params=params).json()
        assert filtered["target_days"] == 21
        assert 0 < len(filtered["rows"]) < len(base["rows"])
        assert all(row["status"] == "CRITICAL" and len(row["cabinets"]) == 1 for row in filtered["rows"])
        alert = client.get("/api/alerts/telegram-preview", params=params)
        assert CABINETS[1] in alert.json()["text"]
        assert "проверить остаток" in alert.json()["text"]
        assert CABINETS[2] not in alert.json()["text"]
        closed = client.get("/api/alerts/telegram-preview", params={"status": "OVERSTOCK"})
        assert closed.json() == {"text": "Критичных позиций нет."}
        export = client.get("/api/export/xlsx", params=params)
        assert export.headers["content-type"] == XLSX_TYPE
        assert "attachment" in export.headers["content-disposition"]
        workbook = load_workbook(BytesIO(export.content))
        assert workbook["Закупка"].max_row == workbook["По кабинетам"].max_row == len(filtered["rows"]) + 1
        for route in ("/api/procurement", "/api/export/xlsx", "/api/alerts/telegram-preview"):
            for invalid in ("", "NaN", "0", "1.5", "91"):
                assert client.get(route, params={"target_days": invalid}).status_code == 422
        assert client.get("/api/procurement?status=OTHER").status_code == 422
        assert client.get("/api/procurement?cabinet=other").status_code == 422
    with sqlite3.connect(db) as connection:
        snapshots = connection.execute("SELECT payload FROM snapshots ORDER BY id").fetchall()
        assert len(snapshots) == 6
        assert json.loads(snapshots[0][0]) == base
        assert connection.execute("SELECT COUNT(*) FROM stock_history").fetchone()[0] == 41
