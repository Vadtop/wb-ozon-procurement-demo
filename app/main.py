from pathlib import Path
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, Response

from .adapters.common import MarketplaceError
from .config import ROOT, Settings
from .exporter import build_xlsx, telegram_preview
from .models import Cabinet, Status
from .service import ProcurementService
from .storage import SnapshotStore

TEMPLATE = ROOT / "app" / "templates" / "dashboard.html"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def create_app(settings: Settings | None = None, db_path: Path = ROOT / "data" / "procurement.db") -> FastAPI:
    settings = settings or Settings.load()
    service = ProcurementService(settings, SnapshotStore(db_path))
    api = FastAPI(title="План закупок WB + Ozon", version="1.0")

    def report(
        target_days: Annotated[int, Query(ge=1, le=90)] = 30,
        cabinet: Cabinet | None = None,
        status: Status | None = None,
    ) -> dict:
        try:
            return service.report(target_days, cabinet, status)
        except MarketplaceError as error:
            raise HTTPException(502, str(error)) from None
        except httpx.HTTPError:
            raise HTTPException(502, "Маркетплейс недоступен. Повторите запрос позже.") from None
        except FileNotFoundError:
            raise HTTPException(503, "Добавьте справочник товаров data/catalog.json.") from None
        except (ValueError, KeyError, TypeError):
            raise HTTPException(502, "Проверьте формат данных маркетплейсов и справочник товаров.") from None

    @api.get("/api/health")
    def health():
        return {"status": "ok", "mode": settings.data_mode}

    @api.get("/api/procurement")
    def procurement(snapshot: dict = Depends(report)):
        return snapshot

    @api.get("/api/export/xlsx")
    def export(snapshot: dict = Depends(report)):
        return Response(build_xlsx(snapshot["rows"]), media_type=XLSX_TYPE, headers={
            "Content-Disposition": 'attachment; filename="procurement.xlsx"',
            "Cache-Control": "no-store",
        })

    @api.get("/api/alerts/telegram-preview")
    def alert(snapshot: dict = Depends(report)):
        return {"text": telegram_preview(snapshot["rows"])}

    @api.get("/", response_class=HTMLResponse, include_in_schema=False)
    def dashboard():
        return TEMPLATE.read_text(encoding="utf-8").replace("__DEMO_SNAPSHOT__", "null", 1)

    return api


app = create_app()
