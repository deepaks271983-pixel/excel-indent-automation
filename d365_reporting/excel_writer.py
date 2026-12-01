"""
OpenPyXL ഉപയോഗിച്ച് പ്രൊഫഷണൽ Excel റിപ്പോർട്ട്.

Sheets:
    Dashboard, Item Sales, Top Items, Customer Sales, Warehouse Stock, Stock Detail,
    Weekly Summary, Monthly Summary, Data Validation, Report Info

Totals, % Share, Growth %, Dashboard KPIs എന്നിവ live Excel formulas ആണ്.
ഔട്ട്പുട്ട് എപ്പോഴും പുതിയ ഫയൽ — നിലവിലുള്ള ഫയൽ overwrite ചെയ്യില്ല.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, PieChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.formatting.rule import CellIsRule, DataBarRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import column_index_from_string as ci, get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from .loader import SourceFile
from .reports import ReportBundle
from .validation import summarise

# ---------------------------------------------------------------------------
# Style
# ---------------------------------------------------------------------------
NAVY = "1F3864"
BLUE = "2E75B6"
LIGHT = "DDEBF7"
GREY = "F2F2F2"
FONT = "Calibri"
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FILL = PatternFill("solid", fgColor=NAVY)
TOTAL_FILL = PatternFill("solid", fgColor=LIGHT)
FMT_AMT = '#,##0.00;[Red]-#,##0.00'
FMT_QTY = '#,##0;[Red]-#,##0'
FMT_QTY2 = '#,##0.##;[Red]-#,##0.##'
FMT_PCT = '0.0%;[Red]-0.0%'
FMT_DATE = 'dd-mmm-yyyy'
FMT_INT = '#,##0'
FMT_DAYS = '0.0'

SEV_FILL = {"ERROR": "F8CBAD", "WARNING": "FFE699", "INFO": "DDEBF7"}
STATUS_FILL = {"OUT OF STOCK": "F8CBAD", "LOW": "FFE699", "OK": "C6EFCE", "NO SALES": "EDEDED"}


@dataclass
class Col:
    header: str
    key: Optional[str] = None                    # DataFrame column
    fmt: Optional[str] = None
    width: float = 14
    total: Optional[str] = None                  # "sum" / "count" / None
    formula: Optional[Callable[[int, dict], str]] = None   # (row, col letters) -> formula


def _title(ws, title: str, subtitle: str, ncols: int) -> None:
    last = get_column_letter(max(ncols, 4))
    ws.merge_cells(f"A1:{last}1")
    ws["A1"] = title
    ws["A1"].font = Font(name=FONT, size=16, bold=True, color="FFFFFF")
    ws["A1"].fill = HEAD_FILL
    ws["A1"].alignment = Alignment(vertical="center", indent=1)
    ws.row_dimensions[1].height = 30
    ws.merge_cells(f"A2:{last}2")
    ws["A2"] = subtitle
    ws["A2"].font = Font(name=FONT, size=10, italic=True, color="595959")
    ws["A2"].alignment = Alignment(indent=1)
    ws.sheet_view.showGridLines = False


def write_table(ws, df: pd.DataFrame, cols: list[Col], start_row: int = 4,
                table_name: Optional[str] = None, total_label: str = "TOTAL",
                autofilter: bool = True) -> tuple[int, int, int]:
    """DataFrame → styled Excel table (+ TOTAL വരി). Return (header_row, first, last data row)."""
    letters = {c.key or c.header: get_column_letter(i + 1) for i, c in enumerate(cols)}
    hr = start_row
    for j, c in enumerate(cols, start=1):
        cell = ws.cell(row=hr, column=j, value=c.header)
        cell.font = Font(name=FONT, bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=BLUE)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        ws.column_dimensions[get_column_letter(j)].width = c.width
    ws.row_dimensions[hr].height = 32

    first = hr + 1
    records = df.to_dict("records")
    for i, rec in enumerate(records):
        r = first + i
        for j, c in enumerate(cols, start=1):
            if c.formula:
                v = c.formula(r, letters)
            else:
                v = rec.get(c.key)
                if isinstance(v, pd.Timestamp):
                    v = v.to_pydatetime()
                elif v is not None and not isinstance(v, str) and pd.isna(v):
                    v = None
                elif hasattr(v, "item"):
                    v = v.item()
            cell = ws.cell(row=r, column=j, value=v)
            cell.font = Font(name=FONT, size=10)
            cell.border = BORDER
            if c.fmt:
                cell.number_format = c.fmt
    last = first + len(records) - 1

    if table_name and records:
        ref = f"A{hr}:{get_column_letter(len(cols))}{last}"
        t = Table(displayName=table_name, ref=ref)
        t.tableStyleInfo = TableStyleInfo(name="TableStyleLight9", showRowStripes=True)
        ws.add_table(t)
    elif autofilter:
        ws.auto_filter.ref = f"A{hr}:{get_column_letter(len(cols))}{max(last, hr)}"

    if any(c.total for c in cols):
        tr = last + 1
        ws.cell(row=tr, column=1, value=total_label)
        for j, c in enumerate(cols, start=1):
            cell = ws.cell(row=tr, column=j)
            col = get_column_letter(j)
            if c.total == "sum":
                cell.value = f"=SUBTOTAL(109,{col}{first}:{col}{max(last, first)})"
            elif c.total == "count":
                cell.value = f"=SUBTOTAL(103,{col}{first}:{col}{max(last, first)})"
            elif c.total and c.total.startswith("="):
                cell.value = c.total.format(r=tr, first=first, last=last, **letters)
            cell.font = Font(name=FONT, bold=True)
            cell.fill = TOTAL_FILL
            cell.border = BORDER
            if c.fmt and c.total:
                cell.number_format = c.fmt
    ws.freeze_panes = ws.cell(row=first, column=3 if len(cols) > 4 else 1)
    return hr, first, last


def _status_rules(ws, rng: str, fills: dict) -> None:
    for text, color in fills.items():
        ws.conditional_formatting.add(rng, CellIsRule(
            operator="equal", formula=[f'"{text}"'], fill=PatternFill("solid", fgColor=color)))


def _databar(ws, rng: str, color: str = "5B9BD5") -> None:
    ws.conditional_formatting.add(rng, DataBarRule(start_type="min", end_type="max", color=color))


def _share_formula(amount_key: str):
    """% share = row amount / TOTAL row (live). {T} പിന്നീട് TOTAL വരി നമ്പർ ആകും."""
    def f(r, L, _k=amount_key):
        return f"=IF(${L[_k]}${{T}}=0,0,{L[_k]}{r}/${L[_k]}${{T}})"
    return f


def _fix_total_refs(ws, first: int, last: int, ncols: int) -> None:
    """Formula-കളിലെ {T} → TOTAL വരിയുടെ നമ്പർ."""
    tr = last + 1
    for row in ws.iter_rows(min_row=first, max_row=last, max_col=ncols):
        for cell in row:
            if isinstance(cell.value, str) and "{T}" in cell.value:
                cell.value = cell.value.replace("{T}", str(tr))


# ---------------------------------------------------------------------------
# Sheets
# ---------------------------------------------------------------------------
def _item_sales(wb: Workbook, b: ReportBundle, period: str) -> dict:
    ws = wb.create_sheet("Item Sales")
    cols = [
        Col("Rank", "rank", FMT_INT, 7),
        Col("Item number", "item_number", None, 13),
        Col("Product name", "item_name", None, 32),
        Col("Quantity", "quantity", FMT_QTY2, 12, "sum"),
        Col("Sales Amount", "sales_amount", FMT_AMT, 16, "sum"),
        Col("% Share", "share", FMT_PCT, 10, "sum", _share_formula("sales_amount")),
        Col("Avg Unit Price", "avg_price", FMT_AMT, 13,
            "=IF({quantity}{r}=0,0,{sales_amount}{r}/{quantity}{r})",
            lambda r, L: f"=IF({L['quantity']}{r}=0,0,{L['sales_amount']}{r}/{L['quantity']}{r})"),
        Col("Invoices", "invoices", FMT_INT, 10),
        Col("Customers", "customers", FMT_INT, 11),
        Col("First Sale", "first_sale", FMT_DATE, 13),
        Col("Last Sale", "last_sale", FMT_DATE, 13),
    ]
    _title(ws, "Item-wise Sales Report", f"Period: {period}  |  Sorted by Sales Amount", len(cols))
    hr, first, last = write_table(ws, b.item_sales, cols, 4, "tblItemSales")
    _fix_total_refs(ws, first, last, len(cols))
    _databar(ws, f"E{first}:E{last}")
    return {"sheet": ws.title, "first": first, "last": last, "total_row": last + 1}


def _top_items(wb: Workbook, b: ReportBundle, period: str) -> dict:
    ws = wb.create_sheet("Top Items")
    n = len(b.top_items)
    basis = "Sales Amount" if b.top_by == "amount" else "Quantity"
    cols = [
        Col("Rank", "rank", FMT_INT, 7),
        Col("Item number", "item_number", None, 13),
        Col("Product name", "item_name", None, 32),
        Col("Quantity", "quantity", FMT_QTY2, 12, "sum"),
        Col("Sales Amount", "sales_amount", FMT_AMT, 16, "sum"),
        Col("% of Total Sales", "share", FMT_PCT, 12, "sum",
            lambda r, L: f"=IF('Item Sales'!$E${{IT}}=0,0,{L['sales_amount']}{r}/'Item Sales'!$E${{IT}})"),
        Col("Invoices", "invoices", FMT_INT, 10),
        Col("Customers", "customers", FMT_INT, 11),
    ]
    _title(ws, f"Top {n} Selling Items", f"Period: {period}  |  Ranked by {basis}", len(cols))
    hr, first, last = write_table(ws, b.top_items, cols, 4, "tblTopItems", f"TOP {n} TOTAL")
    _databar(ws, f"E{first}:E{last}", "70AD47")
    chart = BarChart()
    chart.type = "bar"
    chart.style = 10
    chart.title = f"Top {n} Items by {basis}"
    chart.y_axis.title = basis
    chart.y_axis.numFmt = '#,##0'
    val_col = 5 if b.top_by == "amount" else 4
    chart.add_data(Reference(ws, min_col=val_col, min_row=hr, max_row=last), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=3, min_row=first, max_row=last))
    chart.x_axis.scaling.orientation = "maxMin"
    chart.legend = None
    chart.height, chart.width = 9, 18
    ws.add_chart(chart, "J4")
    return {"sheet": ws.title, "first": first, "last": last, "hr": hr, "val_col": val_col}


def _customer_sales(wb: Workbook, b: ReportBundle, period: str) -> dict:
    ws = wb.create_sheet("Customer Sales")
    cols = [
        Col("Rank", "rank", FMT_INT, 7),
        Col("Customer account", "customer_account", None, 15),
        Col("Customer name", "customer_name", None, 30),
        Col("Invoices", "invoices", FMT_INT, 10, "sum"),
        Col("Items", "items", FMT_INT, 9),
        Col("Quantity", "quantity", FMT_QTY2, 12, "sum"),
        Col("Sales Amount", "sales_amount", FMT_AMT, 16, "sum"),
        Col("% Share", "share", FMT_PCT, 10, "sum", _share_formula("sales_amount")),
        Col("Avg Invoice Value", "avg_invoice", FMT_AMT, 15,
            "=IF({invoices}{r}=0,0,{sales_amount}{r}/{invoices}{r})",
            lambda r, L: f"=IF({L['invoices']}{r}=0,0,{L['sales_amount']}{r}/{L['invoices']}{r})"),
        Col("Last Invoice", "last_invoice", FMT_DATE, 13),
    ]
    _title(ws, "Customer-wise Sales Report", f"Period: {period}  |  Sorted by Sales Amount", len(cols))
    hr, first, last = write_table(ws, b.customer_sales, cols, 4, "tblCustomerSales")
    _fix_total_refs(ws, first, last, len(cols))
    _databar(ws, f"G{first}:G{last}", "ED7D31")
    return {"sheet": ws.title, "first": first, "last": last, "total_row": last + 1}


def _warehouse_stock(wb: Workbook, b: ReportBundle, snapshot: str) -> dict:
    ws = wb.create_sheet("Warehouse Stock")
    cols = [
        Col("Site", "site", None, 13),
        Col("Warehouse", "warehouse", None, 13),
        Col("Items", "items", FMT_INT, 8, "sum"),
        Col("Physical Inventory", "physical_inventory", FMT_QTY2, 13, "sum"),
        Col("Physical Reserved", "physical_reserved", FMT_QTY2, 13, "sum"),
        Col("Available Physical", "available_physical", FMT_QTY2, 13, "sum"),
        Col("Ordered in Total", "on_order", FMT_QTY2, 12, "sum"),
        Col("Stock Value (Cost)", "stock_value", FMT_AMT, 16, "sum"),
        Col("% of Available", "share", FMT_PCT, 11, "sum",
            lambda r, L: f"=IF($F${{T}}=0,0,MAX(0,F{r})/$F${{T}})"),
        Col("Sold Qty (Period)", "sold_qty", FMT_QTY2, 13, "sum"),
        Col("Out of Stock Items", "out_of_stock", FMT_INT, 11, "sum"),
        Col("Low Stock Items", "low_stock", FMT_INT, 11, "sum"),
    ]
    _title(ws, "Warehouse-wise Stock Report", snapshot, len(cols))
    hr, first, last = write_table(ws, b.warehouse_stock, cols, 4, "tblWarehouseStock")
    # Share-ന് MAX(0,..) ഉള്ളതിനാൽ total = available (positive) — total ശരിയാക്കാൻ
    ws.cell(row=last + 1, column=9).value = f"=SUM(I{first}:I{last})"
    _fix_total_refs(ws, first, last, len(cols))
    for col, color in (("K", "F8CBAD"), ("L", "FFE699")):
        ws.conditional_formatting.add(f"{col}{first}:{col}{last}", CellIsRule(
            operator="greaterThan", formula=["0"], fill=PatternFill("solid", fgColor=color)))

    chart = BarChart()
    chart.type = "col"
    chart.grouping = "clustered"
    chart.title = "Stock by Warehouse"
    chart.y_axis.title = "Quantity"
    chart.y_axis.numFmt = '#,##0'
    for c in (4, 6, 5):
        chart.add_data(Reference(ws, min_col=c, min_row=hr, max_row=last), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=2, min_row=first, max_row=last))
    chart.height, chart.width = 8, 18
    ws.add_chart(chart, f"A{last + 4}")
    return {"sheet": ws.title, "first": first, "last": last, "hr": hr}


def _stock_detail(wb: Workbook, b: ReportBundle, snapshot: str, low_days: int) -> None:
    ws = wb.create_sheet("Stock Detail")
    cols = [
        Col("Site", "site", None, 12),
        Col("Warehouse", "warehouse", None, 12),
        Col("Item number", "item_number", None, 12),
        Col("Product name", "item_name", None, 30),
        Col("Physical Inventory", "physical_inventory", FMT_QTY2, 12, "sum"),
        Col("Physical Reserved", "physical_reserved", FMT_QTY2, 12, "sum"),
        Col("Available Physical", "available_physical", FMT_QTY2, 12, "sum"),
        Col("Ordered in Total", "on_order", FMT_QTY2, 11, "sum"),
        Col("Stock Value", "stock_value", FMT_AMT, 14, "sum"),
        Col("Sold Qty (Period)", "sold_qty", FMT_QTY2, 12, "sum"),
        Col("Avg Daily Sales", "avg_daily_sales", '0.00', 11),
        Col("Stock Cover (Days)", "cover_days", FMT_DAYS, 11),
        Col("Status", "status", None, 14),
    ]
    _title(ws, "Stock Detail — Item × Warehouse",
           f"{snapshot}  |  Status: OUT OF STOCK (≤0) · LOW (< {low_days} days cover) · "
           "NO SALES · OK", len(cols))
    hr, first, last = write_table(ws, b.stock_detail, cols, 4, "tblStockDetail")
    _status_rules(ws, f"M{first}:M{last}", STATUS_FILL)


def _period_sheet(wb: Workbook, df: pd.DataFrame, title: str, sheet: str, label_cols: list[Col],
                  period: str, table: str, chart_title: str, growth_label: str) -> dict:
    ws = wb.create_sheet(sheet)
    nlab = len(label_cols)
    amt = get_column_letter(nlab + 5)
    cols = label_cols + [
        Col("Invoices", "invoices", FMT_INT, 10, "sum"),
        Col("Customers", "customers", FMT_INT, 11),
        Col("Items", "items", FMT_INT, 9),
        Col("Quantity", "quantity", FMT_QTY2, 12, "sum"),
        Col("Sales Amount", "sales_amount", FMT_AMT, 16, "sum"),
        Col("Avg Invoice Value", "avg_invoice", FMT_AMT, 15,
            "=IF({invoices}{r}=0,0,{sales_amount}{r}/{invoices}{r})",
            lambda r, L: f"=IF({L['invoices']}{r}=0,0,{L['sales_amount']}{r}/{L['invoices']}{r})"),
        Col(growth_label, None, FMT_PCT, 12, None,
            lambda r, L: f'=IF({amt}{r - 1}=0,"-",{amt}{r}/{amt}{r - 1}-1)'),
    ]
    _title(ws, title, period, len(cols))
    hr, first, last = write_table(ws, df, cols, 4, table)
    gcol = get_column_letter(len(cols))
    ws.cell(row=first, column=len(cols), value="-")      # ആദ്യ കാലയളവിന് മുൻപ് ഇല്ല
    ws.conditional_formatting.add(f"{gcol}{first}:{gcol}{last}", CellIsRule(
        operator="lessThan", formula=["0"], font=Font(color="C00000")))
    ws.conditional_formatting.add(f"{gcol}{first}:{gcol}{last}", CellIsRule(
        operator="greaterThan", formula=["0"], font=Font(color="00B050")))

    chart = LineChart() if len(df) > 12 else BarChart()
    chart.title = chart_title
    chart.y_axis.title = "Sales Amount"
    chart.y_axis.numFmt = '#,##0'
    chart.add_data(Reference(ws, min_col=nlab + 5, min_row=hr, max_row=last), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=first, max_row=last))
    chart.legend = None
    for sr in chart.series:
        sr.smooth = False
    chart.height, chart.width = 8, 22
    ws.add_chart(chart, f"{get_column_letter(len(cols) + 2)}4")
    return {"sheet": ws.title, "first": first, "last": last, "hr": hr, "amt_col": nlab + 5}


def _validation(wb: Workbook, issues: pd.DataFrame, stats: dict) -> dict:
    ws = wb.create_sheet("Data Validation")
    _title(ws, "Data Validation — Missing & Duplicate Records",
           "ERROR = excluded from report · WARNING = included, please review · INFO = note only. "
           "Excel row = row number in the original D365 export.", 9)

    # Row counts
    ws["A4"] = "Row reconciliation"
    ws["A4"].font = Font(name=FONT, bold=True, size=12, color=NAVY)
    recon = pd.DataFrame([
        {"Dataset": k, "Rows read": v["in"], "Excluded": v["in"] - v["out"], "Used in report": v["out"]}
        for k, v in stats.items()])
    hr, f1, l1 = write_table(ws, recon, [
        Col("Dataset", "Dataset", None, 16), Col("Rows read", "Rows read", FMT_INT, 14, "sum"),
        Col("Excluded", "Excluded", FMT_INT, 34, "sum"),
        Col("Used in report", "Used in report", FMT_INT, 12, "sum",
            lambda r, L: f"=B{r}-C{r}")], 5, autofilter=False)

    # Summary by check
    r0 = l1 + 4
    ws.cell(row=r0 - 1, column=1, value="Summary by check").font = Font(name=FONT, bold=True,
                                                                          size=12, color=NAVY)
    summ = summarise(issues)
    hr2, f2, l2 = write_table(ws, summ[["Severity", "Dataset", "Check", "Count", "Action"]], [
        Col("Severity", "Severity", None, 16), Col("Dataset", "Dataset", None, 14),
        Col("Check", "Check", None, 34), Col("Count", "Count", FMT_INT, 12, "sum"),
        Col("Action", "Action", None, 26)], r0, autofilter=False)
    _status_rules(ws, f"A{f2}:A{max(l2, f2)}", SEV_FILL)

    # Detail
    r1 = max(l2, f2) + 4
    ws.cell(row=r1 - 1, column=1, value=f"Issue detail ({len(issues)} rows)").font = \
        Font(name=FONT, bold=True, size=12, color=NAVY)
    cols = [Col(c, c, None, w) for c, w in zip(issues.columns, [16, 14, 34, 12, 26, 18, 22, 60, 18])]
    cols[3].fmt = FMT_INT
    if issues.empty:
        issues = pd.DataFrame([{"Severity": "OK", "Details": "No issues found"}], columns=issues.columns)
    hr3, f3, l3 = write_table(ws, issues, cols, r1, "tblIssues")
    _status_rules(ws, f"A{f3}:A{l3}", SEV_FILL)
    ws.freeze_panes = None
    return {"sheet": ws.title, "summary_first": f2, "summary_last": l2,
            "detail_first": f3, "detail_last": l3, "recon_first": f1, "recon_last": l1}


def _info(wb: Workbook, sources: list[SourceFile], b: ReportBundle, args: dict) -> None:
    ws = wb.create_sheet("Report Info")
    _title(ws, "Report Information", "Source files are read-only. SHA-256 proves the original "
           "D365 exports were not modified.", 6)
    rows = [("Generated on", datetime.now().strftime("%d-%m-%Y %H:%M")),
            ("Sales period", f"{b.kpis['period_from']:%d-%m-%Y} to {b.kpis['period_to']:%d-%m-%Y} "
                             f"({b.kpis['period_days']} days)"),
            ("Top items ranked by", "Sales Amount" if b.top_by == "amount" else "Quantity"),
            ("Low stock rule", f"Stock cover < {args.get('low_days')} days of average daily sales"),
            ("Data source", "Exported Excel files only - no direct connection to Dynamics 365")]
    for i, (k, v) in enumerate(rows, start=4):
        ws.cell(row=i, column=1, value=k).font = Font(name=FONT, bold=True)
        ws.cell(row=i, column=2, value=v)
    df = pd.DataFrame([{
        "Type": s.kind, "File": s.path.name, "Sheet": s.sheet, "Header row": s.header_row,
        "Rows read": s.rows_read, "SHA-256": s.sha256,
        "Columns used": ", ".join(f"{v}" for v in s.mapped_columns.values()),
        "Columns ignored": ", ".join(s.ignored_columns) or "-"} for s in sources])
    write_table(ws, df, [Col("Type", "Type", None, 22), Col("File", "File", None, 38),
                         Col("Sheet", "Sheet", None, 20), Col("Header row", "Header row", FMT_INT, 10),
                         Col("Rows read", "Rows read", FMT_INT, 10), Col("SHA-256", "SHA-256", None, 66),
                         Col("Columns used", "Columns used", None, 70),
                         Col("Columns ignored", "Columns ignored", None, 30)], 4 + len(rows) + 2,
                autofilter=False)
    ws.freeze_panes = None
    ws.column_dimensions["A"].width = 22


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
def _kpi(ws, rng: str, label: str, formula: str, fmt: str, color: str) -> None:
    ws.merge_cells(rng)
    top_left = rng.split(":")[0]
    col = "".join(ch for ch in top_left if ch.isalpha())
    row = int("".join(ch for ch in top_left if ch.isdigit()))
    end_col = rng.split(":")[1].rstrip("0123456789")
    ws.merge_cells(f"{col}{row + 1}:{end_col}{row + 2}")
    lab = ws[top_left]
    lab.value = label
    lab.font = Font(name=FONT, size=10, bold=True, color="FFFFFF")
    lab.fill = PatternFill("solid", fgColor=color)
    lab.alignment = Alignment(horizontal="center", vertical="center")
    val = ws[f"{col}{row + 1}"]
    val.value = formula
    val.number_format = fmt
    val.font = Font(name=FONT, size=18, bold=True, color=color)
    val.fill = PatternFill("solid", fgColor="FFFFFF")
    val.alignment = Alignment(horizontal="center", vertical="center")
    for r in range(row, row + 3):
        for c in range(ci(col), ci(end_col) + 1):
            ws.cell(row=r, column=c).border = Border(
                left=Side(style="medium", color=color) if c == ci(col) else None,
                right=Side(style="medium", color=color) if c == ci(end_col) else None,
                top=Side(style="medium", color=color) if r == row else None,
                bottom=Side(style="medium", color=color) if r == row + 2 else None)


def _dashboard(wb: Workbook, b: ReportBundle, refs: dict, period: str) -> None:
    ws = wb["Dashboard"]
    for i in range(1, 25):
        ws.column_dimensions[get_column_letter(i)].width = 9.5
    _title(ws, "D365 Sales & Stock Dashboard", f"Period: {period}  |  Source: D365 F&O Excel exports",
           24)
    it, cu, wh, mo, va = refs["items"], refs["customers"], refs["warehouse"], refs["monthly"], refs["valid"]
    T = it["total_row"]
    kpis = [
        ("Total Sales Amount", f"='Item Sales'!E{T}", '#,##0', "1F3864"),
        ("Total Quantity", f"='Item Sales'!D{T}", '#,##0', "2E75B6"),
        # D365-ൽ ഒരു invoice ഒരു customer-ന് മാത്രം → customer invoices-ന്റെ ആകെ = invoices
        ("Invoices", f"='Customer Sales'!D{cu['total_row']}", '#,##0', "548235"),
        ("Customers", f"=COUNTA('Customer Sales'!B{cu['first']}:B{cu['last']})", '#,##0', "C55A11"),
        ("Items Sold", f"=COUNTA('Item Sales'!B{it['first']}:B{it['last']})", '#,##0', "7030A0"),
        ("Available Stock", f"='Warehouse Stock'!F{wh['last'] + 1}", '#,##0', "2F5597"),
        ("Out / Low Stock", f"='Warehouse Stock'!K{wh['last'] + 1}&\" / \"&'Warehouse Stock'!L{wh['last'] + 1}",
         '@', "C00000"),
        ("Rows Excluded", f"='Data Validation'!C{va['recon_last'] + 1}", '#,##0', "BF8F00"),
    ]
    for k, (label, formula, fmt, color) in enumerate(kpis):
        c0 = 1 + (k % 4) * 6
        r0 = 4 + (k // 4) * 4
        _kpi(ws, f"{get_column_letter(c0)}{r0}:{get_column_letter(c0 + 4)}{r0}", label, formula, fmt, color)

    # Charts
    ti = refs["top"]
    top_ws = wb["Top Items"]
    c1 = BarChart()
    c1.type = "bar"
    c1.title = f"Top {len(b.top_items)} Selling Items"
    c1.add_data(Reference(top_ws, min_col=ti["val_col"], min_row=ti["hr"], max_row=ti["last"]),
                titles_from_data=True)
    c1.set_categories(Reference(top_ws, min_col=3, min_row=ti["first"], max_row=ti["last"]))
    c1.x_axis.scaling.orientation = "maxMin"
    c1.y_axis.numFmt = '#,##0'
    c1.legend = None
    c1.height, c1.width = 9, 15.5

    mws = wb["Monthly Summary"]
    c2 = BarChart()
    c2.title = "Monthly Sales Trend"
    c2.add_data(Reference(mws, min_col=mo["amt_col"], min_row=mo["hr"], max_row=mo["last"]),
                titles_from_data=True)
    c2.set_categories(Reference(mws, min_col=1, min_row=mo["first"], max_row=mo["last"]))
    c2.y_axis.numFmt = '#,##0'
    c2.legend = None
    line = LineChart()
    line.add_data(Reference(mws, min_col=mo["amt_col"] - 4, min_row=mo["hr"], max_row=mo["last"]),
                  titles_from_data=True)
    line.y_axis.axId = 200
    line.y_axis.title = "Invoices"
    line.y_axis.crosses = "max"
    c2 += line
    c2.height, c2.width = 9, 15.5

    wk = refs["weekly"]
    wws = wb["Weekly Summary"]
    c3 = LineChart()
    c3.title = "Weekly Sales"
    c3.add_data(Reference(wws, min_col=wk["amt_col"], min_row=wk["hr"], max_row=wk["last"]),
                titles_from_data=True)
    c3.set_categories(Reference(wws, min_col=1, min_row=wk["first"], max_row=wk["last"]))
    c3.y_axis.numFmt = '#,##0'
    c3.legend = None
    for sr in c3.series + line.series:
        sr.smooth = False
    c3.height, c3.width = 9, 15.5

    cws = wb["Customer Sales"]
    c4 = PieChart()
    c4.title = "Top Customers - Sales Share"
    n = min(8, cu["last"] - cu["first"] + 1)
    c4.add_data(Reference(cws, min_col=7, min_row=cu["first"] - 1, max_row=cu["first"] + n - 1),
                titles_from_data=True)
    c4.set_categories(Reference(cws, min_col=3, min_row=cu["first"], max_row=cu["first"] + n - 1))
    c4.dataLabels = DataLabelList()
    c4.dataLabels.showPercent = True
    for flag in ("showVal", "showCatName", "showSerName", "showLegendKey"):
        setattr(c4.dataLabels, flag, False)
    c4.height, c4.width = 9, 15.5

    wws2 = wb["Warehouse Stock"]
    c5 = BarChart()
    c5.type = "col"
    c5.title = "Available Stock by Warehouse"
    c5.add_data(Reference(wws2, min_col=6, min_row=wh["hr"], max_row=wh["last"]), titles_from_data=True)
    c5.add_data(Reference(wws2, min_col=10, min_row=wh["hr"], max_row=wh["last"]), titles_from_data=True)
    c5.set_categories(Reference(wws2, min_col=2, min_row=wh["first"], max_row=wh["last"]))
    c5.y_axis.numFmt = '#,##0'
    c5.height, c5.width = 9, 15.5

    vws = wb["Data Validation"]
    c6 = BarChart()
    c6.type = "bar"
    c6.title = "Data Quality Issues by Check"
    if va["summary_last"] >= va["summary_first"]:
        c6.add_data(Reference(vws, min_col=4, min_row=va["summary_first"] - 1, max_row=va["summary_last"]),
                    titles_from_data=True)
        c6.set_categories(Reference(vws, min_col=2, max_col=3, min_row=va["summary_first"],
                                    max_row=va["summary_last"]))      # Dataset + Check
    c6.x_axis.scaling.orientation = "maxMin"
    c6.legend = None
    c6.height, c6.width = 9, 15.5

    for chart, anchor in ((c1, "A13"), (c2, "M13"), (c3, "A32"), (c4, "M32"), (c5, "A51"), (c6, "M51")):
        ws.add_chart(chart, anchor)


# ---------------------------------------------------------------------------
# Build & save
# ---------------------------------------------------------------------------
def build_workbook(b: ReportBundle, issues: pd.DataFrame, stats: dict, sources: list[SourceFile],
                   low_days: int = 7) -> Workbook:
    wb = Workbook()
    wb.active.title = "Dashboard"
    period = f"{b.kpis['period_from']:%d-%b-%Y} to {b.kpis['period_to']:%d-%b-%Y}"
    inv = next((s for s in sources if s.kind == "Inventory"), None)
    snapshot = f"On-hand snapshot: {inv.path.name}" if inv else "On-hand snapshot"

    refs = {"items": _item_sales(wb, b, period)}
    refs["top"] = _top_items(wb, b, period)
    # Top Items-ലെ % share 'Item Sales' TOTAL വരിയെ ആശ്രയിക്കുന്നു
    tws = wb["Top Items"]
    for row in tws.iter_rows(min_row=refs["top"]["first"], max_row=refs["top"]["last"]):
        for cell in row:
            if isinstance(cell.value, str) and "{IT}" in cell.value:
                cell.value = cell.value.replace("{IT}", str(refs["items"]["total_row"]))
    refs["customers"] = _customer_sales(wb, b, period)
    refs["warehouse"] = _warehouse_stock(wb, b, snapshot)
    _stock_detail(wb, b, snapshot, low_days)
    refs["weekly"] = _period_sheet(
        wb, b.weekly, "Weekly Sales Summary", "Weekly Summary",
        [Col("Week", "week", None, 11), Col("Week Start", "week_start", FMT_DATE, 13),
         Col("Week End", "week_end", FMT_DATE, 13)],
        f"Period: {period}  |  ISO weeks, Monday to Sunday", "tblWeekly", "Weekly Sales Amount",
        "WoW Growth %")
    refs["monthly"] = _period_sheet(
        wb, b.monthly, "Monthly Sales Summary", "Monthly Summary",
        [Col("Month", "month", None, 11), Col("Month Start", "month_start", FMT_DATE, 13)],
        f"Period: {period}", "tblMonthly", "Monthly Sales Amount", "MoM Growth %")
    refs["valid"] = _validation(wb, issues, stats)
    _info(wb, sources, b, {"low_days": low_days})
    _dashboard(wb, b, refs, period)

    for ws in wb.worksheets:
        ws.sheet_properties.tabColor = NAVY if ws.title == "Dashboard" else (
            "C00000" if ws.title == "Data Validation" else BLUE)
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_options.horizontalCentered = True
    wb.calculation.fullCalcOnLoad = True
    return wb


def safe_output_path(path: Path) -> Path:
    """പേര് നിലവിലുണ്ടെങ്കിൽ _1, _2 ... ചേർത്ത് പുതിയ പേര്."""
    path = Path(path)
    if not path.exists():
        return path
    i = 1
    while True:
        cand = path.with_name(f"{path.stem}_{i}{path.suffix}")
        if not cand.exists():
            return cand
        i += 1


def save_new(wb: Workbook, path: Path, protected: list[Path]) -> Path:
    """പുതിയ ഫയലായി മാത്രം സേവ് — D365 ഇൻപുട്ട് ഫയലുകളുടെ പാത ആണെങ്കിൽ നിരസിക്കും."""
    path = Path(path)
    if path.suffix.lower() != ".xlsx":
        path = path.with_suffix(".xlsx")
    resolved = path.resolve()
    if any(resolved == Path(p).resolve() for p in protected):
        raise ValueError("ഔട്ട്പുട്ട് പാത ഒറിജിനൽ D365 ഫയലിന്റേതാണ് — അനുവദനീയമല്ല.")
    path = safe_output_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    wb.save(buf)
    with open(path, "xb") as fh:                     # exclusive create
        fh.write(buf.getvalue())
    return path
