from os import environ
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import BaseModel, SecretStr

ROOT = Path(__file__).resolve().parents[1]
CABINETS = ("WB-Основной", "WB-Бренд2", "Ozon-Основной")
Mode = Literal["mock", "live"]


class Settings(BaseModel):
    data_mode: Mode = "mock"
    wb_main_token: SecretStr = SecretStr("")
    wb_brand2_token: SecretStr = SecretStr("")
    ozon_client_id: SecretStr = SecretStr("")
    ozon_api_key: SecretStr = SecretStr("")

    @classmethod
    def load(cls, path: Path = ROOT / ".env") -> "Settings":
        values = dotenv_values(path, interpolate=False, encoding="utf-8-sig")
        return cls.model_validate({
            name: environ.get(name.upper(), values.get(name.upper()) or default.default)
            for name, default in cls.model_fields.items()
        })
