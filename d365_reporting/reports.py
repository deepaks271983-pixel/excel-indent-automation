"""
എല്ലാ റിപ്പോർട്ട് കണക്കുകളും (Pandas).

ഓരോ function-ഉം ഒരു DataFrame തിരികെ നൽകുന്നു — excel_writer ഇവ Excel sheets ആക്കും.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import LOW_STOCK_COVER_DAYS


@dataclass
class ReportBundle:
    kpis: dict
    item_sales: pd.DataFrame
    top_items: pd.DataFrame
    customer_sales: pd.DataFrame
    warehouse_stock: pd.DataFrame
    stock_detail: pd.DataFrame
    weekly: pd.DataFrame
    monthly: pd.DataFrame
    top_by: str = "amount"
    extra: dict = field(default_factory=dict)


def _share(values: pd.Series) -> pd.Series:
    total = values.sum()
    return values / total if total else values * 0.0


def item_wise_sales(sales: pd.DataFrame) -> pd.DataFrame:
    """Item-wise Sales Report — Sales Amount അനുസരിച്ച് വലുതിൽ നിന്ന് ചെറുതിലേക്ക്."""
    g = sales.groupby("item_number", as_index=False).agg(
        item_name=("item_name", "first"),
        quantity=("quantity", "sum"),
        sales_amount=("line_amount", "sum"),
        invoices=("invoice_id", "nunique"),
        customers=("customer_account", "nunique"),
        first_sale=("invoice_date", "min"),
        last_sale=("invoice_date", "max"),
    )
    g["avg_price"] = np.where(g["quantity"] != 0, g["sales_amount"] / g["quantity"].replace(0, np.nan), 0)
    g["share"] = _share(g["sales_amount"])
    g = g.sort_values(["sales_amount", "quantity", "item_number"], ascending=[False, False, True])
    g["rank"] = range(1, len(g) + 1)
    return g.reset_index(drop=True)


def top_n_items(item_sales: pd.DataFrame, n: int = 10, by: str = "amount") -> pd.DataFrame:
    """Top N selling items. by = 'amount' (Sales Amount) അല്ലെങ്കിൽ 'quantity'."""
    col = "sales_amount" if by == "amount" else "quantity"
    other = "quantity" if by == "amount" else "sales_amount"
    t = item_sales.sort_values([col, other, "item_number"], ascending=[False, False, True]).head(n).copy()
    t["rank"] = range(1, len(t) + 1)
    t["share"] = t["sales_amount"] / item_sales["sales_amount"].sum() if item_sales["sales_amount"].sum() else 0
    return t.reset_index(drop=True)


def customer_wise_sales(sales: pd.DataFrame) -> pd.DataFrame:
    g = sales.groupby("customer_account", as_index=False).agg(
        customer_name=("customer_name", "first"),
        invoices=("invoice_id", "nunique"),
        items=("item_number", "nunique"),
        quantity=("quantity", "sum"),
        sales_amount=("line_amount", "sum"),
        last_invoice=("invoice_date", "max"),
    )
    g["avg_invoice"] = np.where(g["invoices"] > 0, g["sales_amount"] / g["invoices"], 0)
    g["share"] = _share(g["sales_amount"])
    g = g.sort_values(["sales_amount", "customer_account"], ascending=[False, True])
    g["rank"] = range(1, len(g) + 1)
    return g.reset_index(drop=True)


def _period_days(sales: pd.DataFrame) -> int:
    if sales.empty:
        return 0
    return int((sales["invoice_date"].max() - sales["invoice_date"].min()).days) + 1


def stock_detail(inventory: pd.DataFrame, sales: pd.DataFrame) -> pd.DataFrame:
    """Item × Warehouse — Available stock, ആ warehouse-ൽ നിന്നുള്ള വിൽപ്പന, Stock cover."""
    days = max(_period_days(sales), 1)
    sold = sales.groupby(["item_number", "warehouse"], as_index=False)["quantity"].sum() \
        .rename(columns={"quantity": "sold_qty"})
    d = inventory.merge(sold, on=["item_number", "warehouse"], how="left")
    d["sold_qty"] = d["sold_qty"].fillna(0.0)
    names = sales.groupby("item_number")["item_name"].first()
    d["item_name"] = d["item_name"].fillna(d["item_number"].map(names)).fillna("(blank)")
    d["avg_daily_sales"] = d["sold_qty"].clip(lower=0) / days
    d["cover_days"] = np.where(d["avg_daily_sales"] > 0,
                               d["available_physical"] / d["avg_daily_sales"].replace(0, np.nan), np.nan)
    d["status"] = np.select(
        [d["available_physical"] <= 0,
         d["cover_days"].notna() & (d["cover_days"] < LOW_STOCK_COVER_DAYS),
         (d["sold_qty"] <= 0) & (d["available_physical"] > 0)],
        ["OUT OF STOCK", "LOW", "NO SALES"], default="OK")
    return d.sort_values(["site", "warehouse", "item_number"]).reset_index(drop=True)


def warehouse_wise_stock(detail: pd.DataFrame) -> pd.DataFrame:
    g = detail.groupby(["site", "warehouse"], as_index=False).agg(
        items=("item_number", "nunique"),
        physical_inventory=("physical_inventory", "sum"),
        physical_reserved=("physical_reserved", "sum"),
        available_physical=("available_physical", "sum"),
        on_order=("on_order", "sum"),
        stock_value=("stock_value", lambda s: s.sum(min_count=1)),
        sold_qty=("sold_qty", "sum"),
        out_of_stock=("status", lambda s: int((s == "OUT OF STOCK").sum())),
        low_stock=("status", lambda s: int((s == "LOW").sum())),
    )
    g["share"] = _share(g["available_physical"].clip(lower=0))
    return g.sort_values(["site", "warehouse"]).reset_index(drop=True)


def _period_summary(sales: pd.DataFrame, key: pd.Series, label_name: str) -> pd.DataFrame:
    s = sales.assign(_k=key)
    g = s.groupby("_k", as_index=False).agg(
        invoices=("invoice_id", "nunique"),
        customers=("customer_account", "nunique"),
        items=("item_number", "nunique"),
        quantity=("quantity", "sum"),
        sales_amount=("line_amount", "sum"),
    ).rename(columns={"_k": label_name}).sort_values(label_name)
    g["avg_invoice"] = np.where(g["invoices"] > 0, g["sales_amount"] / g["invoices"], 0)
    return g.reset_index(drop=True)


def weekly_summary(sales: pd.DataFrame) -> pd.DataFrame:
    """ISO week (തിങ്കൾ മുതൽ ഞായർ വരെ). വിൽപ്പന ഇല്ലാത്ത ആഴ്ചകളും 0 ആയി കാണിക്കുന്നു."""
    start = sales["invoice_date"] - pd.to_timedelta(sales["invoice_date"].dt.weekday, unit="D")
    g = _period_summary(sales, start, "week_start")
    if not g.empty:
        full = pd.DataFrame({"week_start": pd.date_range(g["week_start"].min(),
                                                         g["week_start"].max(), freq="7D")})
        g = full.merge(g, on="week_start", how="left").fillna(0)
    iso = g["week_start"].dt.isocalendar()
    g.insert(0, "week", iso["year"].astype(str) + "-W" + iso["week"].astype(int).map("{:02d}".format))
    g.insert(2, "week_end", g["week_start"] + pd.Timedelta(days=6))
    return g


def monthly_summary(sales: pd.DataFrame) -> pd.DataFrame:
    month = sales["invoice_date"].dt.to_period("M").dt.to_timestamp()
    g = _period_summary(sales, month, "month_start")
    if not g.empty:
        full = pd.DataFrame({"month_start": pd.date_range(g["month_start"].min(),
                                                          g["month_start"].max(), freq="MS")})
        g = full.merge(g, on="month_start", how="left").fillna(0)
    g.insert(0, "month", g["month_start"].dt.strftime("%b-%Y"))
    return g


def build_reports(sales: pd.DataFrame, inventory: pd.DataFrame, top_n: int = 10,
                  top_by: str = "amount") -> ReportBundle:
    items = item_wise_sales(sales)
    detail = stock_detail(inventory, sales)
    wh = warehouse_wise_stock(detail)
    kpis = {
        "total_sales": float(sales["line_amount"].sum()),
        "total_qty": float(sales["quantity"].sum()),
        "invoices": int(sales["invoice_id"].nunique()),
        "customers": int(sales["customer_account"].nunique()),
        "items_sold": int(sales["item_number"].nunique()),
        "warehouses": int(len(wh)),
        "available_stock": float(detail["available_physical"].sum()),
        "out_of_stock": int((detail["status"] == "OUT OF STOCK").sum()),
        "low_stock": int((detail["status"] == "LOW").sum()),
        "period_from": sales["invoice_date"].min(),
        "period_to": sales["invoice_date"].max(),
        "period_days": _period_days(sales),
        "returns_qty": float(sales.loc[sales["quantity"] < 0, "quantity"].sum()),
    }
    return ReportBundle(
        kpis=kpis, item_sales=items, top_items=top_n_items(items, top_n, top_by),
        customer_sales=customer_wise_sales(sales), warehouse_stock=wh, stock_detail=detail,
        weekly=weekly_summary(sales), monthly=monthly_summary(sales), top_by=top_by,
    )
