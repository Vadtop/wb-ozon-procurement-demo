from datetime import datetime, timedelta, timezone
from time import sleep

import httpx
from pydantic import SecretStr

from ..mock_data import wb_payload
from ..models import CabinetData, Inventory, Sale
from .common import MarketplaceError, api_date, api_response

ORDERS_URL = "https://statistics-api.wildberries.ru/api/v1/supplier/orders"
STOCKS_URL = "https://seller-analytics-api.wildberries.ru/api/analytics/v1/stocks-report/wb-warehouses"
MOSCOW = timezone(timedelta(hours=3))
STOCK_LIMIT = 250_000
ORDERS_LIMIT = 80_000


class WBAdapter:
    def __init__(self, cabinet: str, token: SecretStr, client: httpx.Client | None, pause=sleep):
        self.cabinet = cabinet
        self.token = token
        self.client = client
        self.pause = pause

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        for attempt in range(3):
            response = self.client.request(
                method, url, headers={"Authorization": self.token.get_secret_value()}, **kwargs
            )
            if response.status_code != 429 or attempt == 2:
                return api_response(response)
            header = response.headers.get("X-Ratelimit-Retry") or response.headers.get("Retry-After")
            period = float(header) if header and header.isdecimal() else 0
            self.pause(max(period, 2 ** attempt))
        raise AssertionError("Недостижимый повтор запроса")

    def _orders(self, since: datetime) -> list[dict]:
        cursor = since.astimezone(MOSCOW).isoformat(timespec="seconds")
        orders = []
        while True:
            page = self._request("GET", ORDERS_URL, params={"dateFrom": cursor, "flag": 0}).json()
            orders.extend(page)
            if len(page) < ORDERS_LIMIT:
                return orders
            next_cursor = page[-1]["lastChangeDate"]
            if api_date(next_cursor, MOSCOW) <= api_date(cursor, MOSCOW):
                raise MarketplaceError("WB вернул повторную страницу заказов.")
            cursor = next_cursor

    def _stocks(self, nm_ids: list[int]) -> list[dict]:
        stocks = []
        for start in range(0, len(nm_ids), 1000):
            chunk = nm_ids[start:start + 1000]
            offset = 0
            while True:
                response = self._request("POST", STOCKS_URL, json={
                    "nmIds": chunk, "limit": STOCK_LIMIT, "offset": offset,
                })
                page = [] if response.status_code == 204 else response.json()["data"]["items"]
                stocks.extend(page)
                if len(page) < STOCK_LIMIT:
                    break
                offset += len(page)
        return stocks

    def fetch(self, as_of: datetime, nm_ids: list[int]) -> CabinetData:
        if self.client is None:
            orders, report = wb_payload(self.cabinet, as_of.astimezone(MOSCOW))
            stocks = report["data"]["items"]
        else:
            orders = self._orders(as_of - timedelta(days=30))
            stocks = self._stocks(nm_ids)
        latest = {}
        for row in orders:
            key = row["srid"]
            changed = api_date(row["lastChangeDate"], MOSCOW)
            if key not in latest or changed >= latest[key][0]:
                latest[key] = (changed, row)
        return CabinetData(
            sales=[
                Sale(api_date(row["date"], MOSCOW), 1,
                     nm_id=str(row["nmId"]), barcode=row.get("barcode", ""))
                for _, row in latest.values() if not row["isCancel"]
            ],
            stocks=[
                Inventory(int(row["quantity"]), int(row["inWayToClient"]), int(row["inWayFromClient"]),
                          nm_id=str(row["nmId"]), chrt_id=str(row["chrtId"]))
                for row in stocks
            ],
        )
