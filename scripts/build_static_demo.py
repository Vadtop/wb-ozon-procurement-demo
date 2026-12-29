import json
import sys
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.exporter import build_xlsx  # noqa: E402
from app.service import fetch_totals, make_snapshot  # noqa: E402


def same_workbook(output: Path, payload: bytes) -> bool:
    try:
        with ZipFile(output) as existing, ZipFile(BytesIO(payload)) as generated:
            # openpyxl обновляет дату изменения при каждом сохранении.
            parts = set(generated.namelist())
            return parts == set(existing.namelist()) and all(
                existing.read(part) == generated.read(part) for part in parts - {"docProps/core.xml"}
            )
    except (FileNotFoundError, BadZipFile):
        return False


def main() -> None:
    settings = Settings(data_mode="mock")
    as_of = datetime(2026, 12, 29, 9, tzinfo=timezone.utc)
    products, totals = fetch_totals(settings, as_of)
    snapshot = make_snapshot(settings, as_of, products, totals, {})
    data = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    template = (ROOT / "app" / "templates" / "dashboard.html").read_text(encoding="utf-8")
    # Экранируем открывающие скобки, чтобы JSON не мог завершить HTML-скрипт.
    page = template.replace("__DEMO_SNAPSHOT__", data.replace("<", "\\u003c"), 1)
    for name, payload in {
        "docs/index.html": page.encode("utf-8"),
        "out/procurement-sample.xlsx": build_xlsx(snapshot["rows"]),
    }.items():
        output = ROOT / name
        output.parent.mkdir(parents=True, exist_ok=True)
        if output.suffix != ".xlsx" or not same_workbook(output, payload):
            output.write_bytes(payload)
        print(name)


if __name__ == "__main__":
    main()
