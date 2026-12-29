from datetime import datetime, timedelta

from .config import CABINETS
from .models import Listing, Product

# Артикул, товар, категория, себестоимость, цена, короб, срок, средний спрос, покрытие.
ITEMS = (
    ("HM-101", "Органайзер для холодильника, 3 л", "Хранение", 188, 549, 12, 8, 10, 3),
    ("KT-204", "Термокружка стальная, 450 мл", "Посуда", 412, 1190, 8, 12, 7, 5),
    ("TX-316", "Полотенца вафельные, 3 шт.", "Текстиль", 215, 649, 10, 7, 8, 4),
    ("HM-108", "Короб складной для белья, 28 л", "Хранение", 365, 999, 6, 9, 6, 9),
    ("KT-220", "Набор разделочных досок, 3 шт.", "Посуда", 329, 899, 8, 10, 6, 11),
    ("CL-402", "Салфетки из микрофибры, 6 шт.", "Уборка", 145, 459, 12, 5, 8, 12),
    ("TX-330", "Коврик для ванной, 50 × 80 см", "Текстиль", 350, 949, 6, 8, 5, 19),
    ("HM-126", "Плечики бархатные, 10 шт.", "Хранение", 293, 859, 10, 11, 5, 26),
    ("KT-243", "Бутылка спортивная, 750 мл", "Посуда", 248, 749, 12, 8, 6, 33),
    ("CL-418", "Щётка для посуды со сменной насадкой", "Уборка", 145, 479, 12, 6, 4, 36),
    ("HM-144", "Вакуумные пакеты, 5 шт.", "Хранение", 232, 699, 10, 7, 4, 29),
    ("KT-259", "Банки для специй, 6 шт.", "Посуда", 469, 1290, 6, 14, 4, 61),
    ("TX-359", "Фартук кухонный, графит", "Текстиль", 227, 699, 8, 9, 3, 57),
    ("CL-445", "Ролик для одежды со сменными блоками", "Уборка", 163, 429, 12, 7, 3, 74),
)


def mock_catalog() -> list[Product]:
    products = []
    for i, (sku, name, category, cost, price, pack, lead, _, _) in enumerate(ITEMS):
        listings = {}
        for index, cabinet in enumerate(CABINETS):
            listings[cabinet] = Listing(
                nm_id=310210000 + 100 * index + i if index < 2 else None,
                chrt_id=839800000 + 100 * index + i if index < 2 else None,
                offer_id=f"DOM-{i + 41:03}" if index == 2 else "",
                ozon_sku=1910200000 + i if index == 2 else None,
                barcode=f"20057384{index}{i:04}",
                price=price + (0, -20, 40)[index],
                commission_pct=(20, 22, 18)[index],
                logistics=48 + (cost // 26) + 4 * index,
                incoming_supply=5 if i in (3, 7) and index == 0 else 0,
            )
        products.append(Product(
            sku=sku, name=name, category=category, cost=cost,
            pack_size=pack, lead_time_days=lead, listings=listings,
        ))
    return products


def _quantity(i: int, index: int, day: int) -> int:
    demand = ITEMS[i][7]
    weekly = (0, 1, 0, -1, 0, -1, 1)
    return max(0, demand - (0, 2, 1)[index] + weekly[(day + i + index) % 7])


def _stock(i: int, index: int) -> tuple[int, int, int, int]:
    demand, cover = ITEMS[i][7:]
    available = (demand - (0, 2, 1)[index]) * (cover + (0, -1, 2)[index])
    if i == 2 and index == 1:
        available = 0
    outgoing = 1 + (i + index) % 6
    returns = int(i % 3 == 0)
    inbound = 6 if index == 2 and i in (4, 8, 11) else 0
    return available, outgoing, returns, inbound


def wb_payload(cabinet: str, as_of: datetime) -> tuple[list[dict], dict]:
    index = CABINETS.index(cabinet)
    orders, stocks = [], []
    for i, product in enumerate(mock_catalog()):
        listing = product.listings[cabinet]
        available, outgoing, returns, _ = _stock(i, index)
        for location, quantity in enumerate((available * 2 // 3, available - available * 2 // 3)):
            stocks.append({
                "nmId": listing.nm_id, "chrtId": listing.chrt_id,
                "warehouseId": 507 + location, "warehouseName": ("Коледино", "Казань")[location],
                "regionName": ("Центральный", "Приволжский")[location], "countryName": "Россия",
                "quantity": quantity, "inWayToClient": outgoing if location == 0 else 0,
                "inWayFromClient": returns if location == 0 else 0,
            })
        for day in range(30):
            date = (as_of - timedelta(days=day, hours=2)).replace(tzinfo=None).isoformat()
            quantity = _quantity(i, index, day)
            for unit in range(quantity + int(day % 11 == 0)):
                orders.append({
                    "date": date, "lastChangeDate": date, "srid": f"{index}.{i}.{day}.{unit}.0.0",
                    "warehouseName": "Коледино", "nmId": listing.nm_id, "barcode": listing.barcode,
                    "supplierArticle": f"WB{index}-{i:04}", "isCancel": unit == quantity,
                    "finishedPrice": listing.price,
                })
    return orders, {"data": {"items": stocks}}


def ozon_payload(as_of: datetime) -> tuple[dict, dict]:
    index = 2
    stocks, postings = [], []
    for i, product in enumerate(mock_catalog()):
        listing = product.listings[CABINETS[index]]
        available, outgoing, returns, inbound = _stock(i, index)
        for location, quantity in enumerate((available * 3 // 4, available - available * 3 // 4)):
            stocks.append({
                "sku": listing.ozon_sku, "offer_id": listing.offer_id, "name": product.name,
                "warehouse_id": 1020001 + location,
                "warehouse_name": ("Хоругвино", "Казань РФЦ")[location],
                "cluster_id": 20 + location, "available_stock_count": quantity,
                "outbound_pending_delivery": outgoing if location == 0 else 0,
                "return_from_customer_stock_count": returns if location == 0 else 0,
                "transit_stock_count": inbound if location == 0 else 0,
            })
        for day in range(30):
            date = (as_of - timedelta(days=day, hours=3)).isoformat()
            quantity = _quantity(i, index, day)
            if quantity:
                postings.append({
                    "posting_number": f"0638{i:03}{day:02}-0011-1",
                    "status": "delivering" if day < 2 else "delivered",
                    "in_process_at": date,
                    "products": [{"sku": listing.ozon_sku, "offer_id": listing.offer_id,
                                  "quantity": quantity, "price": f"{listing.price:.2f}"}],
                })
            if day == 2:
                postings.append({
                    "posting_number": f"0638{i:03}{day:02}-0012-1", "status": "cancelled",
                    "in_process_at": date,
                    "products": [{"sku": listing.ozon_sku, "offer_id": listing.offer_id,
                                  "quantity": 1, "price": f"{listing.price:.2f}"}],
                })
    return {"items": stocks}, {"result": {"postings": postings, "has_next": False}}
