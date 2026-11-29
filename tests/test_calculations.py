"""
Indent Automation — കണക്കുകളുടെയും ഫയൽ സുരക്ഷയുടെയും tests.

Run:  python -m unittest discover -s tests -v
"""

import hashlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import indent_automation as ia  # noqa: E402


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class TestPureCalculations(unittest.TestCase):
    """1. അടിസ്ഥാന കണക്കുകൾ"""

    def test_required_stock_default_15_days(self):
        self.assertEqual(ia.calculate_required_stock(40), 600)
        self.assertEqual(ia.DEFAULT_TARGET_DAYS, 15)

    def test_required_stock_custom_days(self):
        self.assertEqual(ia.calculate_required_stock(12.5, 20), 250)

    def test_indent_when_stock_short(self):
        self.assertEqual(ia.calculate_suggested_indent(600, 350), 250)

    def test_indent_never_negative(self):
        self.assertEqual(ia.calculate_suggested_indent(375, 500), 0)

    def test_indent_exact_match_is_zero(self):
        self.assertEqual(ia.calculate_suggested_indent(225, 225), 0)

    def test_zero_stock(self):
        row = ia.calculate_row(ia.Product("X", 10, 0))
        self.assertEqual(row["suggested_indent"], 150)
        self.assertEqual(row["status"], "URGENT")

    def test_zero_sales(self):
        row = ia.calculate_row(ia.Product("X", 0, 50))
        self.assertEqual(row["required_stock"], 0)
        self.assertEqual(row["suggested_indent"], 0)
        self.assertIsNone(row["stock_cover"])
        self.assertEqual(row["status"], "OK")

    def test_status_rules(self):
        self.assertEqual(ia.calculate_status(0, 20, 15), "OK")
        self.assertEqual(ia.calculate_status(10, 10, 15), "ORDER")   # 10 >= 7.5
        self.assertEqual(ia.calculate_status(10, 5, 15), "URGENT")   # 5 < 7.5

    def test_per_product_target_days_override(self):
        row = ia.calculate_row(ia.Product("X", 10, 100, target_days=30), default_days=15)
        self.assertEqual(row["required_stock"], 300)
        self.assertEqual(row["suggested_indent"], 200)

    def test_sample_data_expected_values(self):
        expected = {  # name: (required, indent, status)
            "Rice (Matta) 5kg": (600, 250, "ORDER"),
            "Coconut Oil 1L": (375, 0, "OK"),
            "Sugar 1kg": (450, 330, "URGENT"),
            "Tea Powder 250g": (270, 0, "OK"),
            "Wheat Flour (Atta) 5kg": (330, 240, "URGENT"),
            "Toor Dal 1kg": (225, 0, "OK"),
            "Milk Powder 500g": (187.5, 67.5, "ORDER"),
            "Salt 1kg": (300, 0, "OK"),
            "Bath Soap 100g": (525, 225, "ORDER"),
            "Detergent Powder 1kg": (150, 150, "URGENT"),
        }
        self.assertEqual(len(ia.SAMPLE_PRODUCTS), 10)
        total = 0
        for name, avg, stock in ia.SAMPLE_PRODUCTS:
            row = ia.calculate_row(ia.Product(name, avg, stock))
            self.assertEqual((row["required_stock"], row["suggested_indent"], row["status"]),
                             expected[name], name)
            total += row["suggested_indent"]
        self.assertEqual(total, 1262.5)


