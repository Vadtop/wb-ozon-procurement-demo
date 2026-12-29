from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

STATUS_NAMES = {
    "CRITICAL": "Критично",
    "WARNING": "Мало запаса",
    "OK": "В норме",
    "OVERSTOCK": "Избыток",
}

COMMON = (
    ("status", "Статус"), ("sales_14", "Заказы 14 дн, шт."), ("sales_30", "Заказы 30 дн, шт."),
    ("velocity_14", "Темп 14 дн, шт./дн"), ("velocity_30", "Темп 30 дн, шт./дн"),
    ("available", "Доступно, шт."), ("in_way_to_client", "К покупателям, шт."),
    ("in_way_from_client", "Возвраты в пути, шт."), ("incoming_supply", "Поставки в пути, шт."),
    ("eligible_stock", "В расчёте, шт."), ("days_of_cover", "Запас, дн"),
    ("order_qty", "К заказу, шт."), ("order_value", "Закупка, ₽"), ("price", "Цена, ₽"),
    ("commission_pct", "Комиссия, %"), ("commission", "Комиссия, ₽"), ("logistics", "Логистика, ₽"),
    ("cost", "Себестоимость, ₽"), ("margin", "Маржа, ₽"), ("margin_pct", "Маржа, %"),
    ("safety_guard", "Проверка остатков"),
)
PRODUCT = (("sku", "SKU"), ("name", "Товар"), ("category", "Категория"))
PACK = (("pack_size", "Короб, шт."), ("lead_time_days", "Срок поставки, дн"))


def _write_sheet(sheet, columns, rows) -> None:
    sheet.append([title for _, title in columns])
    for row in rows:
        values = [row.get(key) for key, _ in columns]
        values = [ILLEGAL_CHARACTERS_RE.sub("", value) if isinstance(value, str) else value for value in values]
        sheet.append(values)
        for cell, (key, _) in zip(sheet[sheet.max_row], columns):
            if isinstance(cell.value, str):
                cell.data_type = "s"
            if key == "status":
                colors = {"CRITICAL": "FCE2DA", "WARNING": "FFF0CC", "OK": "DDF3E8", "OVERSTOCK": "E8E8FD"}
                cell.fill = PatternFill("solid", fgColor=colors[cell.value])
                cell.value = STATUS_NAMES[cell.value]
            elif isinstance(cell.value, float):
                cell.number_format = "#,##0.00"
    for column in sheet.columns:
        width = max(len(str(cell.value)) if cell.value is not None else 0 for cell in column)
        sheet.column_dimensions[get_column_letter(column[0].column)].width = min(max(width + 3, 12), 44)
    for cell in sheet[1]:
        cell.fill = PatternFill("solid", fgColor="172A2B")
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(vertical="center")
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            if isinstance(cell.value, str):
                cell.alignment = Alignment(vertical="center", wrap_text=True)
    sheet.row_dimensions[1].height = 28
    sheet.freeze_panes = "C2"
    sheet.auto_filter.ref = sheet.dimensions
    sheet.protection.sheet = True
    sheet.protection.autoFilter = False


def build_xlsx(rows: list[dict]) -> bytes:
    workbook = Workbook()
    workbook.active.title = "Закупка"
    workbook.security.lockStructure = True
    summary = [
        {**row, "safety_guard": "Проверить остатки в кабинетах" if row["safety_guard"] else ""}
        for row in rows
    ]
    details = [
        {**{key: row[key] for key, _ in PRODUCT + PACK}, **detail}
        for row in rows for detail in row["cabinets"]
    ]
    _write_sheet(workbook.active, PRODUCT + COMMON + PACK, summary)
    _write_sheet(workbook.create_sheet("По кабинетам"),
                 PRODUCT + (("cabinet", "Кабинет"), ("external_id", "Артикул МП")) + COMMON + PACK, details)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def telegram_preview(rows: list[dict]) -> str:
    critical = [row for row in rows if row["status"] == "CRITICAL"]
    if not critical:
        return "Критичных позиций нет."
    lines = [f"Закупки WB + Ozon · критичных SKU: {len(critical)}"]
    for row in critical[:8]:
        details = [detail for detail in row["cabinets"] if detail["status"] == "CRITICAL"]
        coverage = min(detail["days_of_cover"] for detail in details)
        blocked = any(detail["safety_guard"] for detail in details)
        quantity = sum(detail["order_qty"] for detail in details)
        cabinets = ", ".join(detail["cabinet"] for detail in details)
        name = " ".join(row["name"].split())
        sku = " ".join(row["sku"].split())
        action = f"заказать {quantity} шт."
        if blocked:
            action = f"{action} · проверить остаток" if quantity else "проверить остаток"
        lines.append(f"• {sku} {name} · {coverage:.2f} дн · {action}\n  {cabinets}")
    if len(critical) > 8:
        lines.append(f"Ещё позиций: {len(critical) - 8}")
    return "\n".join(lines)
