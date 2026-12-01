"""
D365 F&O export-കളിലെ കോളം പേരുകൾ (aliases) — ഒരേ ഡാറ്റയ്ക്ക് form / entity /
language അനുസരിച്ച് പല പേരുകൾ വരാം. എല്ലാം ഒരു 'canonical' പേരിലേക്ക് മാറ്റുന്നു.
"""

from __future__ import annotations

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
SAMPLE_DIR = BASE_DIR / "sample_data"
DEFAULT_SALES_SAMPLE = SAMPLE_DIR / "d365_sales_invoice_lines_sample.xlsx"
DEFAULT_INVENTORY_SAMPLE = SAMPLE_DIR / "d365_onhand_inventory_sample.xlsx"
DEFAULT_OUTPUT_DIR = BASE_DIR / "output"

DEFAULT_TOP_N = 10
LOW_STOCK_COVER_DAYS = 7      # ഇതിൽ കുറവ് ദിവസത്തേക്കുള്ള സ്റ്റോക്ക് മാത്രം → LOW
HEADER_SCAN_ROWS = 15         # header കണ്ടെത്താൻ നോക്കുന്ന ആദ്യ വരികളുടെ എണ്ണം
AMOUNT_TOLERANCE = 0.05       # Qty × Price vs Amount വ്യത്യാസം: 5% വരെ ശരി (discount)

# ---------------------------------------------------------------------------
# Sales invoice lines (Accounts receivable > Inquiries > Invoice journal lines,
# "All sales orders" lines, SalesInvoiceV2Lines entity മുതലായവ)
# ---------------------------------------------------------------------------
SALES_COLUMNS: dict[str, list[str]] = {
    "invoice_date": ["invoice date", "date", "invoicedate", "posting date", "document date"],
    "invoice_id": ["invoice", "invoice number", "invoice id", "invoicenumber", "invoiceid"],
    "sales_order": ["sales order", "salesorder", "sales order number", "salesordernumber", "order"],
    "line_number": ["line number", "linenumber", "line num", "linenum", "line no"],
    "customer_account": ["customer account", "invoice account", "customeraccount",
                         "invoicecustomeraccountnumber", "customer", "account"],
    "customer_name": ["customer name", "name", "customername", "invoicing name"],
    "item_number": ["item number", "itemnumber", "item id", "itemid", "item", "product number",
                    "productnumber"],
    "item_name": ["product name", "item name", "productname", "itemname", "text",
                  "description", "product description"],
    "site": ["site", "inventsiteid", "site id", "productionsiteid"],
    "warehouse": ["warehouse", "inventlocationid", "warehouse id", "shippingwarehouseid"],
    "quantity": ["quantity", "invoiced quantity", "qty", "invoicedquantity", "sales quantity",
                 "salesquantity"],
    "unit": ["unit", "sales unit", "salesunitsymbol", "unit symbol"],
    "unit_price": ["unit price", "price", "salesprice", "sales price", "unitprice"],
    "line_amount": ["net amount", "line amount", "amount", "lineamount", "netamount",
                    "line net amount", "linenetamount", "amount in transaction currency"],
    "currency": ["currency", "currencycode", "currency code"],
}
SALES_REQUIRED = ["invoice_date", "invoice_id", "customer_account", "item_number", "quantity"]
# line_amount ഇല്ലെങ്കിൽ unit_price × quantity ഉപയോഗിക്കും — ഇവയിൽ ഒന്ന് നിർബന്ധം
SALES_AMOUNT_ANY = ["line_amount", "unit_price"]

# ---------------------------------------------------------------------------
# On-hand inventory (Inventory management > Inquiries > On-hand list,
# InventWarehouseOnHandV2 entity മുതലായവ)
# ---------------------------------------------------------------------------
INVENTORY_COLUMNS: dict[str, list[str]] = {
    "item_number": ["item number", "itemnumber", "item id", "itemid", "item", "product number"],
    "item_name": ["product name", "item name", "productname", "itemname", "search name"],
    "site": ["site", "inventsiteid", "site id"],
    "warehouse": ["warehouse", "inventlocationid", "warehouse id"],
    "physical_inventory": ["physical inventory", "physicalinventory", "physical on-hand",
                           "on-hand", "onhand", "on hand"],
    "physical_reserved": ["physical reserved", "physicalreserved", "reserved physical",
                          "reservedphysical"],
    "available_physical": ["available physical", "availablephysical", "available",
                           "available on-hand", "availableonhand"],
    "on_order": ["ordered in total", "orderedintotal", "on order", "onorder", "ordered"],
    "unit_cost": ["cost price", "unit cost", "costprice", "unitcost", "cost"],
}
INVENTORY_REQUIRED = ["item_number", "warehouse"]
INVENTORY_QTY_ANY = ["available_physical", "physical_inventory"]

DISPLAY_NAMES = {
    "invoice_date": "Invoice date", "invoice_id": "Invoice", "sales_order": "Sales order",
    "line_number": "Line number", "customer_account": "Customer account",
    "customer_name": "Customer name", "item_number": "Item number", "item_name": "Product name",
    "site": "Site", "warehouse": "Warehouse", "quantity": "Quantity", "unit": "Unit",
    "unit_price": "Unit price", "line_amount": "Net amount", "currency": "Currency",
    "physical_inventory": "Physical inventory", "physical_reserved": "Physical reserved",
    "available_physical": "Available physical", "on_order": "Ordered in total",
    "unit_cost": "Cost price",
}
