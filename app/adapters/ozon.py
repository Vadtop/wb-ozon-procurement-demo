from datetime import datetime, timedelta, timezone

import httpx
from pydantic import SecretStr

from ..mock_data import ozon_payload
from ..models import CabinetData, Inventory, Sale
from .common import MarketplaceError, api_date, api_response

BASE_URL = "https://api-seller.ozon.ru"
STOCKS_PATH = "/v1/analytics/stocks"
POSTINGS_PATH = "/v4/posting/fbs/list"


class OzonAdapter:
    def __init__(self, client_id: SecretStr, token: SecretStr, client: httpx.Client | None):
        self.client_id = client_id
        self.token = token
        self.client = client

    def _post(self, path: str, payload: dict) -> dict:
        response = self.client.post(f"{BASE_URL}{path}", headers={
            "Client-Id": self.client_id.get_secret_value(),
            "Api-Key": self.token.get_secret_value(),
        }, json=payload)
        return api_response(response).json()

    def _postings(self, as_of: datetime) -> list[dict]:
        as_of = as_of.astimezone(timezone.utc)
        filters = {"since": (as_of - timedelta(days=30)).isoformat(), "to": as_of.isoformat()}
        postings = []
        cursor = ""
        visited = set()
        while True:
            payload = {"filter": filters, "limit": 100, "sort_dir": "ASC"}
            if cursor:
                payload["cursor"] = cursor
            page = self._post(POSTINGS_PATH, payload)
            postings.extend(page["postings"])
            if not page["has_next"]:
                return postings
            cursor = page["cursor"]
            if not cursor or cursor in visited:
                raise MarketplaceError("Ozon вернул повторную страницу отправлений.")
            visited.add(cursor)

    def fetch(self, as_of: datetime, skus: list[int]) -> CabinetData:
        if self.client is None:
            report, response = ozon_payload(as_of)
            stocks = report["items"]
            postings = response["result"]["postings"]
        else:
            stocks = []
            for start in range(0, len(skus), 100):
                report = self._post(STOCKS_PATH, {"skus": [str(sku) for sku in skus[start:start + 100]]})
                stocks.extend(report["items"])
            postings = self._postings(as_of)
        unique = {posting["posting_number"]: posting for posting in postings}
        return CabinetData(
            sales=[
                Sale(api_date(posting["in_process_at"], timezone.utc), int(item["quantity"]),
                     offer_id=item["offer_id"], ozon_sku=str(item["sku"]))
                for posting in unique.values()
                if posting["status"] not in ("cancelled", "not_accepted")
                for item in posting["products"]
            ],
            stocks=[
                Inventory(
                    int(row["available_stock_count"]), int(row.get("outbound_pending_delivery", 0)),
                    int(row.get("return_from_customer_stock_count", 0)),
                    int(row.get("transit_stock_count", 0)), offer_id=row["offer_id"], ozon_sku=str(row["sku"]),
                )
                for row in stocks
            ],
        )
