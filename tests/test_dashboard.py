import json
from pathlib import Path

import pytest
from openpyxl import load_workbook

from app.config import CABINETS, ROOT


@pytest.fixture
def dashboard():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as tools:
        if not Path(tools.chromium.executable_path).is_file():
            pytest.skip("Установите Chromium командой python -m playwright install chromium")
        browser = tools.chromium.launch()
        page = browser.new_page(offline=True, viewport={"width": 1440, "height": 960})
        page.set_default_timeout(5000)
        page.goto((ROOT / "docs/index.html").as_uri())
        yield page
        browser.close()


def test_invalid_target_keeps_report_and_blocks_exports(dashboard):
    page = dashboard
    target = page.locator("#target")
    cabinet = page.locator("#cabinet")
    kpis = page.locator(".kpis").inner_text()
    for value in ("", "0", "1.5", "91"):
        target.fill(value)
        assert page.locator("#export").is_disabled()
        assert page.locator("#json-export").is_disabled()
        target.press("Tab")
        page.locator("#refresh").click()
        cabinet.select_option(CABINETS[1])
        assert cabinet.input_value() == ""
        assert page.locator(".kpis").inner_text() == kpis
        assert page.locator("#export").is_disabled()
        assert page.locator("#json-export").is_disabled()

    page.locator(".item-button").first.click()
    page.locator("#alert-report").click()
    preview = page.locator("#alert-text").input_value()
    assert "HM-101" in preview and "NaN" not in preview
    page.keyboard.press("Escape")

    for days in ("1", "90", "30"):
        target.fill(days)
        target.press("Tab")
        assert page.locator("#export").is_enabled()
        assert page.locator("#json-export").is_enabled()
    assert page.locator(".kpis").inner_text() == kpis
    with page.expect_download() as download:
        page.locator("#export").click()
    with download.value.path().open("rb") as stream:
        workbook = load_workbook(stream)
    assert workbook.sheetnames == ["Закупка", "По кабинетам"]
    for sheet, expected in zip(workbook, (14, 42)):
        header, *rows = sheet.values
        assert len(rows) == expected
        assert sum(row[header.index("К закупке, шт.")] for row in rows) == 4078
        assert sum(row[header.index("Сумма, ₽")] for row in rows) == 1113948


def test_filtered_snapshot_matches_combined_status(dashboard):
    page = dashboard
    page.locator("#marketplace").select_option("WB")
    page.locator('[data-status="OK"]').click()
    with page.expect_download() as download:
        page.locator("#json-export").click()
    snapshot = json.loads(download.value.path().read_bytes())
    assert snapshot["marketplace"] == "WB"
    assert snapshot["cabinets"] == list(CABINETS[:2])
    assert snapshot["status"] is None
    assert set(snapshot["statuses"]) == {row["status"] for row in snapshot["rows"]} == {"OK", "OVERSTOCK"}
    assert snapshot["summary"]["order_qty"] == 412
    assert snapshot["summary"]["order_value"] == 123590
