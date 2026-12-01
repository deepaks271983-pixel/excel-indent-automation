"""
D365 Reporting Automation — tests.

Run:  python -m unittest discover -s tests -v
"""

import hashlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd
from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from d365_reporting import loader, reports, validation  # noqa: E402
from d365_reporting.cli import run  # noqa: E402
from d365_reporting.excel_writer import save_new  # noqa: E402
from d365_reporting.sample_data import create_samples  # noqa: E402

SALES_HDR = ["Invoice date", "Invoice", "Line number", "Customer account", "Customer name",
             "Item number", "Product name", "Site", "Warehouse", "Quantity", "Unit price", "Net amount"]
INV_HDR = ["Item number", "Product name", "Site", "Warehouse", "Batch number",
           "Physical inventory", "Physical reserved", "Available physical", "Cost price"]


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def write_xlsx(path, headers, rows, title_rows=()):
    wb = Workbook()
    ws = wb.active
    for t in title_rows:
        ws.append(t)
    ws.append(headers)
    for r in rows:
        ws.append(r)
    wb.save(path)
    return Path(path)


def S(d, inv, ln, cust, item, qty, price, amt=None, wh="WH1", name="Cust"):
    return [d, inv, ln, cust, name, item, f"Item {item}", "SITE1", wh, qty, price,
            qty * price if amt is None else amt]


BASIC_SALES = [
    S(date(2026, 1, 5), "INV-1", 1, "C1", "A", 10, 100),        # Mon wk2
    S(date(2026, 1, 5), "INV-1", 2, "C1", "B", 5, 20),
    S(date(2026, 1, 12), "INV-2", 1, "C2", "A", 2, 100),        # wk3
    S(date(2026, 2, 3), "INV-3", 1, "C2", "C", 1, 1000),        # Feb
    S(date(2026, 2, 4), "CN-1", 1, "C1", "A", -1, 100),         # return
]
BASIC_INV = [
    ["A", "Item A", "SITE1", "WH1", "B1", 30, 5, 25, 80],
    ["A", "Item A", "SITE1", "WH1", "B2", 10, 0, 10, 80],       # batch 2 → aggregated
    ["B", "Item B", "SITE1", "WH1", "B1", 0, 0, 0, 15],
    ["C", "Item C", "SITE1", "WH2", "B1", 50, 0, 50, 700],
]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestLoader(Base):
    """1. Excel വായന"""

    def test_header_detected_below_title_rows(self):
        p = write_xlsx(self.tmp / "s.xlsx", SALES_HDR, BASIC_SALES,
                       title_rows=[["Invoice journal lines"], ["Company: USMF"], []])
        df, info = loader.read_sales([p])
        self.assertEqual(info[0].header_row, 4)
        self.assertEqual(len(df), 5)
        self.assertEqual(df.loc[0, "_source_row"], 5)

    def test_aliases_entity_style_names(self):
        hdr = ["InvoiceDate", "InvoiceNumber", "InvoiceCustomerAccountNumber", "ItemNumber",
               "InvoicedQuantity", "LineAmount"]
        p = write_xlsx(self.tmp / "e.xlsx", hdr, [[date(2026, 1, 1), "I1", "C1", "X", 2, 50]])
        df, info = loader.read_sales([p])
        self.assertEqual(set(info[0].mapped_columns),
                         {"invoice_date", "invoice_id", "customer_account", "item_number",
                          "quantity", "line_amount"})

    def test_missing_required_column(self):
        p = write_xlsx(self.tmp / "bad.xlsx", ["Invoice date", "Invoice", "Customer account",
                                               "Item number", "Net amount"],
                       [[date(2026, 1, 1), "I1", "C1", "X", 5]])
        with self.assertRaisesRegex(loader.D365InputError, "Quantity"):
            loader.read_sales([p])

    def test_reading_does_not_modify_file(self):
        p = write_xlsx(self.tmp / "s.xlsx", SALES_HDR, BASIC_SALES)
        h = sha256(p)
        loader.read_sales([p])
        self.assertEqual(sha256(p), h)


