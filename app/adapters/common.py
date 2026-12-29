from datetime import datetime

import httpx


class MarketplaceError(RuntimeError):
    pass


def api_response(response: httpx.Response) -> httpx.Response:
    if not response.is_success:
        raise MarketplaceError(f"Маркетплейс вернул HTTP {response.status_code}.")
    return response


def api_date(value: str, default_zone) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=default_zone)