class TestFileSafety(unittest.TestCase):
    """2. ഒരിക്കലും overwrite ചെയ്യുന്നില്ല"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_safe_output_path_increments(self):
        p = self.tmp / "r.xlsx"
        self.assertEqual(ia.safe_output_path(p), p)
        p.write_bytes(b"orig")
        self.assertEqual(ia.safe_output_path(p).name, "r_1.xlsx")
        (self.tmp / "r_1.xlsx").write_bytes(b"x")
        self.assertEqual(ia.safe_output_path(p).name, "r_2.xlsx")

    def test_existing_output_is_preserved(self):
        sample = ia.create_sample_input(self.tmp / "in.xlsx")
        out = self.tmp / "report.xlsx"
        out.write_bytes(b"do not touch")
        saved = ia.run(sample, out, 15)
        self.assertEqual(out.read_bytes(), b"do not touch")
        self.assertEqual(saved.name, "report_1.xlsx")

    def test_input_file_unchanged(self):
        sample = ia.create_sample_input(self.tmp / "in.xlsx")
        before = sha256(sample)
        ia.run(sample, self.tmp / "out.xlsx", 15)
        self.assertEqual(sha256(sample), before)

    def test_create_sample_does_not_overwrite(self):
        p = self.tmp / "s.xlsx"
        ia.create_sample_input(p)
        before = sha256(p)
        ia.create_sample_input(p)
        self.assertEqual(sha256(p), before)

    def test_output_equal_to_input_rejected(self):
        sample = ia.create_sample_input(self.tmp / "in.xlsx")
        with self.assertRaises(ValueError):
            ia.run(sample, sample, 15)


class TestInputReading(unittest.TestCase):
    """3. ഇൻപുട്ട് വായന"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def _write(self, rows):
        wb = Workbook()
        for r in rows:
            wb.active.append(r)
        p = self.tmp / "in.xlsx"
        wb.save(p)
        return p

    def test_reads_sample(self):
        products = ia.read_products(ia.create_sample_input(self.tmp / "s.xlsx"))
        self.assertEqual(len(products), 10)
        self.assertEqual(products[0].name, "Rice (Matta) 5kg")

    def test_header_aliases_and_target_days_column(self):
        p = self._write([["Item", "Daily Sales", "Stock", "Target Days"],
                         ["A", 5, 10, 30], ["B", 2, 1, None], [None, None, None, None]])
        products = ia.read_products(p)
        self.assertEqual(len(products), 2)
        self.assertEqual(products[0].target_days, 30)
        self.assertIsNone(products[1].target_days)

    def test_negative_rejected(self):
        p = self._write([["Product Name", "Average Daily Sales", "Current Stock"], ["A", -1, 10]])
        with self.assertRaises(ValueError):
            ia.read_products(p)

    def test_period_sales_with_sales_days(self):
        p = self._write([["Code", "Product name", "Stock", "Sale Qty"],
                         ["X1", "A", 10, 210], ["X2", "B", 0, 420],
                         [None, None, None, None], [None, "Stock Value", None, None]])
        products = ia.read_products(p, sales_days=210)
        self.assertEqual([x.name for x in products], ["A", "B"])  # total വരി ഒഴിവാക്കി
        self.assertEqual(products[0].avg_daily_sales, 1)
        self.assertEqual(products[1].avg_daily_sales, 2)
        self.assertEqual(ia.calculate_row(products[1], 20)["suggested_indent"], 40)

    def test_period_sales_requires_sales_days(self):
        p = self._write([["Product name", "Stock", "Sale Qty"], ["A", 10, 210]])
        with self.assertRaises(ValueError):
            ia.read_products(p)

    def test_missing_header_rejected(self):
        p = self._write([["foo", "bar"], [1, 2]])
        with self.assertRaises(ValueError):
            ia.read_products(p)


class TestWorkbookFormulas(unittest.TestCase):
    """4. Excel formulas ശരിയായി എഴുതിയിട്ടുണ്ടോ"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        products = [ia.Product(n, a, s) for n, a, s in ia.SAMPLE_PRODUCTS]
        cls.path = ia.save_new_workbook(ia.build_report(products), cls.tmp / "r.xlsx")
        cls.wb = load_workbook(cls.path)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_sheets(self):
        self.assertEqual(self.wb.sheetnames, ["Dashboard", "Indent", "Summary", "Settings"])

    def test_formulas_row5(self):
        ws = self.wb["Indent"]
        self.assertEqual(ws["E5"].value, "=Settings!$B$4")
        self.assertEqual(ws["F5"].value, "=C5*E5")
        self.assertEqual(ws["G5"].value, "=MAX(0,F5-D5)")
        self.assertEqual(self.wb["Settings"]["B4"].value, 15)

    def test_charts_present(self):
        self.assertEqual(len(self.wb["Dashboard"]._charts), 2)
        self.assertEqual(len(self.wb["Summary"]._charts), 1)


@unittest.skipUnless(shutil.which("soffice") or shutil.which("libreoffice"), "LibreOffice ഇല്ല")
class TestRecalculatedValues(unittest.TestCase):
    """5. LibreOffice ഉപയോഗിച്ച് formulas കണക്കാക്കി Python ഫലവുമായി ഒത്തുനോക്കുന്നു"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        products = [ia.Product(n, a, s) for n, a, s in ia.SAMPLE_PRODUCTS]
        src = ia.save_new_workbook(ia.build_report(products), cls.tmp / "src" / "r.xlsx")
        outdir = cls.tmp / "calc"
        exe = shutil.which("soffice") or shutil.which("libreoffice")
        subprocess.run([exe, "--headless", f"-env:UserInstallation=file://{cls.tmp}/lo",
                        "--convert-to", "xlsx", "--outdir", str(outdir), str(src)],
                       check=True, capture_output=True, timeout=180)
        cls.wb = load_workbook(outdir / "r.xlsx", data_only=True)
        cls.products = products

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_each_row_matches_python(self):
        ws = self.wb["Indent"]
        for i, p in enumerate(self.products):
            r = ia.FIRST_DATA_ROW + i
            exp = ia.calculate_row(p)
            self.assertAlmostEqual(ws[f"F{r}"].value, exp["required_stock"], msg=p.name)
            self.assertAlmostEqual(ws[f"G{r}"].value, exp["suggested_indent"], msg=p.name)
            self.assertEqual(ws[f"I{r}"].value, exp["status"], msg=p.name)

    def test_summary_values(self):
        ws = self.wb["Summary"]
        self.assertEqual(ws["B5"].value, 10)
        self.assertAlmostEqual(ws["B9"].value, 1262.5)
        self.assertEqual(ws["B10"].value, 6)
        self.assertEqual(ws["B12"].value, 3)
        self.assertEqual(ws["B15"].value, "Sugar 1kg")
        self.assertEqual(self.wb["Dashboard"]["E5"].value, ws["B9"].value)

    def test_dashboard_top_n_sorted(self):
        ws = self.wb["Dashboard"]
        names = [ws[f"S{r}"].value for r in range(5, 15)]
        indents = [ws[f"V{r}"].value for r in range(5, 15)]
        self.assertEqual(names[0], "Sugar 1kg")              # 330 — ഏറ്റവും കൂടുതൽ
        self.assertEqual(indents, sorted(indents, reverse=True))
        self.assertEqual(len(set(names)), 10)                 # ഒരേ Indent ഉള്ളവ ആവർത്തിക്കുന്നില്ല


