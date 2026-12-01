"""
Command line program.

ഉദാഹരണങ്ങൾ:
    python d365_report.py                                   # sample data ഉപയോഗിച്ച്
    python d365_report.py --create-sample
    python d365_report.py -s sales_jan.xlsx sales_feb.xlsx -i onhand.xlsx
    python d365_report.py -s sales.xlsx -i onhand.xlsx --top 20 --top-by quantity \\
                          --from 2026-04-01 --to 2026-06-30 -o output/Q1_report.xlsx
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

from .config import (DEFAULT_INVENTORY_SAMPLE, DEFAULT_OUTPUT_DIR, DEFAULT_SALES_SAMPLE,
                     DEFAULT_TOP_N, LOW_STOCK_COVER_DAYS)
from . import config
from .excel_writer import build_workbook, save_new
from .loader import D365InputError, read_inventory, read_sales, sha256_of
from .reports import build_reports
from .sample_data import create_samples
from .validation import cross_check, validate_inventory, validate_sales


def _step(n: int, text: str) -> None:
    print(f"\n[{n}/6] {text}")


def run(sales_files: list[Path], inventory_file: Path, output: Optional[Path] = None,
        top_n: int = DEFAULT_TOP_N, top_by: str = "amount", date_from: Optional[str] = None,
        date_to: Optional[str] = None, dayfirst: bool = True, sales_sheet: Optional[str] = None,
        inventory_sheet: Optional[str] = None, low_days: int = LOW_STOCK_COVER_DAYS,
        quiet: bool = False) -> Path:
    say = (lambda *a, **k: None) if quiet else print
    step = (lambda *a: None) if quiet else _step
    inputs = [Path(p) for p in sales_files] + [Path(inventory_file)]
    hashes = {p.resolve(): sha256_of(p) for p in inputs if p.is_file()}

    step(1, "D365 export ഫയലുകൾ വായിക്കുന്നു (read-only)…")
    raw_sales, sales_info = read_sales(sales_files, sales_sheet)
    raw_inv, inv_info = read_inventory(inventory_file, inventory_sheet)
    for s in sales_info + [inv_info]:
        say(f"  • {s.kind:<9} {s.path.name}  — {s.rows_read} വരികൾ (header: row {s.header_row})")

    step(2, "ഡാറ്റ പരിശോധിക്കുന്നു (missing / duplicate / invalid)…")
    vs = validate_sales(raw_sales, dayfirst=dayfirst)
    vi = validate_inventory(raw_inv)
    sales = vs.clean
    if date_from or date_to:
        lo = pd.Timestamp(date_from) if date_from else sales["invoice_date"].min()
        hi = pd.Timestamp(date_to) if date_to else sales["invoice_date"].max()
        sales = sales[(sales["invoice_date"] >= lo) & (sales["invoice_date"] <= hi)].reset_index(drop=True)
        say(f"  • തീയതി filter: {lo:%d-%m-%Y} – {hi:%d-%m-%Y} → {len(sales)} വരികൾ")
    if sales.empty:
        raise D365InputError("റിപ്പോർട്ടിന് സാധുവായ sales വരികൾ ഒന്നും ഇല്ല.")
    issues = pd.DataFrame(vs.issues + vi.issues + cross_check(sales, vi.clean))
    from .validation import ISSUE_COLUMNS, SEVERITY_ORDER
    issues = issues.reindex(columns=ISSUE_COLUMNS)
    if not issues.empty:
        issues = issues.assign(_o=issues["Severity"].map(SEVERITY_ORDER)) \
            .sort_values(["_o", "Dataset", "Source file", "Excel row"], kind="stable") \
            .drop(columns="_o").reset_index(drop=True)
    stats = {"Sales lines": {"in": vs.rows_in, "out": vs.rows_out},
             "On-hand rows": {"in": vi.rows_in, "out": vi.rows_out}}
    for sev in ("ERROR", "WARNING", "INFO"):
        say(f"  • {sev:<7}: {int((issues['Severity'] == sev).sum()) if not issues.empty else 0}")
    say(f"  • Sales: {vs.rows_in} വരികളിൽ {vs.excluded} ഒഴിവാക്കി, {vs.rows_out} ഉപയോഗിക്കുന്നു")
    say(f"  • Stock: {vi.rows_in} വരികളിൽ {vi.excluded} ഒഴിവാക്കി, {vi.rows_out} ഉപയോഗിക്കുന്നു")

    step(3, "റിപ്പോർട്ടുകൾ കണക്കാക്കുന്നു (Pandas)…")
    b = build_reports(sales, vi.clean, top_n, top_by)
    k = b.kpis
    say(f"  • Total Sales Amount : {k['total_sales']:,.2f}")
    say(f"  • Total Quantity     : {k['total_qty']:,.0f}")
    say(f"  • Invoices / Customers / Items : {k['invoices']} / {k['customers']} / {k['items_sold']}")
    say(f"  • Top {top_n} items ({'Sales Amount' if top_by == 'amount' else 'Quantity'}):")
    for r in b.top_items.itertuples():
        say(f"      {r.rank:>2}. {r.item_name:<30} Qty {r.quantity:>8,.0f}   Amt {r.sales_amount:>14,.2f}")

    step(4, "Excel റിപ്പോർട്ട് ഉണ്ടാക്കുന്നു (OpenPyXL + charts)…")
    wb = build_workbook(b, issues, stats, sales_info + [inv_info], low_days)

    step(5, "പുതിയ ഫയലായി സേവ് ചെയ്യുന്നു…")
    if output is None:
        output = DEFAULT_OUTPUT_DIR / f"D365_Sales_Stock_Report_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    out = save_new(wb, Path(output), protected=inputs)
    say(f"  ✓ {out}")

    step(6, "ഒറിജിനൽ D365 ഫയലുകൾ മാറിയിട്ടില്ലെന്ന് ഉറപ്പാക്കുന്നു (SHA-256)…")
    for p, h in hashes.items():
        if sha256_of(p) != h:
            raise RuntimeError(f"സുരക്ഷാ പിശക്: {p.name} മാറിയിരിക്കുന്നു!")
        say(f"  ✓ {p.name} — മാറ്റമില്ല")
    return out


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="d365_report",
        description="D365 F&O Excel export-കളിൽ നിന്ന് Sales & Stock റിപ്പോർട്ട് (D365-ലേക്ക് "
                    "നേരിട്ട് connect ചെയ്യുന്നില്ല).")
    ap.add_argument("-s", "--sales", nargs="+", type=Path,
                    help="Sales invoice lines export (.xlsx). പല ഫയലുകൾ നൽകാം.")
    ap.add_argument("-i", "--inventory", type=Path, help="On-hand inventory export (.xlsx)")
    ap.add_argument("-o", "--output", type=Path, help="ഔട്ട്പുട്ട് ഫയൽ (default: output/…)")
    ap.add_argument("--top", type=int, default=DEFAULT_TOP_N, help="Top N items (default 10)")
    ap.add_argument("--top-by", choices=["amount", "quantity"], default="amount",
                    help="Top items: Sales Amount (default) അല്ലെങ്കിൽ Quantity അനുസരിച്ച്")
    ap.add_argument("--from", dest="date_from", help="തുടക്ക തീയതി YYYY-MM-DD")
    ap.add_argument("--to", dest="date_to", help="അവസാന തീയതി YYYY-MM-DD")
    ap.add_argument("--monthfirst", action="store_true",
                    help="Text തീയതികൾ MM-DD-YYYY ആണ് (default: DD-MM-YYYY)")
    ap.add_argument("--sales-sheet", help="Sales ഫയലിലെ sheet പേര് (default: ആദ്യ sheet)")
    ap.add_argument("--inventory-sheet", help="Inventory ഫയലിലെ sheet പേര്")
    ap.add_argument("--low-days", type=int, default=LOW_STOCK_COVER_DAYS,
                    help=f"LOW stock: ഇതിൽ കുറവ് ദിവസത്തെ cover (default {LOW_STOCK_COVER_DAYS})")
    ap.add_argument("--create-sample", action="store_true", help="Sample D365 export ഫയലുകൾ മാത്രം ഉണ്ടാക്കുക")
    a = ap.parse_args(argv)

    try:
        if a.create_sample:
            create_samples()
            return 0
        if a.top < 1:
            raise D365InputError("--top 1-ഓ അതിൽ കൂടുതലോ ആയിരിക്കണം")
        if not a.sales and not a.inventory:
            print("ഇൻപുട്ട് നൽകിയിട്ടില്ല — sample D365 exports ഉപയോഗിക്കുന്നു.")
            create_samples()
            a.sales, a.inventory = [DEFAULT_SALES_SAMPLE], DEFAULT_INVENTORY_SAMPLE
        elif not a.sales or not a.inventory:
            raise D365InputError("--sales, --inventory രണ്ടും നൽകണം.")
        config.LOW_STOCK_COVER_DAYS = a.low_days
        run(a.sales, a.inventory, a.output, a.top, a.top_by, a.date_from, a.date_to,
            not a.monthfirst, a.sales_sheet, a.inventory_sheet, a.low_days)
        print("\nപൂർത്തിയായി ✔")
        return 0
    except (D365InputError, ValueError) as e:
        print(f"\nപിശക്: {e}", file=sys.stderr)
        return 1