class TestValidation(Base):
    """2. Missing / duplicate പരിശോധന"""

    def _sales(self, rows):
        p = write_xlsx(self.tmp / f"s{len(list(self.tmp.iterdir()))}.xlsx", SALES_HDR, rows)
        df, _ = loader.read_sales([p])
        return validation.validate_sales(df)

    def checks(self, res, sev=None):
        return [i["Check"] for i in res.issues if sev is None or i["Severity"] == sev]

    def test_exact_duplicate_excluded(self):
        res = self._sales(BASIC_SALES + [BASIC_SALES[0]])
        self.assertEqual(res.rows_out, 5)
        self.assertIn("Duplicate record", self.checks(res, "ERROR"))
        dup = [i for i in res.issues if i["Check"] == "Duplicate record"][0]
        self.assertEqual(dup["Excel row"], 7)
        self.assertIn("row 2", dup["Details"])

    def test_duplicate_across_two_files(self):
        a = write_xlsx(self.tmp / "jan.xlsx", SALES_HDR, BASIC_SALES[:3])
        b = write_xlsx(self.tmp / "feb.xlsx", SALES_HDR, BASIC_SALES[2:])
        df, _ = loader.read_sales([a, b])
        res = validation.validate_sales(df)
        self.assertEqual(res.rows_out, 5)

    def test_missing_critical_values_excluded(self):
        rows = [list(r) for r in BASIC_SALES]
        rows[0][5] = None       # item
        rows[1][9] = None       # qty
        rows[2][3] = "  "       # customer (spaces only)
        res = self._sales(rows)
        self.assertEqual(res.rows_out, 2)
        self.assertEqual(self.checks(res, "ERROR").count("Missing value"), 3)
        self.assertFalse(res.clean["item_number"].isna().any())
        self.assertNotIn("nan", set(res.clean["item_number"]))

    def test_invalid_number_and_date(self):
        rows = [list(r) for r in BASIC_SALES]
        rows[0][9] = "12 pcs"
        rows[1][0] = "31-02-2026"
        res = self._sales(rows)
        self.assertIn("Invalid number", self.checks(res, "ERROR"))
        self.assertIn("Invalid date", self.checks(res, "ERROR"))
        self.assertEqual(res.rows_out, 3)

    def test_text_numbers_and_text_dates_accepted(self):
        rows = [list(r) for r in BASIC_SALES]
        rows[0][0] = "05-01-2026"
        rows[0][11] = "1,000.00"
        res = self._sales(rows)
        self.assertEqual(res.rows_out, 5)
        self.assertEqual(res.clean.loc[0, "invoice_date"], pd.Timestamp("2026-01-05"))
        self.assertEqual(res.clean.loc[0, "line_amount"], 1000.0)

    def test_blank_amount_calculated_and_return_flagged(self):
        rows = [list(r) for r in BASIC_SALES]
        rows[1][11] = None
        res = self._sales(rows)
        self.assertEqual(res.clean.loc[1, "line_amount"], 100.0)
        self.assertIn("Amount calculated", self.checks(res, "WARNING"))
        self.assertIn("Return / credit note", self.checks(res, "INFO"))

    def test_amount_mismatch_warning(self):
        rows = [list(r) for r in BASIC_SALES]
        rows[0][11] = 500          # 10 × 100 = 1000
        res = self._sales(rows)
        self.assertIn("Amount mismatch", self.checks(res, "WARNING"))
        self.assertEqual(res.rows_out, 5)

    def test_inventory_batches_aggregated_and_duplicates_removed(self):
        p = write_xlsx(self.tmp / "i.xlsx", INV_HDR, BASIC_INV + [BASIC_INV[0]])
        df, _ = loader.read_inventory(p)
        res = validation.validate_inventory(df)
        a = res.clean[res.clean["item_number"] == "A"].iloc[0]
        self.assertEqual(a["available_physical"], 35)
        self.assertEqual(a["stock_value"], 40 * 80)
        self.assertEqual(len(res.clean), 3)
        self.assertIn("Duplicate record", [i["Check"] for i in res.issues])


