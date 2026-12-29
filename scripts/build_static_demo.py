import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.exporter import build_xlsx  # noqa: E402
from app.service import fetch_totals, make_snapshot  # noqa: E402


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
        output.write_bytes(payload)
        print(name)


if __name__ == "__main__":
    main()
