from dataclasses import replace
from datetime import datetime, timezone

import pytest

from app.config import CABINETS, Settings
from app.engine import Totals, calculate, collect_totals, days_of_cover, order_qty, safety_guard, stock_status
from app.mock_data import mock_catalog
from app.models import CabinetData, Inventory, Sale
from app.service import fetch_totals

AS_OF = datetime(2026, 12, 29, 9, tzinfo=timezone.utc)


def test_join_by_wb_nmid_barcode_and_ozon_offer():
    product = mock_catalog()[0]
    first, second, third = CABINETS
    main, brand, ozon = (product.listings[name] for name in CABINETS)
    sources = {
        first: CabinetData(
            [Sale(AS_OF, 30, nm_id=str(main.nm_id), barcode=main.barcode),
             Sale(AS_OF, 200, nm_id=str(main.nm_id), barcode="другой размер")],
            [Inventory(20, 4, 2, nm_id=str(main.nm_id), chrt_id=str(main.chrt_id)),
             Inventory(500, 0, 0, nm_id=str(main.nm_id), chrt_id="999")],
        ),
        second: CabinetData(
            [Sale(AS_OF, 14, barcode=brand.barcode)],
            [Inventory(15, 2, 3, nm_id=str(brand.nm_id), chrt_id=str(brand.chrt_id))],
        ),
        third: CabinetData(
            [Sale(AS_OF, 60, offer_id=ozon.offer_id)],
            [Inventory(34, 3, 7, 6, ozon_sku=str(ozon.ozon_sku))],
        ),
    }
    totals = collect_totals([product], sources, AS_OF)
    row, = calculate([product], totals, {}, 30)
    assert row["sku"] == product.sku
    assert row["sales_14"] == row["sales_30"] == 104
    assert row["available"] == 69
    assert row["in_way_to_client"] == 9
    assert row["eligible_stock"] == 87
    assert row["days_of_cover"] == 25.10
    assert row["order_qty"] == sum(item["order_qty"] for item in row["cabinets"])
    row, = calculate([product], totals, {}, 30, third)
    assert len(row["cabinets"]) == 1
    assert row["sales_30"] == 60
    assert row["days_of_cover"] == 23.5


def test_guard_holds_one_cabinet_and_keeps_previous_balance():
    products, totals = fetch_totals(Settings(), AS_OF)
    sku = products[2].sku
    cabinet = CABINETS[1]
    key = (sku, cabinet)
    assert totals[key].available == 0
    row, = calculate([products[2]], totals, {key: 75}, 30)
    flagged = next(detail for detail in row["cabinets"] if detail["cabinet"] == cabinet)
    assert "с 75 до 0" in flagged["safety_guard"]
    assert flagged["order_qty"] == 0
    assert row["order_qty"] > 0
    assert row["status"] == "CRITICAL"
    assert safety_guard(replace(totals[key], available=9), 75) is None
    assert safety_guard(Totals(sales_30=30, stock_reported=False), 75)
    assert safety_guard(Totals(stock_reported=True), 75) is None


@pytest.mark.parametrize(("cover", "status"), [(0, "CRITICAL"), (6, "CRITICAL"), (7, "WARNING"),
                                               (13, "WARNING"), (14, "OK"), (45, "OK"), (46, "OVERSTOCK")])
def test_stock_status(cover, status):
    assert stock_status(cover * 2, 60) == status


def test_cover_and_pack_rounding():
    assert days_of_cover(32, 60) == 16
    assert days_of_cover(8, 0) is None
    assert stock_status(8, 0) == "OVERSTOCK"
    assert stock_status(0, 0) == "OK"
    assert order_qty(60, 32, 30, 10, 12) == 48
    assert order_qty(60, 31, 30, 10, 12) == 60
    assert order_qty(0, 0, 30, 10, 12) == 0
    assert order_qty(60, 100, 30, 10, 12) == 0
