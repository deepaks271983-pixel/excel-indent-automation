"""
ഡാറ്റ ഗുണനിലവാര പരിശോധന (Data Validation).

ഓരോ പ്രശ്നവും ഒരു 'Issue' ആയി രേഖപ്പെടുത്തുന്നു — Excel വരി നമ്പർ സഹിതം, അതിനാൽ
ഉപയോക്താവിന് D365-ൽ / ഒറിജിനൽ ഫയലിൽ ചെന്ന് പരിശോധിക്കാം.

Severity:
    ERROR   — റിപ്പോർട്ടിൽ നിന്ന് ഒഴിവാക്കി (Excluded)
    WARNING — റിപ്പോർട്ടിൽ ഉൾപ്പെടുത്തി, പക്ഷേ പരിശോധിക്കണം
    INFO    — അറിയിപ്പ് മാത്രം (ഉദാ: Return / Credit note)
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import AMOUNT_TOLERANCE, DISPLAY_NAMES

ISSUE_COLUMNS = ["Severity", "Dataset", "Source file", "Excel row", "Check", "Column",
                 "Value", "Details", "Action"]
SEVERITY_ORDER = {"ERROR": 0, "WARNING": 1, "INFO": 2}


@dataclass
class ValidationResult:
    clean: pd.DataFrame
    issues: list[dict] = field(default_factory=list)
    rows_in: int = 0
    rows_out: int = 0

    @property
    def excluded(self) -> int:
        return self.rows_in - self.rows_out

    def issues_frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.issues, columns=ISSUE_COLUMNS)


def _issue(res: ValidationResult, row, sev: str, dataset: str, check: str, col: str = "",
           value="", details: str = "", action: str = "") -> None:
    if not action:
        action = {"ERROR": "Excluded", "WARNING": "Included - review", "INFO": "Included"}[sev]
    res.issues.append({
        "Severity": sev, "Dataset": dataset,
        "Source file": row.get("_source_file", "") if row is not None else "",
        "Excel row": int(row["_source_row"]) if row is not None and "_source_row" in row else None,
        "Check": check, "Column": DISPLAY_NAMES.get(col, col),
        "Value": "" if value is None or (isinstance(value, float) and np.isnan(value)) else str(value),
        "Details": details, "Action": action,
    })


# ---------------------------------------------------------------------------
# Type conversion helpers
# ---------------------------------------------------------------------------
def _is_missing(v) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def _blank_to_na(s: pd.Series) -> pd.Series:
    """NaN / NaT / '' / '   ' → None; text-ന്റെ മുന്നിലും പിന്നിലുമുള്ള space നീക്കുന്നു."""
    return s.astype(object).map(lambda v: None if _is_missing(v)
                                else (v.strip() if isinstance(v, str) else v))


def _to_text(s: pd.Series) -> pd.Series:
    """ID കോളങ്ങൾ text ആക്കുന്നു: 10 / 10.0 → '10', blank → NA."""
    def conv(v):
        if _is_missing(v):
            return None
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        return str(v).strip()
    return s.astype(object).map(conv)


def to_number(s: pd.Series) -> tuple[pd.Series, pd.Series]:
    """'1,250.50' / ' 12 ' / '(15)' → float. Return (numbers, invalid_mask)."""
    def conv(v):
        if v is None:
            return np.nan
        if isinstance(v, (int, float, np.number)) and not isinstance(v, bool):
            return float(v)
        t = str(v).strip().replace(",", "")
        if t.startswith("(") and t.endswith(")"):      # accounting negative
            t = "-" + t[1:-1]
        try:
            return float(t)
        except ValueError:
            return "INVALID"
    conv_s = _blank_to_na(s).map(conv)
    invalid = conv_s.map(lambda v: isinstance(v, str))
    nums = pd.to_numeric(conv_s.where(~invalid, np.nan), errors="coerce").astype(float)
    return nums, invalid


def to_date(s: pd.Series, dayfirst: bool = True) -> tuple[pd.Series, pd.Series]:
    """Excel date cell / Excel serial number / '15-01-2026' text → Timestamp."""
    def conv(v):
        if v is None:
            return pd.NaT
        if isinstance(v, pd.Timestamp):
            return v
        if hasattr(v, "year") and hasattr(v, "month"):
            return pd.Timestamp(v)
        if isinstance(v, (int, float, np.number)) and not isinstance(v, bool):
            if 20000 < float(v) < 80000:             # Excel serial date
                return pd.Timestamp("1899-12-30") + pd.Timedelta(days=float(v))
            return "INVALID"
        try:
            return pd.to_datetime(str(v).strip(), dayfirst=dayfirst)
        except (ValueError, TypeError, OverflowError):
            return "INVALID"
    conv_s = _blank_to_na(s).map(conv)
    invalid = conv_s.map(lambda v: isinstance(v, str))
    dates = pd.to_datetime(conv_s.where(~invalid, pd.NaT), errors="coerce")
    return dates.dt.normalize(), invalid


# ---------------------------------------------------------------------------
# Sales validation
# ---------------------------------------------------------------------------
TEXT_SALES = ["invoice_id", "sales_order", "line_number", "customer_account", "customer_name",
              "item_number", "item_name", "site", "warehouse", "unit", "currency"]
CRITICAL_SALES = ["invoice_date", "invoice_id", "customer_account", "item_number", "quantity",
                  "line_amount"]


def validate_sales(df: pd.DataFrame, dayfirst: bool = True) -> ValidationResult:
    res = ValidationResult(clean=df, rows_in=len(df))
    df = df.copy()
    ds = "Sales"
    drop = pd.Series(False, index=df.index)

    for c in TEXT_SALES:
        if c in df:
            df[c] = _to_text(df[c])

    # 1. Exact duplicates — മുഴുവൻ വരിയും ഒന്നുതന്നെ (ഒരേ ഫയലിലോ പല ഫയലുകളിലോ)
    dup = df.duplicated("_row_signature", keep="first")
    first_row = df.drop_duplicates("_row_signature").set_index("_row_signature")
    for i in df.index[dup]:
        r = df.loc[i]
        orig = first_row.loc[r["_row_signature"]]
        _issue(res, r, "ERROR", ds, "Duplicate record", "invoice_id", r.get("invoice_id"),
               f"Same as {orig['_source_file']} row {int(orig['_source_row'])}")
    drop |= dup

    # 2. Date / number conversion
    df["invoice_date"], bad_date = to_date(df["invoice_date"], dayfirst)
    for c in ["quantity", "unit_price", "line_amount"]:
        if c in df:
            raw = df[c].copy()
            df[c], bad = to_number(df[c])
            for i in df.index[bad & ~drop]:
                _issue(res, df.loc[i], "ERROR", ds, "Invalid number", c, raw[i],
                       "Numeric value expected")
            drop |= bad
    for i in df.index[bad_date & ~drop]:
        _issue(res, df.loc[i], "ERROR", ds, "Invalid date", "invoice_date",
               res.clean.loc[i, "invoice_date"], "Date could not be read")
    drop |= bad_date

    # 3. Amount: Net amount ഇല്ലെങ്കിൽ Qty × Unit price
    if "line_amount" not in df:
        df["line_amount"] = df["quantity"] * df["unit_price"]
        _issue(res, None, "INFO", ds, "Amount calculated", "line_amount", "",
               "Net amount column not in export - calculated as Quantity x Unit price",
               "Included")
    elif "unit_price" in df:
        fill = df["line_amount"].isna() & df["unit_price"].notna() & df["quantity"].notna() & ~drop
        for i in df.index[fill]:
            _issue(res, df.loc[i], "WARNING", ds, "Amount calculated", "line_amount", "",
                   "Net amount blank - used Quantity x Unit price")
        df.loc[fill, "line_amount"] = df.loc[fill, "quantity"] * df.loc[fill, "unit_price"]

    # 4. Missing critical values
    for c in CRITICAL_SALES:
        miss = df[c].isna() & ~drop
        for i in df.index[miss]:
            _issue(res, df.loc[i], "ERROR", ds, "Missing value", c, "",
                   f"{DISPLAY_NAMES[c]} is blank")
        drop |= miss

    # 5. Missing optional (report-ൽ "(blank)" എന്ന് കാണിക്കും)
    for c in ["item_name", "customer_name", "warehouse"]:
        if c in df:
            miss = df[c].isna() & ~drop
            for i in df.index[miss]:
                _issue(res, df.loc[i], "WARNING", ds, "Missing value", c, "",
                       f"{DISPLAY_NAMES[c]} is blank")

    # 6. Same invoice line key, different data (പഴയ / പുതിയ export കലർന്നത് ആകാം)
    if "line_number" in df and df["line_number"].notna().any():
        live = df[~drop & df["line_number"].notna()]
        key_dup = live.duplicated(["invoice_id", "line_number"], keep="first")
        for i in live.index[key_dup]:
            r = df.loc[i]
            _issue(res, r, "WARNING", ds, "Duplicate key", "line_number",
                   f"{r['invoice_id']} / {r['line_number']}",
                   "Same Invoice + Line number with different values")

    # 7. Business rule checks
    live = ~drop
    for i in df.index[live & (df["quantity"] < 0)]:
        _issue(res, df.loc[i], "INFO", ds, "Return / credit note", "quantity",
               df.loc[i, "quantity"], "Negative quantity reduces sales")
    for i in df.index[live & (df["quantity"] == 0)]:
        _issue(res, df.loc[i], "WARNING", ds, "Zero quantity", "quantity", 0, "")
    for i in df.index[live & (df["line_amount"] == 0) & (df["quantity"] != 0)]:
        _issue(res, df.loc[i], "WARNING", ds, "Zero amount", "line_amount", 0,
               "Free / promotional item?")
    if "unit_price" in df:
        expected = df["quantity"] * df["unit_price"]
        diff = (df["line_amount"] - expected).abs()
        mism = live & df["unit_price"].notna() & (expected.abs() > 0) & \
            (diff > expected.abs() * AMOUNT_TOLERANCE + 0.01)
        for i in df.index[mism]:
            _issue(res, df.loc[i], "WARNING", ds, "Amount mismatch", "line_amount",
                   round(df.loc[i, "line_amount"], 2),
                   f"Qty x Price = {expected[i]:,.2f} (difference > {AMOUNT_TOLERANCE:.0%})")

    clean = df[~drop].copy()
    for c, fill in [("item_name", "(blank)"), ("customer_name", None), ("warehouse", "(blank)"),
                    ("site", "(blank)")]:
        if c not in clean:
            clean[c] = fill
    # Customer name ഒഴിഞ്ഞതാണെങ്കിൽ അതേ account-ന്റെ മറ്റു വരികളിലെ പേര് / account തന്നെ
    names = clean.dropna(subset=["customer_name"]).groupby("customer_account")["customer_name"] \
        .agg(lambda s: s.mode().iat[0])
    clean["customer_name"] = clean["customer_name"].fillna(clean["customer_account"].map(names)) \
        .fillna(clean["customer_account"])
    names = clean[clean["item_name"] != "(blank)"].groupby("item_number")["item_name"] \
        .agg(lambda s: s.mode().iat[0])
    clean["item_name"] = clean["item_number"].map(names).fillna(clean["item_name"])
    for c in ["site", "warehouse"]:
        clean[c] = clean[c].fillna("(blank)")

    res.clean = clean.reset_index(drop=True)
    res.rows_out = len(clean)
    return res


# ---------------------------------------------------------------------------
# Inventory validation
# ---------------------------------------------------------------------------
QTY_INV = ["physical_inventory", "physical_reserved", "available_physical", "on_order", "unit_cost"]


def validate_inventory(df: pd.DataFrame) -> ValidationResult:
    res = ValidationResult(clean=df, rows_in=len(df))
    df = df.copy()
    ds = "Inventory"
    drop = pd.Series(False, index=df.index)

    for c in ["item_number", "item_name", "site", "warehouse"]:
        if c in df:
            df[c] = _to_text(df[c])
        else:
            df[c] = None

    dup = df.duplicated("_row_signature", keep="first")
    first_row = df.drop_duplicates("_row_signature").set_index("_row_signature")
    for i in df.index[dup]:
        r = df.loc[i]
        orig = first_row.loc[r["_row_signature"]]
        _issue(res, r, "ERROR", ds, "Duplicate record", "item_number", r["item_number"],
               f"Same as {orig['_source_file']} row {int(orig['_source_row'])}")
    drop |= dup

    for c in QTY_INV:
        if c in df:
            raw = df[c].copy()
            df[c], bad = to_number(df[c])
            for i in df.index[bad & ~drop]:
                _issue(res, df.loc[i], "ERROR", ds, "Invalid number", c, raw[i],
                       "Numeric value expected")
            drop |= bad

    for c in ["item_number", "warehouse"]:
        miss = df[c].isna() & ~drop
        for i in df.index[miss]:
            _issue(res, df.loc[i], "ERROR", ds, "Missing value", c, "", f"{DISPLAY_NAMES[c]} is blank")
        drop |= miss

    # Available physical ഇല്ലെങ്കിൽ Physical inventory − Physical reserved
    if "available_physical" not in df:
        df["available_physical"] = df["physical_inventory"] - df.get("physical_reserved", 0).fillna(0)
    if "physical_inventory" not in df:
        df["physical_inventory"] = df["available_physical"] + df.get("physical_reserved", 0).fillna(0)
    for c in ["physical_reserved", "on_order"]:
        if c not in df:
            df[c] = 0.0
    if "unit_cost" not in df:
        df["unit_cost"] = np.nan

    miss_qty = df["available_physical"].isna() & df["physical_inventory"].isna() & ~drop
    for i in df.index[miss_qty]:
        _issue(res, df.loc[i], "ERROR", ds, "Missing value", "available_physical", "",
               "No quantity in row")
    drop |= miss_qty
    part = (df["available_physical"].isna() | df["physical_inventory"].isna()) & ~drop
    for i in df.index[part]:
        _issue(res, df.loc[i], "WARNING", ds, "Missing value", "available_physical", "",
               "Blank quantity treated as 0")
    for c in ["physical_inventory", "physical_reserved", "available_physical", "on_order"]:
        df[c] = df[c].fillna(0.0)

    live = ~drop
    for i in df.index[live & (df["available_physical"] < 0)]:
        _issue(res, df.loc[i], "WARNING", ds, "Negative stock", "available_physical",
               df.loc[i, "available_physical"], "Check negative inventory postings")
    miss_name = live & df["item_name"].isna()
    for i in df.index[miss_name]:
        _issue(res, df.loc[i], "WARNING", ds, "Missing value", "item_name", "", "Product name is blank")

    clean = df[~drop].copy()
    clean["site"] = clean["site"].fillna("(blank)")
    clean["stock_value"] = clean["physical_inventory"] * clean["unit_cost"]

    # ഒരേ Item + Site + Warehouse-ന് പല വരികൾ (Batch / Location / Serial dimensions) → ആകെ
    keys = ["item_number", "site", "warehouse"]
    multi = clean.duplicated(keys, keep=False)
    if multi.any():
        n_keys = clean[multi].drop_duplicates(keys).shape[0]
        _issue(res, None, "INFO", ds, "Rows aggregated", "warehouse", "",
               f"{int(multi.sum())} rows for {n_keys} item+warehouse combinations were summed "
               "(batch / location / serial level export)", "Included")
    agg = clean.groupby(keys, as_index=False, dropna=False).agg(
        item_name=("item_name", lambda s: s.dropna().iat[0] if s.notna().any() else None),
        physical_inventory=("physical_inventory", "sum"),
        physical_reserved=("physical_reserved", "sum"),
        available_physical=("available_physical", "sum"),
        on_order=("on_order", "sum"),
        stock_value=("stock_value", lambda s: s.sum(min_count=1)),
    )
    res.clean = agg
    res.rows_out = len(clean)
    return res


def cross_check(sales: pd.DataFrame, inventory: pd.DataFrame) -> list[dict]:
    """Sales-ൽ ഉള്ള, പക്ഷേ On-hand export-ൽ ഇല്ലാത്ത items (ഒരു item-ന് ഒരു INFO)."""
    issues: list[dict] = []
    tmp = ValidationResult(clean=sales)
    missing = sorted(set(sales["item_number"]) - set(inventory["item_number"]))
    for item in missing:
        _issue(tmp, None, "INFO", "Cross-check", "Item not in on-hand export", "item_number", item,
               "Sold item has no stock record (stock = 0 or not exported)", "Included")
    issues.extend(tmp.issues)
    return issues


def summarise(issues: pd.DataFrame) -> pd.DataFrame:
    """Check അനുസരിച്ച് എണ്ണം — Validation sheet-ന്റെ മുകളിലെ പട്ടിക."""
    if issues.empty:
        return pd.DataFrame(columns=["Dataset", "Check", "Severity", "Count", "Action"])
    s = issues.groupby(["Dataset", "Check", "Severity", "Action"], as_index=False).size()
    s = s.rename(columns={"size": "Count"})
    s["_o"] = s["Severity"].map(SEVERITY_ORDER)
    return s.sort_values(["_o", "Dataset", "Count"], ascending=[True, True, False]) \
        .drop(columns="_o")[["Dataset", "Check", "Severity", "Count", "Action"]].reset_index(drop=True)
