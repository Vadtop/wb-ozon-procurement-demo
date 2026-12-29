from dataclasses import dataclass
from datetime import datetime, timedelta

from .models import STATUS_RANK, CabinetData, Product, Status

StockKey = tuple[str, str]
StockHistory = dict[StockKey, int]


@dataclass
class Totals:
    sales_14: int = 0
    sales_30: int = 0
    available: int = 0
    in_way_to_client: int = 0
    in_way_from_client: int = 0
    incoming_supply: int = 0
    stock_reported: bool = False


def aliases(products: list[Product]) -> dict[tuple[str, str, str], str]:
    index = {}
    for product in products:
        for cabinet, listing in product.listings.items():
            for attribute in ("nm_id", "offer_id", "barcode", "ozon_sku"):
                value = getattr(listing, attribute)
                if not value:
                    continue
                key = (cabinet, attribute, str(value))
                if key in index:
                    raise ValueError(f"Повтор артикула в справочнике: {cabinet}, {attribute}.")
                index[key] = product.sku
    return index


def resolve_sku(cabinet: str, row, index: dict) -> str | None:
    matches = {
        sku for attr in ("nm_id", "offer_id", "barcode", "ozon_sku")
        if (sku := index.get((cabinet, attr, getattr(row, attr, "")))) is not None
    }
    if len(matches) > 1:
        raise ValueError(f"Идентификаторы товара противоречат справочнику: {cabinet}.")
    return next(iter(matches), None)


def collect_totals(products: list[Product], sources: dict[str, CabinetData], as_of: datetime) -> dict:
    index = aliases(products)
    totals = {(product.sku, cabinet): Totals(
        incoming_supply=listing.incoming_supply
    ) for product in products for cabinet, listing in product.listings.items()}
    sizes = {(product.sku, cabinet): str(listing.chrt_id)
             for product in products for cabinet, listing in product.listings.items() if listing.chrt_id}
    barcodes = {(product.sku, cabinet): listing.barcode
                for product in products for cabinet, listing in product.listings.items() if listing.chrt_id}
    since_14, since_30 = (as_of - timedelta(days=days) for days in (14, 30))
    for cabinet, source in sources.items():
        for sale in source.sales:
            if not since_30 <= sale.date <= as_of:
                continue
            sku = resolve_sku(cabinet, sale, index)
            if sku is not None:
                key = (sku, cabinet)
                if key in sizes and sale.barcode != barcodes[key]:
                    continue
                total = totals[key]
                total.sales_30 += sale.quantity
                if sale.date >= since_14:
                    total.sales_14 += sale.quantity
        for stock in source.stocks:
            sku = resolve_sku(cabinet, stock, index)
            if sku is None:
                continue
            key = (sku, cabinet)
            if key in sizes and stock.chrt_id != sizes[key]:
                continue
            amounts = (stock.available, stock.in_way_to_client, stock.in_way_from_client, stock.incoming_supply)
            if min(amounts) < 0:
                raise ValueError(f"В отчёте отрицательный остаток: {cabinet}.")
            total = totals[key]
            total.stock_reported = True
            total.available += stock.available
            total.in_way_to_client += stock.in_way_to_client
            total.in_way_from_client += stock.in_way_from_client
            total.incoming_supply += stock.incoming_supply
    return totals


def safety_guard(total: Totals, last_available: int | None) -> str | None:
    if not total.stock_reported and (total.sales_30 or last_available):
        return "В отчёте нет остатка по товару. Сверьте данные кабинета."
    if total.available == 0 and total.sales_30:
        if last_available:
            return f"Остаток упал с {last_available} до 0 при наличии заказов."
        return "Нулевой остаток при наличии заказов. Сверьте данные кабинета."
    return None


def stock_status(eligible_stock: int, sales: int) -> Status:
    if sales == 0:
        return "OVERSTOCK" if eligible_stock else "OK"
    if eligible_stock * 30 < 7 * sales:
        return "CRITICAL"
    if eligible_stock * 30 < 14 * sales:
        return "WARNING"
    if eligible_stock * 30 <= 45 * sales:
        return "OK"
    return "OVERSTOCK"


def days_of_cover(eligible_stock: int, sales: int) -> float | None:
    return round(eligible_stock * 30 / sales, 2) if sales else None