class TestReports(Base):
    """3. കണക്കുകൾ"""

    def setUp(self):
        super().setUp()
        s = write_xlsx(self.tmp / "s.xlsx", SALES_HDR, BASIC_SALES)
        i = write_xlsx(self.tmp / "i.xlsx", INV_HDR, BASIC_INV)
        self.sales = validation.validate_sales(loader.read_sales([s])[0]).clean
        self.inv = validation.validate_inventory(loader.read_inventory(i)[0]).clean
        self.b = reports.build_reports(self.sales, self.inv, top_n=2)

    def test_totals(self):
        self.assertEqual(self.b.kpis["total_qty"], 17)
        self.assertEqual(self.b.kpis["total_sales"], 1000 + 100 + 200 + 1000 - 100)
        self.assertEqual(self.b.kpis["invoices"], 4)

    def test_item_wise(self):
        it = self.b.item_sales.set_index("item_number")
        self.assertEqual(it.loc["A", "quantity"], 11)
        self.assertEqual(it.loc["A", "sales_amount"], 1100)
        self.assertEqual(it.loc["A", "invoices"], 3)
        self.assertAlmostEqual(self.b.item_sales["share"].sum(), 1.0)

    def test_top_n(self):
        self.assertEqual(list(self.b.top_items["item_number"]), ["A", "C"])
        by_qty = reports.top_n_items(self.b.item_sales, 2, "quantity")
        self.assertEqual(list(by_qty["item_number"]), ["A", "B"])

    def test_customer_wise(self):
        cu = self.b.customer_sales.set_index("customer_account")
        self.assertEqual(cu.loc["C2", "sales_amount"], 1200)
        self.assertEqual(cu.loc["C1", "invoices"], 2)

    def test_weekly_and_monthly_reconcile(self):
        self.assertEqual(self.b.weekly["sales_amount"].sum(), self.b.kpis["total_sales"])
        self.assertEqual(self.b.monthly["sales_amount"].sum(), self.b.kpis["total_sales"])
        self.assertEqual(list(self.b.monthly["month"]), ["Jan-2026", "Feb-2026"])
        self.assertEqual(self.b.weekly.loc[0, "week"], "2026-W02")
        self.assertEqual(len(self.b.weekly), 5)                 # W02..W06, gaps filled with 0

    def test_stock_status(self):
        d = self.b.stock_detail.set_index(["item_number", "warehouse"])
        self.assertEqual(d.loc[("B", "WH1"), "status"], "OUT OF STOCK")
        self.assertEqual(d.loc[("C", "WH2"), "status"], "NO SALES")
        wh = self.b.warehouse_stock.set_index("warehouse")
        self.assertEqual(wh.loc["WH1", "available_physical"], 35)


class TestEndToEnd(Base):
    """4. Sample data ഉപയോഗിച്ച് മുഴുവൻ റിപ്പോർട്ട്"""

    def setUp(self):
        super().setUp()
        self.s, self.i = create_samples(self.tmp / "sales.xlsx", self.tmp / "inv.xlsx")
        self.hashes = (sha256(self.s), sha256(self.i))
        self.out = run([self.s], self.i, self.tmp / "out" / "r.xlsx", quiet=True)

    def test_sheets_charts_and_inputs_unchanged(self):
        wb = load_workbook(self.out)
        self.assertEqual(wb.sheetnames, ["Dashboard", "Item Sales", "Top Items", "Customer Sales",
                                         "Warehouse Stock", "Stock Detail", "Weekly Summary",
                                         "Monthly Summary", "Data Validation", "Report Info"])
        self.assertEqual(len(wb["Dashboard"]._charts), 6)
        self.assertEqual((sha256(self.s), sha256(self.i)), self.hashes)

    def test_sample_validation_counts(self):
        wb = load_workbook(self.out)
        ws = wb["Data Validation"]
        self.assertEqual([ws["B6"].value, ws["C6"].value], [1863, 11])   # sales read / excluded
        self.assertEqual([ws["B7"].value, ws["C7"].value], [108, 3])     # stock read / excluded

    def test_never_overwrites(self):
        out2 = run([self.s], self.i, self.out, quiet=True)
        self.assertNotEqual(out2, self.out)
        self.assertEqual(out2.name, "r_1.xlsx")

    def test_refuses_input_as_output(self):
        with self.assertRaises(ValueError):
            save_new(Workbook(), self.s, protected=[self.s])

    @unittest.skipUnless(shutil.which("soffice"), "LibreOffice ഇല്ല")
    def test_formulas_recalculate_to_pandas_values(self):
        outdir = self.tmp / "calc"
        subprocess.run(["soffice", "--headless", "--calc", "--convert-to", "xlsx", "--outdir",
                        str(outdir), str(self.out)], check=True, capture_output=True, timeout=180)
        wb = load_workbook(outdir / self.out.name, data_only=True)
        errors = [(ws.title, c.coordinate) for ws in wb for row in ws.iter_rows() for c in row
                  if isinstance(c.value, str) and c.value.startswith("#")]
        self.assertEqual(errors, [])
        sales = validation.validate_sales(loader.read_sales([self.s])[0]).clean
        d = wb["Dashboard"]
        self.assertAlmostEqual(d["A5"].value, sales["line_amount"].sum(), places=2)
        self.assertAlmostEqual(d["G5"].value, sales["quantity"].sum())
        self.assertEqual(d["M5"].value, sales["invoice_id"].nunique())
        self.assertEqual(d["S5"].value, sales["customer_account"].nunique())
        self.assertEqual(d["S9"].value, 14)                       # 11 + 3 rows excluded


if __name__ == "__main__":
    unittest.main()
