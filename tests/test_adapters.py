import json
from datetime import datetime, timezone

import httpx
import pytest
from pydantic import SecretStr

from app.adapters.common import MarketplaceError
from app.adapters.ozon import POSTINGS_PATH, STOCKS_PATH, OzonAdapter
from app.adapters.wb import WBAdapter
from app.config import CABINETS, Settings

AS_OF = datetime(2026, 12, 29, 9, tzinfo=timezone.utc)


def test_wb_retries_rate_limit_with_header_and_backoff():
    waits, requests = [], []

    def handle(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(429, headers={"X-Ratelimit-Retry": "5"})
        if len(requests) == 2:
            return httpx.Response(429)
        if request.method == "GET":
            assert request.url.host == "statistics-api.wildberries.ru"
            assert request.url.params["flag"] == "0"
            line = {"date": "2026-12-28T12:00:00", "lastChangeDate": "2026-12-28T12:00:00",
                    "nmId": 146, "barcode": "12345", "srid": "unit-1", "isCancel": False}
            return httpx.Response(200, json=[line, {**line, "srid": "unit-2", "isCancel": True}])
        assert request.url.host == "seller-analytics-api.wildberries.ru"
        assert json.loads(request.content)["nmIds"] == [146]
        return httpx.Response(200, json={"data": {"items": [
            {"nmId": 146, "chrtId": 18, "quantity": 42, "inWayToClient": 3, "inWayFromClient": 2}
        ]}})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = WBAdapter(CABINETS[0], SecretStr("test-key"), client, pause=waits.append).fetch(AS_OF, [146])
    assert waits == [5, 2]
    assert all(request.headers["Authorization"] == "test-key" for request in requests)
    assert len(result.sales) == 1
    assert result.stocks[0].available == 42


def test_wb_persistent_429_is_bounded_and_redacted():
    def handle(request):
        return httpx.Response(429, text=request.headers["Authorization"])

    waits = []
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(MarketplaceError, match=r"^Маркетплейс вернул HTTP 429\.$"):
            WBAdapter(CABINETS[0], SecretStr("test-key"), client, pause=waits.append).fetch(AS_OF, [146])
    assert waits == [1, 2]


def test_ozon_batches_skus_and_reads_cursor_pages():
    paths = []

    def handle(request):
        path = request.url.path
        paths.append(path)
        assert request.headers["Client-Id"] == "123"
        assert request.headers["Api-Key"] == "test-key"
        payload = json.loads(request.content)
        if path == STOCKS_PATH:
            assert payload["skus"] == ["637"]
            return httpx.Response(200, json={"items": [
                {"sku": 637, "offer_id": "cup", "available_stock_count": 8, "transit_stock_count": 2}
            ]})
        assert path == POSTINGS_PATH
        assert payload["filter"]["since"].startswith("2026-11-29")
        posting = {
            "posting_number": "1", "in_process_at": "2026-12-20T12:00:00Z",
            "status": "delivered", "products": [{"sku": 637, "offer_id": "cup", "quantity": 3}],
        }
        if "cursor" not in payload:
            return httpx.Response(200, json={"postings": [posting], "has_next": True, "cursor": "page-2"})
        assert payload["cursor"] == "page-2"
        return httpx.Response(200, json={"postings": [{**posting, "posting_number": "2", "status": "cancelled"}],
                                         "has_next": False})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = OzonAdapter(SecretStr("123"), SecretStr("test-key"), client).fetch(AS_OF, [637])
    assert paths == [STOCKS_PATH, POSTINGS_PATH, POSTINGS_PATH]
    assert [sale.quantity for sale in result.sales] == [3]
    assert result.stocks[0].incoming_supply == 2


def test_env_file_and_redaction(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("DATA_MODE=live\nWB_MAIN_TOKEN=test-key\n", encoding="utf-8")
    monkeypatch.delenv("DATA_MODE", raising=False)
    monkeypatch.delenv("WB_MAIN_TOKEN", raising=False)
    settings = Settings.load(env)
    assert settings.data_mode == "live"
    assert "test-key" not in repr(settings)
    assert "test-key" not in settings.model_dump_json()
    monkeypatch.setenv("DATA_MODE", "mock")
    assert Settings.load(env).data_mode == "mock"
