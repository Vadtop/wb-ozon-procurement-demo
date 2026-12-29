from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Cabinet = Literal["WB-Основной", "WB-Бренд2", "Ozon-Основной"]
Status = Literal["CRITICAL", "WARNING", "OK", "OVERSTOCK"]
STATUS_RANK = {"CRITICAL": 0, "WARNING": 1, "OK": 2, "OVERSTOCK": 3}


class Listing(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    nm_id: int | None = Field(default=None, gt=0)
    chrt_id: int | None = Field(default=None, gt=0)
    offer_id: str = Field(default="", max_length=100)
    ozon_sku: int | None = Field(default=None, gt=0)
    barcode: str = Field(default="", max_length=40)
    price: float = Field(gt=0)
    commission_pct: float = Field(ge=0, le=100)
    logistics: float = Field(ge=0)
    incoming_supply: int = Field(default=0, ge=0)


class Product(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    sku: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=60)
    cost: float = Field(ge=0)
    pack_size: int = Field(ge=1)
    lead_time_days: int = Field(ge=0)
    listings: dict[Cabinet, Listing] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_identifiers(self) -> "Product":
        for cabinet, listing in self.listings.items():
            if cabinet.startswith("WB") and listing.nm_id is None:
                raise ValueError("Для позиции WB укажите nm_id.")
            if cabinet.startswith("WB") and listing.chrt_id is not None and not listing.barcode:
                raise ValueError("При выборе размера WB укажите штрихкод товара.")
            if cabinet.startswith("Ozon") and listing.ozon_sku is None:
                raise ValueError("Для позиции Ozon укажите ozon_sku.")
        return self


@dataclass(frozen=True)
class Sale:
    date: datetime
    quantity: int
    nm_id: str = ""
    offer_id: str = ""
    barcode: str = ""
    ozon_sku: str = ""


@dataclass(frozen=True)
class Inventory:
    available: int
    in_way_to_client: int
    in_way_from_client: int
    incoming_supply: int = 0
    nm_id: str = ""
    chrt_id: str = ""
    offer_id: str = ""
    ozon_sku: str = ""


@dataclass(frozen=True)
class CabinetData:
    sales: list[Sale]
    stocks: list[Inventory]