def order_qty(sales: int, eligible_stock: int, target_days: int, lead_time_days: int, pack_size: int) -> int:
    shortfall = sales * (target_days + lead_time_days) - 30 * eligible_stock
    pack_units = pack_size * 30
    boxes = (max(0, shortfall) + pack_units - 1) // pack_units
    return boxes * pack_size


def _cabinet_row(product: Product, cabinet: str, total: Totals, days: int, previous: int | None) -> dict:
    listing = product.listings[cabinet]
    guard = safety_guard(total, previous)
    eligible = total.available + total.in_way_from_client + total.incoming_supply
    quantity = 0 if guard else order_qty(total.sales_30, eligible, days, product.lead_time_days, product.pack_size)
    commission = round(listing.price * listing.commission_pct / 100, 2)
    margin = round(listing.price - commission - listing.logistics - product.cost, 2)
    return {
        "cabinet": cabinet,
        "external_id": listing.offer_id or str(listing.nm_id or listing.ozon_sku),
        "barcode": listing.barcode,
        "sales_14": total.sales_14,
        "sales_30": total.sales_30,
        "velocity_14": round(total.sales_14 / 14, 2),
        "velocity_30": round(total.sales_30 / 30, 2),
        "available": total.available,
        "in_way_to_client": total.in_way_to_client,
        "in_way_from_client": total.in_way_from_client,
        "incoming_supply": total.incoming_supply,
        "eligible_stock": eligible,
        "days_of_cover": days_of_cover(eligible, total.sales_30),
        "status": stock_status(eligible, total.sales_30),
        "safety_guard": guard,
        "cost": product.cost,
        "price": listing.price,
        "commission_pct": listing.commission_pct,
        "commission": commission,
        "logistics": listing.logistics,
        "margin": margin,
        "margin_pct": round(margin / listing.price * 100, 2),
        "order_qty": quantity,
        "order_value": round(quantity * product.cost, 2),
    }


def calculate(
    products: list[Product], totals: dict, previous: StockHistory, target_days: int, cabinet: str | None = None,
) -> list[dict]:
    rows = []
    for product in products:
        details = [
            _cabinet_row(product, name, totals[product.sku, name], target_days, previous.get((product.sku, name)))
            for name in product.listings if cabinet is None or cabinet == name
        ]
        if not details:
            continue
        fields = ("sales_14", "sales_30", "available", "in_way_to_client", "in_way_from_client",
                  "incoming_supply", "eligible_stock", "order_qty", "order_value")
        combined = {field: sum(detail[field] for detail in details) for field in fields}
        sales = combined["sales_30"]
        weights = [detail["sales_30"] if sales else 1 for detail in details]
        averages = {field: round(sum(detail[field] * weight for detail, weight in zip(details, weights))
                                / sum(weights), 2) for field in ("price", "commission", "commission_pct",
                                                                 "logistics", "margin", "margin_pct")}
        rows.append({
            "sku": product.sku,
            "name": product.name,
            "category": product.category,
            "pack_size": product.pack_size,
            "lead_time_days": product.lead_time_days,
            "cost": product.cost,
            **combined,
            **averages,
            "order_value": round(combined["order_value"], 2),
            "velocity_14": round(combined["sales_14"] / 14, 2),
            "velocity_30": round(sales / 30, 2),
            "days_of_cover": days_of_cover(combined["eligible_stock"], sales),
            "status": min((detail["status"] for detail in details), key=STATUS_RANK.__getitem__),
            "safety_guard": any(detail["safety_guard"] for detail in details),
            "cabinets": details,
        })
    return sorted(rows, key=lambda row: (
        STATUS_RANK[row["status"]], row["days_of_cover"] if row["days_of_cover"] is not None else float("inf"),
        row["sku"],
    ))


def summarize(rows: list[dict]) -> dict:
    return {
        "total_skus": len(rows),
        "critical_skus": sum(row["status"] == "CRITICAL" for row in rows),
        "order_qty": sum(row["order_qty"] for row in rows),
        "order_value": round(sum(row["order_value"] for row in rows), 2),
        "margin_pct": round(sum(row["margin_pct"] for row in rows) / len(rows), 2) if rows else None,
    }
