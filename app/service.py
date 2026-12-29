from datetime import datetime, timezone
from threading import Lock
from time import monotonic

import httpx
from pydantic import TypeAdapter

from .adapters.common import MarketplaceError
from .adapters.ozon import OzonAdapter
from .adapters.wb import WBAdapter
from .config import CABINETS, ROOT, Settings
from .engine import aliases, calculate, collect_totals, safety_guard, summarize
from .mock_data import mock_catalog
from .models import Product, Status
from .storage import SnapshotStore

CATALOG_PATH = ROOT / "data" / "catalog.json"
CACHE_SECONDS = 1800


def read_live_catalog() -> list[Product]:
    products = TypeAdapter(list[Product]).validate_json(CATALOG_PATH.read_text(encoding="utf-8-sig"))
    if not products or len({product.sku for product in products}) != len(products):
        raise ValueError("Справочник пуст или содержит дубли внутренних SKU.")
    aliases(products)
    return products


def fetch_totals(settings: Settings, as_of: datetime):
    live = settings.data_mode == "live"
    products = read_live_catalog() if live else mock_catalog()
    with httpx.Client(timeout=20, trust_env=False) as connection:
        client = connection if live else None
        sources = {}
        for index, cabinet in enumerate(CABINETS):
            listings = [product.listings[cabinet] for product in products if cabinet in product.listings]
            if not listings:
                continue
            if index < 2:
                token = (settings.wb_main_token, settings.wb_brand2_token)[index]
                if live and not token.get_secret_value():
                    raise MarketplaceError(f"Заполните токен для кабинета {cabinet}.")
                adapter = WBAdapter(cabinet, token, client)
                sources[cabinet] = adapter.fetch(as_of, sorted({item.nm_id for item in listings}))
            else:
                if live and not all(secret.get_secret_value() for secret in (settings.ozon_client_id, settings.ozon_api_key)):
                    raise MarketplaceError(f"Заполните Client-Id и ключ для кабинета {cabinet}.")
                adapter = OzonAdapter(settings.ozon_client_id, settings.ozon_api_key, client)
                sources[cabinet] = adapter.fetch(as_of, sorted({item.ozon_sku for item in listings}))
        return products, collect_totals(products, sources, as_of)


def make_snapshot(settings, as_of, products, totals, previous, target_days=30, cabinet=None):
    rows = calculate(products, totals, previous, target_days, cabinet)
    return {
        "mode": settings.data_mode,
        "generated_at": as_of.isoformat(timespec="seconds"),
        "target_days": target_days,
        "cabinet": cabinet,
        "cabinets": [name for name in CABINETS if any(name in item.listings for item in products)],
        "rows": rows,
        "summary": summarize(rows),
    }


class ProcurementService:
    def __init__(self, settings: Settings, store: SnapshotStore):
        self.settings = settings
        self.store = store
        self.lock = Lock()
        self.cached = None
        self.cache_until = 0.0

    def report(self, target_days: int, cabinet: str | None, status: Status | None) -> dict:
        with self.lock:
            if self.cached is None or monotonic() >= self.cache_until:
                as_of = datetime.now(timezone.utc)
                products, totals = fetch_totals(self.settings, as_of)
                self.cached = (as_of, products, totals)
                self.cache_until = monotonic() + CACHE_SECONDS
            as_of, products, totals = self.cached
            with self.store.transaction() as connection:
                previous = self.store.previous(connection, self.settings.data_mode)
                snapshot = make_snapshot(self.settings, as_of, products, totals, previous, target_days, cabinet)
                reliable = {
                    key: total.available for key, total in totals.items()
                    if total.stock_reported and not safety_guard(total, previous.get(key))
                }
                self.store.save(connection, snapshot, reliable)
        if status is not None:
            snapshot["rows"] = [row for row in snapshot["rows"] if row["status"] == status]
            snapshot["summary"] = summarize(snapshot["rows"])
        return snapshot
