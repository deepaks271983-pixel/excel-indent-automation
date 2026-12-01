"""
പരീക്ഷണത്തിനുള്ള D365 F&O-style export ഫയലുകൾ (സാങ്കൽപ്പിക ഡാറ്റ).

1. d365_sales_invoice_lines_sample.xlsx — 2026 ജനുവരി–ജൂൺ invoice lines
2. d365_onhand_inventory_sample.xlsx    — Warehouse തിരിച്ചുള്ള on-hand list

Validation പരീക്ഷിക്കാൻ മനഃപൂർവ്വം ചില പിശകുകൾ ചേർത്തിട്ടുണ്ട്:
duplicate വരികൾ, ഒഴിഞ്ഞ Item / Quantity / Customer, തെറ്റായ തീയതി, returns.
നിലവിലുള്ള sample ഫയലുകൾ ഒരിക്കലും overwrite ചെയ്യില്ല.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font

from .config import DEFAULT_INVENTORY_SAMPLE, DEFAULT_SALES_SAMPLE

ITEMS = [  # item number, name, unit price, popularity weight, unit
    ("FG-1001", "Matta Rice 25kg", 1450, 10, "Bag"),
    ("FG-1002", "Sona Masoori Rice 25kg", 1325, 7, "Bag"),
    ("FG-1003", "Coconut Oil 1L", 210, 12, "Btl"),
    ("FG-1004", "Sunflower Oil 1L", 165, 9, "Btl"),
    ("FG-1005", "Sugar 50kg", 2150, 6, "Bag"),
    ("FG-1006", "Tea Powder 1kg", 420, 8, "Pkt"),
    ("FG-1007", "Coffee Powder 500g", 310, 5, "Pkt"),
    ("FG-1008", "Wheat Atta 10kg", 455, 7, "Bag"),
    ("FG-1009", "Toor Dal 1kg", 165, 6, "Pkt"),
    ("FG-1010", "Moong Dal 1kg", 140, 4, "Pkt"),
    ("FG-1011", "Chilli Powder 500g", 145, 6, "Pkt"),
    ("FG-1012", "Turmeric Powder 500g", 120, 5, "Pkt"),
    ("FG-1013", "Coriander Powder 500g", 98, 5, "Pkt"),
    ("FG-1014", "Black Pepper 250g", 230, 3, "Pkt"),
    ("FG-1015", "Cardamom 100g", 320, 2, "Pkt"),
    ("FG-1016", "Rava 1kg", 62, 4, "Pkt"),
    ("FG-1017", "Maida 1kg", 55, 4, "Pkt"),
    ("FG-1018", "Salt 1kg", 24, 8, "Pkt"),
    ("FG-1019", "Bath Soap 100g (Pack of 4)", 160, 6, "Pack"),
    ("FG-1020", "Detergent Powder 1kg", 115, 7, "Pkt"),
    ("FG-1021", "Dishwash Bar 200g", 30, 5, "Nos"),
    ("FG-1022", "Toothpaste 150g", 105, 5, "Nos"),
    ("FG-1023", "Biscuits Family Pack", 85, 6, "Pkt"),
    ("FG-1024", "Instant Noodles (Pack of 12)", 168, 4, "Pack"),
    ("FG-1025", "Jaggery 1kg", 75, 2, "Pkt"),
]

CUSTOMERS = [  # account, name, home warehouse, weight
    ("C-000101", "Sree Krishna Supermarket", "KOC-MAIN", 9),
    ("C-000102", "Al-Ameen Traders", "KOC-MAIN", 6),
    ("C-000103", "Malabar Fresh Mart", "CLT-MAIN", 8),
    ("C-000104", "Anand Stores", "TVM-MAIN", 5),
    ("C-000105", "Green Valley Hypermarket", "KOC-MAIN", 10),
    ("C-000106", "St. Mary's Provision Store", "KOC-RET", 3),
    ("C-000107", "Thrissur Wholesale Co.", "KOC-MAIN", 7),
    ("C-000108", "Kannur Agencies", "CLT-MAIN", 4),
    ("C-000109", "Capital Retail TVM", "TVM-MAIN", 6),
    ("C-000110", "Kottayam Daily Needs", "KOC-RET", 4),
    ("C-000111", "Palakkad Rice Traders", "CLT-MAIN", 5),
    ("C-000112", "Seashore Mini Mart", "TVM-MAIN", 3),
    ("C-000113", "Alappuzha Super Bazaar", "KOC-RET", 4),
    ("C-000114", "Wayanad Hill Stores", "CLT-MAIN", 2),
    ("C-000115", "Kollam Consumer Co-op", "TVM-MAIN", 5),
    ("C-000116", "Ernakulam Bulk Buyers", "KOC-MAIN", 8),
    ("C-000117", "Perinthalmanna Traders", "CLT-MAIN", 3),
    ("C-000118", "Pathanamthitta Grocers", "TVM-MAIN", 2),
]

WAREHOUSES = {"KOC-MAIN": "KOCHI", "KOC-RET": "KOCHI", "CLT-MAIN": "CALICUT", "TVM-MAIN": "TRIVANDRUM"}

SALES_HEADERS = ["Invoice date", "Invoice", "Sales order", "Line number", "Customer account",
                 "Customer name", "Item number", "Product name", "Site", "Warehouse",
                 "Quantity", "Unit", "Unit price", "Net amount", "Currency"]
INV_HEADERS = ["Item number", "Product name", "Site", "Warehouse", "Batch number",
               "Physical inventory", "Physical reserved", "Available physical",
               "Ordered in total", "Cost price"]


def make_sales_rows(seed: int = 365) -> list[list]:
    rnd = random.Random(seed)
    rows: list[list] = []
    d = date(2026, 1, 1)
    inv_no, so_no = 26000001, 5001
    while d <= date(2026, 6, 30):
        season = 1.25 if d.month in (4, 5) else (0.85 if d.month == 6 else 1.0)  # Vishu / monsoon
        n_inv = 0 if d.weekday() == 6 else rnd.randint(2, 6)                      # Sunday holiday
        for _ in range(int(round(n_inv * season))):
            acct, name, wh, _w = rnd.choices(CUSTOMERS, weights=[c[3] for c in CUSTOMERS])[0]
            if rnd.random() < 0.1:
                wh = rnd.choice(list(WAREHOUSES))
            n_lines = rnd.randint(1, 5)
            chosen = rnd.choices(ITEMS, weights=[i[3] for i in ITEMS], k=n_lines)
            picked = list({it[0]: it for it in chosen}.values())     # ഒരു invoice-ൽ ഒരു item ഒരിക്കൽ
            for ln, (item, pname, price, _p, unit) in enumerate(picked, start=1):
                qty = rnd.randint(2, 40) if price < 500 else rnd.randint(1, 12)
                disc = rnd.choice([1, 1, 1, 0.98, 0.97])
                rows.append([d, f"INV-{inv_no}", f"SO-{so_no:06d}", ln, acct, name, item, pname,
                             WAREHOUSES[wh], wh, qty, unit, price, round(qty * price * disc, 2), "INR"])
            inv_no += 1
            so_no += 1
        d += timedelta(days=1)

    # Returns (credit notes) — negative quantity
    for k in range(6):
        src = rows[rnd.randrange(len(rows))]
        rq = -max(1, int(src[10] // 4))
        rows.append([min(src[0] + timedelta(days=rnd.randint(3, 10)), date(2026, 6, 30)), f"CN-{26000100 + k}", src[2], 1,
                     src[4], src[5], src[6], src[7], src[8], src[9], rq, src[11], src[12],
                     round(rq * src[12], 2), "INR"])
    rows.sort(key=lambda r: (r[0], r[1], r[3]))

    # --- Data quality പ്രശ്നങ്ങൾ മനഃപൂർവ്വം ചേർക്കുന്നു ---
    for idx in (40, 300, 301, 777, 1200):              # 5 exact duplicates
        rows.insert(idx + 1, list(rows[idx]))
    rows[150][6] = None                                  # Item number blank
    rows[420][6] = ""                                    # Item number blank
    rows[505][10] = None                                 # Quantity blank
    rows[610][4] = None                                  # Customer account blank
    rows[650][5] = None                                  # Customer name blank (warning only)
    rows[700][0] = "31-02-2026"                          # Invalid date
    rows[820][13] = None                                 # Net amount blank -> Qty x Price
    rows[905][10] = "12 pcs"                             # Text in quantity
    return rows


def make_inventory_rows(seed: int = 2026) -> list[list]:
    rnd = random.Random(seed)
    rows: list[list] = []
    cost_ratio = 0.82
    for wh, site in WAREHOUSES.items():
        for item, pname, price, pop, _u in ITEMS:
            if wh == "KOC-RET" and pop < 4:
                continue                                  # retail WH-ൽ എല്ലാ items-ഉം ഇല്ല
            batches = 2 if item in ("FG-1001", "FG-1003") else 1
            for b in range(batches):
                phys = rnd.randint(5, 60) * (3 if price < 500 else 1) // batches
                if (item, wh) in (("FG-1015", "TVM-MAIN"), ("FG-1006", "KOC-RET")):
                    phys = 0                              # out of stock examples
                if (item, wh) == ("FG-1003", "CLT-MAIN"):
                    phys = 6                              # low stock example
                res = min(phys, rnd.randint(0, 10))
                rows.append([item, pname, site, wh, f"B26-{rnd.randint(100, 999)}-{b + 1}", phys, res,
                             phys - res, rnd.choice([0, 0, 0, 25, 50, 100]),
                             round(price * cost_ratio, 2)])
    rows.append(["FG-1099", "Ghee 500ml (new item)", "KOCHI", "KOC-MAIN", "B26-001-1",
                 40, 0, 40, 0, 290.0])
    rows.insert(10, list(rows[10]))                       # exact duplicate
    rows.insert(30, list(rows[30]))                       # exact duplicate
    rows[50][3] = None                                    # Warehouse blank
    rows[60][7] = -4                                      # negative available
    rows[60][5] = 0
    rows[60][6] = 4
    return rows


def _write(path: Path, title: str, headers: list[str], rows: list[list], date_cols=()) -> Path:
    if path.exists():
        print(f"  • {path.name} നിലവിലുണ്ട് — മാറ്റം വരുത്തുന്നില്ല.")
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append(r)
    for col in date_cols:
        for (cell,) in ws.iter_rows(min_row=2, min_col=col, max_col=col):
            cell.number_format = "dd-mm-yyyy"
    ws.freeze_panes = "A2"
    with open(path, "xb") as fh:                          # exclusive create — overwrite ഇല്ല
        wb.save(fh)
    print(f"  ✓ Sample ഉണ്ടാക്കി: {path}  ({len(rows)} വരികൾ)")
    return path


def create_samples(sales_path: Path = DEFAULT_SALES_SAMPLE,
                   inventory_path: Path = DEFAULT_INVENTORY_SAMPLE) -> tuple[Path, Path]:
    return (_write(Path(sales_path), "Invoice journal lines", SALES_HEADERS, make_sales_rows(),
                   date_cols=(1,)),
            _write(Path(inventory_path), "On-hand list", INV_HEADERS, make_inventory_rows()))
