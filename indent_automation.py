#!/usr/bin/env python3
"""
Excel Indent Automation System
==============================

ഓരോ ഉൽപ്പന്നത്തിനും എത്ര സ്റ്റോക്ക് ഓർഡർ (Indent) ചെയ്യണം എന്ന് കണക്കാക്കി,
Excel formulas, Dashboard, Summary എന്നിവയോടുകൂടിയ പുതിയ ഒരു Excel റിപ്പോർട്ട്
ഉണ്ടാക്കുന്നു.

കണക്ക് (Calculation):
    Required Stock   = Average Daily Sales × Target Stock Days   (default 15)
    Suggested Indent = MAX(0, Required Stock − Current Stock)

സുരക്ഷ: ഇൻപുട്ട് ഫയൽ read-only ആയി മാത്രം തുറക്കുന്നു. നിലവിലുള്ള ഒരു ഫയലും
ഒരിക്കലും overwrite ചെയ്യില്ല — ഔട്ട്പുട്ട് പേര് നിലവിലുണ്ടെങ്കിൽ _1, _2 ...
എന്ന് ചേർത്ത് പുതിയ പേര് ഉപയോഗിക്കും.

Usage:
    python indent_automation.py --create-sample
    python indent_automation.py                       # sample data ഉപയോഗിച്ച്
    python indent_automation.py -i stock.xlsx --target-days 20
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, PieChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.formatting.rule import CellIsRule, DataBarRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

DEFAULT_TARGET_DAYS = 15
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SAMPLE_PATH = BASE_DIR / "sample_data" / "products_sample.xlsx"
DEFAULT_OUTPUT_DIR = BASE_DIR / "output"

# ---------------------------------------------------------------------------
# Sample data — 10 ഉൽപ്പന്നങ്ങൾ (Product, Avg Daily Sales, Current Stock)
# ---------------------------------------------------------------------------
SAMPLE_PRODUCTS = [
    ("Rice (Matta) 5kg", 40, 350),
    ("Coconut Oil 1L", 25, 500),
    ("Sugar 1kg", 30, 120),
    ("Tea Powder 250g", 18, 300),
    ("Wheat Flour (Atta) 5kg", 22, 90),
    ("Toor Dal 1kg", 15, 225),
    ("Milk Powder 500g", 12.5, 120),
    ("Salt 1kg", 20, 450),
    ("Bath Soap 100g", 35, 300),
    ("Detergent Powder 1kg", 10, 0),
]

# ---------------------------------------------------------------------------
# Styles
# ---------------------------------------------------------------------------
NAVY = "1F3864"
BLUE = "2F5597"
LIGHT = "D9E2F3"
ZEBRA = "F2F5FB"
WHITE = "FFFFFF"

TITLE_FONT = Font(name="Calibri", size=18, bold=True, color=NAVY)
SUBTITLE_FONT = Font(name="Calibri", size=10, italic=True, color="595959")
HEADER_FONT = Font(name="Calibri", size=11, bold=True, color=WHITE)
HEADER_FILL = PatternFill("solid", fgColor=BLUE)
INPUT_FONT = Font(name="Calibri", size=11, color="0000FF")  # blue = editable input
BOLD = Font(name="Calibri", size=11, bold=True)
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)

FMT_QTY = "#,##0.0"
FMT_INT = "#,##0"

# Indent sheet layout
HEADER_ROW = 4
FIRST_DATA_ROW = 5
COLUMNS = [
    # (header, width)
    ("No.", 6),
    ("Product Name", 28),
    ("Average Daily Sales", 14),
    ("Current Stock", 13),
    ("Target Stock Days", 13),
    ("Required Stock", 14),
    ("Suggested Indent", 14),
    ("Stock Cover (Days)", 13),
    ("Status", 11),
]
# ഇൻപുട്ടിൽ "Indent" കോളം ഉണ്ടെങ്കിൽ മാത്രം ചേർക്കുന്ന comparison കോളങ്ങൾ (J, K, L)
COMPARE_COLUMNS = [
    ("Existing Indent", 13),
    ("Difference (Calc − Existing)", 15),
    ("Remark", 12),
]
MATCH_TOLERANCE = 0.5  # വ്യത്യാസം ±0.5-നുള്ളിൽ ആണെങ്കിൽ MATCH
CHART_TOP_N = 15        # Dashboard charts-ൽ Indent ഏറ്റവും കൂടിയ 15 ഉൽപ്പന്നങ്ങൾ
RANK_KEY_COL = "Z"      # Indent sheet-ലെ hidden helper (ഒരേ Indent ഉള്ളവയെ വേർതിരിക്കാൻ)

# Settings sheet: target-days cell
SETTINGS_SHEET = "Settings"
TARGET_DAYS_CELL = "$B$4"


# ---------------------------------------------------------------------------
# Data model & pure calculations (tests ഇവ നേരിട്ട് പരിശോധിക്കുന്നു)
# ---------------------------------------------------------------------------
@dataclass
class Product:
    name: str
    avg_daily_sales: float
    current_stock: float
    target_days: Optional[float] = None  # None => Settings-ലെ default
    existing_indent: Optional[float] = None  # ഇൻപുട്ട് ഫയലിൽ നേരത്തെ ഇട്ട Indent (ഉണ്ടെങ്കിൽ)


def calculate_required_stock(avg_daily_sales: float, target_days: float = DEFAULT_TARGET_DAYS) -> float:
    """Required Stock = Average Daily Sales × Target Stock Days."""
    return avg_daily_sales * target_days


def calculate_suggested_indent(required_stock: float, current_stock: float) -> float:
    """Suggested Indent = MAX(0, Required Stock − Current Stock)."""
    return max(0, required_stock - current_stock)


def calculate_stock_cover(current_stock: float, avg_daily_sales: float) -> Optional[float]:
    """നിലവിലെ സ്റ്റോക്ക് എത്ര ദിവസം തികയും. Sales 0 ആണെങ്കിൽ None."""
    return current_stock / avg_daily_sales if avg_daily_sales > 0 else None


def calculate_status(indent: float, cover: Optional[float], target_days: float) -> str:
    """OK = ഓർഡർ വേണ്ട; ORDER = ഓർഡർ വേണം; URGENT = cover, target-ന്റെ പകുതിയിൽ താഴെ."""
    if indent <= 0:
        return "OK"
    if cover is not None and cover < target_days / 2:
        return "URGENT"
    return "ORDER"


def calculate_comparison(suggested: float, existing: Optional[float]) -> tuple[Optional[float], str]:
    """Difference = Suggested − Existing.
    INCREASE = കൂടുതൽ വേണം, REDUCE = നേരത്തെ ഇട്ടത് കൂടുതലാണ്, MATCH = ഏകദേശം തുല്യം."""
    if existing is None:
        return None, "-"
    diff = suggested - existing
    if abs(diff) < MATCH_TOLERANCE:
        return diff, "MATCH"
    return diff, "INCREASE" if diff > 0 else "REDUCE"


def calculate_row(p: Product, default_days: float = DEFAULT_TARGET_DAYS) -> dict:
    days = p.target_days if p.target_days is not None else default_days
    required = calculate_required_stock(p.avg_daily_sales, days)
    indent = calculate_suggested_indent(required, p.current_stock)
    cover = calculate_stock_cover(p.current_stock, p.avg_daily_sales)
    return {
        "name": p.name,
        "avg_daily_sales": p.avg_daily_sales,
        "current_stock": p.current_stock,
        "target_days": days,
        "required_stock": required,
        "suggested_indent": indent,
        "stock_cover": cover,
        "status": calculate_status(indent, cover, days),
        "existing_indent": p.existing_indent,
        "difference": calculate_comparison(indent, p.existing_indent)[0],
        "remark": calculate_comparison(indent, p.existing_indent)[1],
    }


# ---------------------------------------------------------------------------
# File safety — ഒരിക്കലും overwrite ചെയ്യില്ല
# ---------------------------------------------------------------------------
def safe_output_path(path: Path) -> Path:
    """path നിലവിലുണ്ടെങ്കിൽ name_1.xlsx, name_2.xlsx ... എന്ന് ഒഴിവുള്ള പേര് തിരികെ നൽകും."""
    path = Path(path)
    if not path.exists():
        return path
    n = 1
    while True:
        candidate = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def save_new_workbook(wb: Workbook, path: Path) -> Path:
    """പുതിയ ഫയലായി മാത്രം save ചെയ്യുന്നു ('x' mode — ഫയൽ ഉണ്ടെങ്കിൽ പരാജയപ്പെടും)."""
    path = safe_output_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as fh:  # exclusive create: race condition-ലും overwrite ഇല്ല
        wb.save(fh)
    return path


# ---------------------------------------------------------------------------
# Step 1: Sample input file
# ---------------------------------------------------------------------------
def create_sample_input(path: Path = DEFAULT_SAMPLE_PATH) -> Path:
    """10 ഉൽപ്പന്നങ്ങളുള്ള sample input. ഫയൽ നിലവിലുണ്ടെങ്കിൽ തൊടില്ല."""
    path = Path(path)
    if path.exists():
        print(f"ℹ️  Sample ഫയൽ നിലവിലുണ്ട് — മാറ്റം വരുത്തുന്നില്ല: {path}")
        return path
    wb = Workbook()
    ws = wb.active
    ws.title = "Stock"
    ws.append(["Product Name", "Average Daily Sales", "Current Stock"])
    for name, avg, stock in SAMPLE_PRODUCTS:
        ws.append([name, avg, stock])
    for cell in ws[1]:
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = CENTER
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 20
    ws.column_dimensions["C"].width = 15
    ws.freeze_panes = "A2"
    saved = save_new_workbook(wb, path)
    print(f"✅ Sample input ഉണ്ടാക്കി: {saved}")
    return saved


# ---------------------------------------------------------------------------
# Step 2: Read input (read-only)
# ---------------------------------------------------------------------------
HEADER_ALIASES = {
    "name": {"product name", "product", "item", "item name", "name"},
    "avg": {"average daily sales", "avg daily sales", "avg sales", "daily sales", "average sales"},
    "stock": {"current stock", "stock", "closing stock", "stock on hand", "qty in stock"},
    "days": {"target stock days", "target days", "stock days"},
    # നേരത്തെ ഇട്ട Indent — comparison-ന് മാത്രം
    "existing": {"indent", "existing indent", "current indent", "planned indent", "indent qty"},
    # ഒരു കാലയളവിലെ മൊത്തം വിൽപ്പന (--sales-days ഉപയോഗിച്ച് ദിവസ ശരാശരി ആക്കും)
    "period_sales": {"sale qty", "sales qty", "sale quantity", "sales quantity", "total sales", "total sale qty"},
}


def _norm(value) -> str:
    return " ".join(str(value).strip().lower().split()) if value is not None else ""


def _to_number(value, field: str, row: int) -> float:
    if value is None or (isinstance(value, str) and not value.strip()):
        return 0.0
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"Row {row}: '{field}' സംഖ്യയല്ല: {value!r}") from None
    if num < 0:
        raise ValueError(f"Row {row}: '{field}' നെഗറ്റീവ് ആകാൻ പാടില്ല: {num}")
    return num


def read_products(path: Path, sales_days: Optional[float] = None) -> list[Product]:
    """ഇൻപുട്ട് Excel read-only ആയി വായിക്കുന്നു. ഫയൽ save ചെയ്യുന്നില്ല.

    'Average Daily Sales' ഇല്ലാതെ 'Sale Qty' (ഒരു കാലയളവിലെ മൊത്തം വിൽപ്പന) മാത്രമുള്ള
    ഫയലുകൾക്ക് sales_days നൽകണം: Average Daily Sales = Sale Qty ÷ sales_days.
    """
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()

    # Header row കണ്ടെത്തുക (ആദ്യ 10 വരികളിൽ)
    col = None
    header_idx = None
    for idx, row in enumerate(rows[:10]):
        found = {}
        for c, value in enumerate(row):
            key = _norm(value)
            for field, aliases in HEADER_ALIASES.items():
                if key in aliases and field not in found:
                    found[field] = c
        if {"name", "stock"} <= found.keys() and ({"avg", "period_sales"} & found.keys()):
            col, header_idx = found, idx
            break
    if col is None:
        raise ValueError(
            "Header കണ്ടെത്താനായില്ല. 'Product Name', 'Current Stock', കൂടാതെ "
            "'Average Daily Sales' അല്ലെങ്കിൽ 'Sale Qty' എന്നീ കോളങ്ങൾ ആവശ്യമാണ്."
        )
    use_period = "avg" not in col
    if use_period and not sales_days:
        raise ValueError(
            "ഫയലിൽ 'Average Daily Sales' ഇല്ല, 'Sale Qty' മാത്രമേയുള്ളൂ. ആ വിൽപ്പന എത്ര "
            "ദിവസത്തേതാണെന്ന് --sales-days ഉപയോഗിച്ച് നൽകുക (ഉദാ: 7 മാസം = --sales-days 210)."
        )
    sales_key = "period_sales" if use_period else "avg"

    products: list[Product] = []
    for offset, row in enumerate(rows[header_idx + 1:], start=header_idx + 2):
        get = lambda f: row[col[f]] if f in col and col[f] < len(row) else None  # noqa: E731
        name = get("name")
        if name is None or not str(name).strip():
            continue  # ഒഴിഞ്ഞ വരി ഒഴിവാക്കുന്നു
        if get(sales_key) in (None, "") and get("stock") in (None, ""):
            continue  # "Stock Value" പോലുള്ള total/കുറിപ്പ് വരികൾ ഒഴിവാക്കുന്നു
        sales = _to_number(get(sales_key), "Sale Qty" if use_period else "Average Daily Sales", offset)
        days_raw = get("days")
        days = None
        if days_raw not in (None, ""):
            days = _to_number(days_raw, "Target Stock Days", offset)
        existing_raw = get("existing")
        existing = None
        if existing_raw not in (None, ""):
            existing = _to_number(existing_raw, "Indent", offset)
        products.append(
            Product(
                name=str(name).strip(),
                avg_daily_sales=sales / sales_days if use_period else sales,
                current_stock=_to_number(get("stock"), "Current Stock", offset),
                target_days=days,
                existing_indent=existing,
            )
        )
    if not products:
        raise ValueError("ഇൻപുട്ട് ഫയലിൽ ഉൽപ്പന്നങ്ങളൊന്നുമില്ല.")
    return products


# ---------------------------------------------------------------------------
# Step 3: Build report workbook
# ---------------------------------------------------------------------------
def _title(ws, text: str, subtitle: str, last_col: str) -> None:
    ws["A1"] = text
    ws["A1"].font = TITLE_FONT
    ws.merge_cells(f"A1:{last_col}1")
    ws["A2"] = subtitle
    ws["A2"].font = SUBTITLE_FONT
    ws.merge_cells(f"A2:{last_col}2")
    ws.row_dimensions[1].height = 30
    ws.sheet_view.showGridLines = False


def _build_settings(wb: Workbook, target_days: float) -> None:
    ws = wb.create_sheet(SETTINGS_SHEET)
    _title(ws, "Settings", "നീല നിറത്തിലുള്ള സെല്ലുകൾ മാറ്റാം — എല്ലാ കണക്കുകളും സ്വയം പുതുക്കും", "D")
    ws["A4"] = "Target Stock Days (default)"
    ws["A4"].font = BOLD
    ws["B4"] = target_days
    ws["B4"].font = INPUT_FONT
    ws["B4"].fill = PatternFill("solid", fgColor="FFF2CC")
    ws["B4"].border = BORDER
    ws["B4"].alignment = CENTER
    ws["C4"] = "Indent sheet-ൽ Target Days ഒഴിഞ്ഞ ഉൽപ്പന്നങ്ങൾക്ക് ഈ മൂല്യം ഉപയോഗിക്കും"
    ws["C4"].font = SUBTITLE_FONT
    dv = DataValidation(type="decimal", operator="greaterThan", formula1="0",
                        showErrorMessage=True, error="0-ൽ കൂടിയ സംഖ്യ നൽകുക")
    ws.add_data_validation(dv)
    dv.add("B4")

    notes = [
        ("Formulas", ""),
        ("Required Stock", "= Average Daily Sales × Target Stock Days"),
        ("Suggested Indent", "= MAX(0, Required Stock − Current Stock)"),
        ("Stock Cover (Days)", "= Current Stock ÷ Average Daily Sales"),
        ("Status", "OK: ഓർഡർ വേണ്ട | ORDER: ഓർഡർ ചെയ്യുക | URGENT: cover < target-ന്റെ പകുതി"),
    ]
    for i, (k, v) in enumerate(notes, start=6):
        ws.cell(row=i, column=1, value=k).font = BOLD
        ws.cell(row=i, column=2, value=v)
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 60


def _build_indent_sheet(ws, products: list[Product]) -> int:
    """Indent sheet — എല്ലാ കണക്കുകളും Excel formulas ആയി. last data row തിരികെ നൽകും."""
    has_cmp = any(p.existing_indent is not None for p in products)
    columns = COLUMNS + (COMPARE_COLUMNS if has_cmp else [])
    last_col = get_column_letter(len(columns))
    _title(ws, "Stock Indent Report",
           f"Generated: {datetime.now():%d-%m-%Y %H:%M}  |  Blue = input, Black = formula",
           last_col)

    for c, (header, width) in enumerate(columns, start=1):
        cell = ws.cell(row=HEADER_ROW, column=c, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = CENTER
        cell.border = BORDER
        ws.column_dimensions[get_column_letter(c)].width = width
    ws.row_dimensions[HEADER_ROW].height = 32

    target_ref = f"{SETTINGS_SHEET}!{TARGET_DAYS_CELL}"
    for i, p in enumerate(products):
        r = FIRST_DATA_ROW + i
        values = [
            i + 1,
            p.name,
            p.avg_daily_sales,
            p.current_stock,
            p.target_days if p.target_days is not None else f"={target_ref}",
            f"=C{r}*E{r}",                                   # Required Stock
            f"=MAX(0,F{r}-D{r})",                            # Suggested Indent
            f'=IF(C{r}>0,D{r}/C{r},"-")',                    # Stock Cover
            f'=IF(G{r}<=0,"OK",IF(AND(C{r}>0,H{r}<E{r}/2),"URGENT","ORDER"))',
        ]
        if has_cmp:
            values += [
                p.existing_indent,                                   # Existing Indent
                f'=IF(J{r}="","-",G{r}-J{r})',                       # Difference
                f'=IF(J{r}="","-",IF(ABS(K{r})<{MATCH_TOLERANCE},"MATCH",'
                f'IF(K{r}>0,"INCREASE","REDUCE")))',                 # Remark
            ]
        for c, v in enumerate(values, start=1):
            cell = ws.cell(row=r, column=c, value=v)
            cell.border = BORDER
            if i % 2:
                cell.fill = PatternFill("solid", fgColor=ZEBRA)
            if c in (3, 4, 10) or (c == 5 and p.target_days is not None):
                cell.font = INPUT_FONT
            if c in (1, 9, 12):
                cell.alignment = Alignment(horizontal="center")
        ws.cell(row=r, column=3).number_format = FMT_QTY
        ws.cell(row=r, column=4).number_format = FMT_QTY
        ws.cell(row=r, column=5).number_format = FMT_INT
        ws.cell(row=r, column=6).number_format = FMT_QTY
        ws.cell(row=r, column=7).number_format = FMT_QTY
        ws.cell(row=r, column=8).number_format = FMT_QTY
        ws.cell(row=r, column=7).font = BOLD
        ws[f"{RANK_KEY_COL}{r}"] = f"=G{r}+ROW()/1000000000"  # Top-N ranking-ന് unique key
        if has_cmp:
            ws.cell(row=r, column=10).number_format = FMT_QTY
            ws.cell(row=r, column=11).number_format = "+#,##0.0;-#,##0.0;0.0"
            ws.cell(row=r, column=11).alignment = Alignment(horizontal="right")

    last = FIRST_DATA_ROW + len(products) - 1
    total = last + 1
    ws.cell(row=total, column=2, value="TOTAL")
    for c in (3, 4, 6, 7) + ((10, 11) if has_cmp else ()):
        L = get_column_letter(c)
        ws.cell(row=total, column=c, value=f"=SUM({L}{FIRST_DATA_ROW}:{L}{last})").number_format = FMT_QTY
    if has_cmp:
        ws.cell(row=total, column=11).number_format = "+#,##0.0;-#,##0.0;0.0"
    for c in range(1, len(columns) + 1):
        cell = ws.cell(row=total, column=c)
        cell.font = BOLD
        cell.fill = PatternFill("solid", fgColor=LIGHT)
        cell.border = BORDER

    # Conditional formatting: Status colours + data bar on indent
    status_rng = f"I{FIRST_DATA_ROW}:I{last}"
    for text, bg, fg in (("URGENT", "F8CBAD", "9C0006"), ("ORDER", "FFE699", "7F6000"), ("OK", "C6EFCE", "006100")):
        ws.conditional_formatting.add(
            status_rng,
            CellIsRule(operator="equal", formula=[f'"{text}"'],
                       fill=PatternFill("solid", fgColor=bg), font=Font(bold=True, color=fg)),
        )
    ws.conditional_formatting.add(
        f"G{FIRST_DATA_ROW}:G{last}",
        DataBarRule(start_type="num", start_value=0, end_type="max", color="5B9BD5"),
    )
    if has_cmp:
        for text, bg, fg in (("REDUCE", "FCE4D6", "C65911"), ("INCREASE", "F8CBAD", "9C0006"),
                             ("MATCH", "C6EFCE", "006100")):
            ws.conditional_formatting.add(
                f"L{FIRST_DATA_ROW}:L{last}",
                CellIsRule(operator="equal", formula=[f'"{text}"'],
                           fill=PatternFill("solid", fgColor=bg), font=Font(bold=True, color=fg)),
            )

    ws[f"{RANK_KEY_COL}{HEADER_ROW}"] = "RankKey"
    ws.column_dimensions[RANK_KEY_COL].hidden = True
    ws.freeze_panes = ws.cell(row=FIRST_DATA_ROW, column=3)
    ws.auto_filter.ref = f"A{HEADER_ROW}:{last_col}{last}"
    ws.print_title_rows = f"{HEADER_ROW}:{HEADER_ROW}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0  # നീളത്തിൽ ആവശ്യമുള്ളത്ര പേജുകൾ
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    return last


def _build_summary(wb: Workbook, last: int, has_cmp: bool = False) -> None:
    ws = wb.create_sheet("Summary")
    _title(ws, "Indent Summary", "എല്ലാ മൂല്യങ്ങളും Indent sheet-ൽ നിന്നുള്ള live formulas ആണ്", "D")
    rng = lambda L: f"Indent!{L}{FIRST_DATA_ROW}:{L}{last}"  # noqa: E731

    ws["A4"], ws["B4"] = "Metric", "Value"
    metrics = [
        ("Total Products", f"=COUNTA({rng('B')})", FMT_INT),
        ("Total Average Daily Sales", f"=SUM({rng('C')})", FMT_QTY),
        ("Total Current Stock", f"=SUM({rng('D')})", FMT_QTY),
        ("Total Required Stock", f"=SUM({rng('F')})", FMT_QTY),
        ("Total Suggested Indent", f"=SUM({rng('G')})", FMT_QTY),
        ("Products to Order", f'=COUNTIF({rng("G")},">0")', FMT_INT),
        ("Products OK (no order)", f'=COUNTIF({rng("I")},"OK")', FMT_INT),
        ("Urgent Products", f'=COUNTIF({rng("I")},"URGENT")', FMT_INT),
        ("Overall Stock Cover (Days)", '=IF(B6>0,B7/B6,0)', FMT_QTY),
        ("Highest Indent Qty", f"=MAX({rng('G')})", FMT_QTY),
        ("Highest Indent Product",
         f'=IF(B14>0,INDEX({rng("B")},MATCH(B14,{rng("G")},0)),"-")', None),
    ]
    for i, (label, formula, fmt) in enumerate(metrics, start=5):
        ws.cell(row=i, column=1, value=label)
        cell = ws.cell(row=i, column=2, value=formula)
        if fmt:
            cell.number_format = fmt

    # Status breakdown
    ws["D4"], ws["E4"], ws["F4"] = "Status", "Products", "Indent Qty"
    for i, status in enumerate(("URGENT", "ORDER", "OK"), start=5):
        ws.cell(row=i, column=4, value=status)
        ws.cell(row=i, column=5, value=f'=COUNTIF({rng("I")},D{i})').number_format = FMT_INT
        ws.cell(row=i, column=6, value=f'=SUMIF({rng("I")},D{i},{rng("G")})').number_format = FMT_QTY

    for ref in ("A4", "B4", "D4", "E4", "F4"):
        ws[ref].font = HEADER_FONT
        ws[ref].fill = HEADER_FILL
        ws[ref].alignment = CENTER
    for row in ws.iter_rows(min_row=5, max_row=4 + len(metrics), min_col=1, max_col=2):
        for cell in row:
            cell.border = BORDER
    for row in ws.iter_rows(min_row=5, max_row=7, min_col=4, max_col=6):
        for cell in row:
            cell.border = BORDER
    if has_cmp:
        # Comparison block: A17:B24
        ws["A17"], ws["B17"] = "Comparison (Existing vs Calculated)", "Value"
        cmp_rows = [
            ("Total Existing Indent", f"=SUM({rng('J')})", FMT_QTY),
            ("Total Calculated Indent", "=B9", FMT_QTY),
            ("Net Difference (Calc − Existing)", "=B19-B18", "+#,##0.0;-#,##0.0;0.0"),
            ("Excess Qty (to reduce)", f'=-SUMIF({rng("K")},"<0")', FMT_QTY),
            ("Shortfall Qty (to increase)", f'=SUMIF({rng("K")},">0")', FMT_QTY),
            ("Products to REDUCE", f'=COUNTIF({rng("L")},"REDUCE")', FMT_INT),
            ("Products to INCREASE", f'=COUNTIF({rng("L")},"INCREASE")', FMT_INT),
            ("Products MATCH", f'=COUNTIF({rng("L")},"MATCH")', FMT_INT),
        ]
        for i, (label, formula, fmt) in enumerate(cmp_rows, start=18):
            ws.cell(row=i, column=1, value=label).border = BORDER
            cell = ws.cell(row=i, column=2, value=formula)
            cell.number_format = fmt
            cell.border = BORDER
        for ref in ("A17", "B17"):
            ws[ref].font = HEADER_FONT
            ws[ref].fill = PatternFill("solid", fgColor="C55A11")
            ws[ref].alignment = CENTER

    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 26
    ws.column_dimensions["C"].width = 4
    ws.column_dimensions["D"].width = 12
    ws.column_dimensions["E"].width = 12
    ws.column_dimensions["F"].width = 14

    pie = PieChart()
    pie.title = "Products by Status"
    pie.add_data(Reference(ws, min_col=5, min_row=4, max_row=7), titles_from_data=True)
    pie.set_categories(Reference(ws, min_col=4, min_row=5, max_row=7))
    pie.dataLabels = DataLabelList()
    pie.dataLabels.showVal = True
    pie.dataLabels.showSerName = pie.dataLabels.showCatName = pie.dataLabels.showLegendKey = False
    pie.height, pie.width = 7.5, 11
    ws.add_chart(pie, "D10")


def _kpi(ws, cell_range: str, label: str, formula: str, fmt: str, color: str) -> None:
    top_left = cell_range.split(":")[0]
    col = "".join(ch for ch in top_left if ch.isalpha())
    row = int("".join(ch for ch in top_left if ch.isdigit()))
    end_col = cell_range.split(":")[1].rstrip("0123456789")
    fill = PatternFill("solid", fgColor=color)
    ws.merge_cells(f"{col}{row}:{end_col}{row}")
    ws.merge_cells(f"{col}{row + 1}:{end_col}{row + 1}")
    ws[f"{col}{row}"] = label
    ws[f"{col}{row}"].font = Font(size=10, bold=True, color=WHITE)
    ws[f"{col}{row + 1}"] = formula
    ws[f"{col}{row + 1}"].font = Font(size=20, bold=True, color=WHITE)
    ws[f"{col}{row + 1}"].number_format = fmt
    for r in (row, row + 1):
        ws[f"{col}{r}"].alignment = CENTER
        for c in range(ws[f"{col}{r}"].column, ws[f"{end_col}{r}"].column + 1):
            ws.cell(row=r, column=c).fill = fill
    ws.row_dimensions[row + 1].height = 36


def _build_dashboard(wb: Workbook, last: int, has_cmp: bool = False) -> None:
    ws = wb.create_sheet("Dashboard", 0)
    _title(ws, "📦 Indent Dashboard", "ഒറ്റനോട്ടത്തിൽ സ്റ്റോക്ക് നില — Indent sheet മാറ്റിയാൽ സ്വയം പുതുക്കും", "P")
    for c in range(1, 17):
        ws.column_dimensions[get_column_letter(c)].width = 9.5

    _kpi(ws, "A4:D4", "TOTAL PRODUCTS", "=Summary!B5", FMT_INT, BLUE)
    _kpi(ws, "E4:H4", "TOTAL SUGGESTED INDENT", "=Summary!B9", FMT_QTY, "C55A11")
    _kpi(ws, "I4:L4", "PRODUCTS TO ORDER", "=Summary!B10", FMT_INT, "BF8F00")
    _kpi(ws, "M4:P4", "URGENT PRODUCTS", "=Summary!B12", FMT_INT, "C00000")

    ws["A7"] = "Target Stock Days:"
    ws["A7"].font = BOLD
    ws["C7"] = f"={SETTINGS_SHEET}!{TARGET_DAYS_CELL}"
    ws["C7"].font = BOLD
    ws["E7"] = "Overall Stock Cover (Days):"
    ws["E7"].font = BOLD
    ws["H7"] = "=Summary!B13"
    ws["H7"].number_format = FMT_QTY
    ws["H7"].font = BOLD
    ws["J7"] = "Top Indent:"
    ws["J7"].font = BOLD
    ws["L7"] = "=Summary!B15"
    ws["L7"].font = BOLD
    if has_cmp:
        ws["A8"] = ('="Existing Indent: "&TEXT(Summary!B18,"#,##0")&"   |   Excess (reduce): "'
                    '&TEXT(Summary!B21,"#,##0")&" in "&Summary!B23&" products   |   Shortfall (increase): "'
                    '&TEXT(Summary!B22,"#,##0")&" in "&Summary!B24&" products"')
        ws["A8"].font = Font(bold=True, color="C55A11")
        ws.merge_cells("A8:P8")

    # --- Top-N helper table (R:W, hidden) — live formulas, Indent ഏറ്റവും കൂടിയവ ആദ്യം ---
    n_products = last - FIRST_DATA_ROW + 1
    top_n = min(CHART_TOP_N, n_products)
    key_rng = f"Indent!${RANK_KEY_COL}${FIRST_DATA_ROW}:${RANK_KEY_COL}${last}"
    col = lambda L: f"Indent!${L}${FIRST_DATA_ROW}:${L}${last}"  # noqa: E731
    helper = [("R", "Rank Key", None), ("S", "Product", "B"), ("T", "Current Stock", "D"),
              ("U", "Required Stock", "F"), ("V", "Suggested Indent", "G")]
    if has_cmp:
        helper.append(("W", "Existing Indent", "J"))
    hdr = 4
    for L, title, _ in helper:
        ws[f"{L}{hdr}"] = title
    for k in range(1, top_n + 1):
        r = hdr + k
        ws[f"R{r}"] = f"=LARGE({key_rng},{k})"
        for L, _, src in helper[1:]:
            ws[f"{L}{r}"] = f"=INDEX({col(src)},MATCH($R{r},{key_rng},0))"
    for L, _, _ in helper:
        ws.column_dimensions[L].hidden = True
    h_last = hdr + top_n
    cats = Reference(ws, min_col=19, min_row=hdr + 1, max_row=h_last)
    suffix = f" (Top {top_n} by Indent)" if n_products > top_n else ""

    bar = BarChart()
    bar.type = "bar"
    bar.title = "Current vs Required Stock" + suffix
    bar.add_data(Reference(ws, min_col=20, min_row=hdr, max_row=h_last), titles_from_data=True)
    bar.add_data(Reference(ws, min_col=21, min_row=hdr, max_row=h_last), titles_from_data=True)
    bar.set_categories(cats)
    bar.x_axis.scaling.orientation = "maxMin"  # ഏറ്റവും കൂടിയത് മുകളിൽ
    bar.height, bar.width = 13, 16
    bar.legend.position = "b"
    bar.visible_cells_only = False  # helper കോളങ്ങൾ hidden ആണെങ്കിലും plot ചെയ്യാൻ
    bar.x_axis.delete = False  # Excel-ൽ axis labels കാണിക്കാൻ
    bar.y_axis.delete = False
    bar.x_axis.tickLblSkip = 1  # എല്ലാ ഉൽപ്പന്ന പേരുകളും കാണിക്കാൻ
    ws.add_chart(bar, "A10")

    ind = BarChart()
    ind.type = "bar"
    ind.title = ("Calculated vs Existing Indent" if has_cmp else "Suggested Indent") + suffix
    ind.add_data(Reference(ws, min_col=22, min_row=hdr, max_row=h_last), titles_from_data=True)
    if has_cmp:
        ind.add_data(Reference(ws, min_col=23, min_row=hdr, max_row=h_last), titles_from_data=True)
        ind.series[1].graphicalProperties.solidFill = "A5A5A5"
        ind.legend.position = "b"
    else:
        ind.legend = None
    ind.series[0].graphicalProperties.solidFill = "C55A11"
    ind.set_categories(cats)
    ind.x_axis.scaling.orientation = "maxMin"
    ind.dataLabels = DataLabelList()
    ind.dataLabels.showVal = True  # value മാത്രം; പേര്/series പേര് വേണ്ട
    ind.dataLabels.showSerName = False
    ind.dataLabels.showCatName = False
    ind.dataLabels.showLegendKey = False
    ind.dataLabels.showPercent = False
    ind.height, ind.width = 13, 14
    ind.visible_cells_only = False  # helper കോളങ്ങൾ hidden ആണെങ്കിലും plot ചെയ്യാൻ
    ind.x_axis.delete = False  # Excel-ൽ axis labels കാണിക്കാൻ
    ind.y_axis.delete = False
    ind.x_axis.tickLblSkip = 1  # എല്ലാ ഉൽപ്പന്ന പേരുകളും കാണിക്കാൻ
    ws.add_chart(ind, "I10")

    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def build_report(products: list[Product], target_days: float = DEFAULT_TARGET_DAYS) -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "Indent"
    last = _build_indent_sheet(ws, products)
    has_cmp = any(p.existing_indent is not None for p in products)
    _build_summary(wb, last, has_cmp)
    _build_settings(wb, target_days)
    _build_dashboard(wb, last, has_cmp)
    wb.active = 0  # Dashboard ആദ്യം തുറക്കും
    # Excel തുറക്കുമ്പോൾ എല്ലാ formulas-ഉം വീണ്ടും കണക്കാക്കാൻ
    wb.calculation.fullCalcOnLoad = True
    return wb


# ---------------------------------------------------------------------------
# Step 4: Console summary
# ---------------------------------------------------------------------------
def print_console_report(products: list[Product], target_days: float) -> list[dict]:
    rows = [calculate_row(p, target_days) for p in products]
    has_cmp = any(r["existing_indent"] is not None for r in rows)
    width = 104 if has_cmp else 78
    extra = f"{'Existing':>10}{'Diff':>9}  Remark" if has_cmp else ""
    print(f"\n{'Product':<26}{'Avg':>8}{'Stock':>9}{'Days':>6}{'Required':>10}{'Indent':>9}  {'Status':<8}{extra}")
    print("-" * width)
    for r in rows:
        line = (f"{r['name'][:25]:<26}{r['avg_daily_sales']:>8.1f}{r['current_stock']:>9.1f}"
                f"{r['target_days']:>6.0f}{r['required_stock']:>10.1f}{r['suggested_indent']:>9.1f}  {r['status']:<8}")
        if has_cmp:
            ex = "-" if r["existing_indent"] is None else f"{r['existing_indent']:.1f}"
            df = "-" if r["difference"] is None else f"{r['difference']:+.1f}"
            line += f"{ex:>10}{df:>9}  {r['remark']}"
        print(line)
    print("-" * width)
    print(f"{'TOTAL INDENT':<59}{sum(r['suggested_indent'] for r in rows):>10.1f}")
    if has_cmp:
        print(f"{'TOTAL EXISTING INDENT':<59}{sum(r['existing_indent'] or 0 for r in rows):>10.1f}")
        for remark in ("REDUCE", "INCREASE", "MATCH"):
            print(f"  {remark:<9}: {sum(1 for r in rows if r['remark'] == remark)} products")
    return rows


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def run(input_path: Optional[Path], output_path: Optional[Path], target_days: float,
        sales_days: Optional[float] = None) -> Path:
    print("Step 1/4 ▶ ഇൻപുട്ട് ഫയൽ തയ്യാറാക്കുന്നു...")
    if input_path is None:
        input_path = create_sample_input(DEFAULT_SAMPLE_PATH)
    input_path = Path(input_path).resolve()
    if not input_path.exists():
        raise FileNotFoundError(f"ഇൻപുട്ട് ഫയൽ കണ്ടില്ല: {input_path}")

    print(f"Step 2/4 ▶ ഡാറ്റ വായിക്കുന്നു (read-only): {input_path}")
    products = read_products(input_path, sales_days)
    if sales_days:
        print(f"          Average Daily Sales = Sale Qty ÷ {sales_days:g} ദിവസം")
    print(f"          {len(products)} ഉൽപ്പന്നങ്ങൾ കണ്ടെത്തി.")

    print(f"Step 3/4 ▶ കണക്കുകൂട്ടുന്നു (Target Stock Days = {target_days:g})...")
    print_console_report(products, target_days)

    print("\nStep 4/4 ▶ Excel റിപ്പോർട്ട് (formulas + dashboard + summary) ഉണ്ടാക്കുന്നു...")
    if output_path is None:
        output_path = DEFAULT_OUTPUT_DIR / f"indent_report_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    output_path = Path(output_path).resolve()
    if output_path == input_path:
        raise ValueError("ഔട്ട്പുട്ട് ഫയൽ ഇൻപുട്ട് ഫയലിന് തുല്യമാകാൻ പാടില്ല (original സംരക്ഷിക്കാൻ).")
    wb = build_report(products, target_days)
    saved = save_new_workbook(wb, output_path)
    if saved != output_path:
        print(f"ℹ️  {output_path.name} നിലവിലുണ്ട് — overwrite ചെയ്യാതെ പുതിയ പേര് ഉപയോഗിച്ചു.")
    print(f"✅ റിപ്പോർട്ട് തയ്യാർ: {saved}")
    return saved


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Excel Indent Automation System")
    parser.add_argument("-i", "--input", type=Path, help="ഇൻപുട്ട് .xlsx (ഇല്ലെങ്കിൽ sample data)")
    parser.add_argument("-o", "--output", type=Path, help="ഔട്ട്പുട്ട് .xlsx (default: output/indent_report_<time>.xlsx)")
    parser.add_argument("-d", "--target-days", type=float, default=DEFAULT_TARGET_DAYS,
                        help=f"Target Stock Days (default {DEFAULT_TARGET_DAYS})")
    parser.add_argument("-s", "--sales-days", type=float,
                        help="ഇൻപുട്ടിൽ 'Sale Qty' (മൊത്തം വിൽപ്പന) ആണെങ്കിൽ അത് എത്ര ദിവസത്തേത് (ഉദാ: 210)")
    parser.add_argument("--create-sample", action="store_true", help="Sample input ഫയൽ മാത്രം ഉണ്ടാക്കുക")
    args = parser.parse_args(argv)

    if args.target_days <= 0:
        parser.error("--target-days 0-ൽ കൂടുതലായിരിക്കണം")
    if args.sales_days is not None and args.sales_days <= 0:
        parser.error("--sales-days 0-ൽ കൂടുതലായിരിക്കണം")
    try:
        if args.create_sample:
            create_sample_input(DEFAULT_SAMPLE_PATH)
            return 0
        run(args.input, args.output, args.target_days, args.sales_days)
        return 0
    except (ValueError, FileNotFoundError) as exc:
        print(f"❌ പിശക്: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