CMP_PRODUCTS = [  # (name, avg, stock, existing indent) -> calc indent @30 days
    ("Over", 10, 100, 500),     # calc 200 -> REDUCE  (-300)
    ("Under", 10, 0, 100),      # calc 300 -> INCREASE (+200)
    ("Same", 10, 100, 200),     # calc 200 -> MATCH
    ("NoSale", 0, 0, 50),       # calc 0   -> REDUCE  (-50)
    ("Blank", 5, 0, None),      # existing ഇല്ല -> "-"
]


class TestComparison(unittest.TestCase):
    """6. Existing Indent vs Calculated Indent"""

    def test_pure_comparison(self):
        self.assertEqual(ia.calculate_comparison(200, 500), (-300, "REDUCE"))
        self.assertEqual(ia.calculate_comparison(300, 100), (200, "INCREASE"))
        self.assertEqual(ia.calculate_comparison(200, 200), (0, "MATCH"))
        self.assertEqual(ia.calculate_comparison(200.3, 200)[1], "MATCH")
        self.assertEqual(ia.calculate_comparison(10, None), (None, "-"))

    def test_reader_picks_indent_column(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            wb = Workbook()
            ws = wb.active
            ws.append(["Code", "Product name", "Stock", "Indent", "Total Stock", "Sale Qty"])
            ws.append(["X", "A", 10, 25, 35, 210])
            ws.append(["Y", "B", 10, None, 10, 210])
            wb.save(tmp / "in.xlsx")
            products = ia.read_products(tmp / "in.xlsx", sales_days=210)
            self.assertEqual(products[0].existing_indent, 25)
            self.assertEqual(products[0].current_stock, 10)  # "Total Stock" അല്ല
            self.assertIsNone(products[1].existing_indent)
        finally:
            shutil.rmtree(tmp)

    def test_no_compare_columns_without_indent(self):
        wb = ia.build_report([ia.Product("A", 1, 1)])
        self.assertIsNone(wb["Indent"]["J4"].value)

    def test_compare_columns_written(self):
        products = [ia.Product(n, a, s, existing_indent=e) for n, a, s, e in CMP_PRODUCTS]
        ws = ia.build_report(products, 30)["Indent"]
        self.assertEqual(ws["J4"].value, "Existing Indent")
        self.assertEqual(ws["K5"].value, '=IF(J5="","-",G5-J5)')


@unittest.skipUnless(shutil.which("soffice") or shutil.which("libreoffice"), "LibreOffice ഇല്ല")
class TestComparisonRecalculated(unittest.TestCase):
    """7. Comparison formulas LibreOffice-ൽ കണക്കാക്കി Python-ഉമായി ഒത്തുനോക്കുന്നു"""

    def test_values(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            products = [ia.Product(n, a, s, existing_indent=e) for n, a, s, e in CMP_PRODUCTS]
            src = ia.save_new_workbook(ia.build_report(products, 30), tmp / "src" / "c.xlsx")
            exe = shutil.which("soffice") or shutil.which("libreoffice")
            subprocess.run([exe, "--headless", f"-env:UserInstallation=file://{tmp}/lo",
                            "--convert-to", "xlsx", "--outdir", str(tmp / "calc"), str(src)],
                           check=True, capture_output=True, timeout=180)
            wb = load_workbook(tmp / "calc" / "c.xlsx", data_only=True)
            ws = wb["Indent"]
            for i, p in enumerate(products):
                r = ia.FIRST_DATA_ROW + i
                exp = ia.calculate_row(p, 30)
                self.assertEqual(ws[f"L{r}"].value, exp["remark"], p.name)
                if exp["difference"] is None:
                    self.assertEqual(ws[f"K{r}"].value, "-")
                else:
                    self.assertAlmostEqual(ws[f"K{r}"].value, exp["difference"], msg=p.name)
            sm = wb["Summary"]
            self.assertAlmostEqual(sm["B18"].value, 850)    # existing total
            self.assertAlmostEqual(sm["B19"].value, 850)    # calc total 200+300+200+0+150
            self.assertAlmostEqual(sm["B21"].value, 350)    # excess
            self.assertAlmostEqual(sm["B22"].value, 200)    # shortfall
            self.assertEqual((sm["B23"].value, sm["B24"].value, sm["B25"].value), (2, 1, 1))
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main(verbosity=2)
