# 📊 D365 Reporting Automation

**Microsoft Dynamics 365 Finance & Operations**-ൽ നിന്ന് Export ചെയ്ത Excel ഫയലുകൾ മാത്രം
ഉപയോഗിച്ച് Sales, Stock റിപ്പോർട്ടുകളും Dashboard-ഉം ഉള്ള ഒരു പ്രൊഫഷണൽ Excel ഫയൽ
സ്വയം ഉണ്ടാക്കുന്ന Python പ്രോജക്റ്റ് (**Pandas** + **OpenPyXL**).

> 🔒 D365-ലേക്ക് നേരിട്ട് connect ചെയ്യുന്നില്ല (API / OData / database ഒന്നുമില്ല).
> ഒറിജിനൽ D365 export ഫയലുകളിൽ ഒരു മാറ്റവും വരുത്തുന്നില്ല.

---

## 1. പ്രോജക്റ്റ് എന്താണ് ചെയ്യുന്നത്?

```
 D365 F&O                      Python (ഈ പ്രോജക്റ്റ്)                         ഔട്ട്പുട്ട്
┌──────────────┐   Export   ┌──────────┐  ┌────────────┐  ┌─────────┐  ┌──────────────┐
│Invoice lines │──to Excel─▶│ loader   │─▶│ validation │─▶│ reports │─▶│ excel_writer │─▶ Report.xlsx
│On-hand list  │            │(read-only)│  │(missing/dup)│ │ (Pandas)│  │ (OpenPyXL)   │   (10 sheets)
└──────────────┘            └──────────┘  └────────────┘  └─────────┘  └──────────────┘
```

| # | ആവശ്യം | എവിടെ ലഭിക്കും |
|---|---|---|
| 1 | D365 Excel ഫയലുകൾ വായിക്കുക | `loader.py` — header സ്വയം കണ്ടെത്തുന്നു, പല ഫയലുകൾ ഒന്നിച്ച് ചേർക്കാം |
| 2 | Item-wise Sales Report | **Item Sales** sheet |
| 3 | Customer-wise Sales Report | **Customer Sales** sheet |
| 4 | Warehouse-wise Stock Report | **Warehouse Stock** + **Stock Detail** sheets |
| 5 | മൊത്തം Quantity, Sales Amount | ഓരോ sheet-ലെയും TOTAL വരി + Dashboard KPI |
| 6 | Top 10 selling items | **Top Items** sheet (Amount / Quantity അനുസരിച്ച്) |
| 7 | Weekly, Monthly summaries | **Weekly Summary**, **Monthly Summary** (growth % സഹിതം) |
| 8 | പ്രൊഫഷണൽ Excel | നിറങ്ങൾ, Excel Tables, filters, freeze panes, number formats, print setup |
| 9 | Charts, Dashboard | **Dashboard** — 8 KPI cards + 6 charts |
| 10 | Missing, Duplicate പരിശോധന | **Data Validation** sheet — Excel വരി നമ്പർ സഹിതം |

---

## 2. D365-ൽ നിന്ന് ഫയലുകൾ Export ചെയ്യുന്ന വിധം

### (a) Sales — Invoice lines
**Accounts receivable › Inquiries and reports › Invoices › Invoice journal** → *Lines* →
**Open in Microsoft Office › Export to Excel** (അല്ലെങ്കിൽ Data management-ൽ
`Sales invoice lines V2` entity export).

| നിർബന്ധ കോളങ്ങൾ | ഐച്ഛിക (optional) കോളങ്ങൾ |
|---|---|
| Invoice date, Invoice, Customer account, Item number, Quantity, **Net amount അല്ലെങ്കിൽ Unit price** | Customer name, Product name, Site, Warehouse, Line number, Sales order, Unit, Currency |

### (b) Stock — On-hand list
**Inventory management › Inquiries and reports › On-hand list** → *Dimensions*-ൽ
**Site, Warehouse** തിരഞ്ഞെടുക്കുക → **Export to Excel**.

| നിർബന്ധം | ഐച്ഛികം |
|---|---|
| Item number, Warehouse, **Available physical അല്ലെങ്കിൽ Physical inventory** | Product name, Site, Physical reserved, Ordered in total, Cost price |

💡 കോളം പേരുകൾ കൃത്യമായി ഒന്നാകണമെന്നില്ല — `ItemNumber`, `Item Id`, `InvoicedQuantity`,
`LineAmount`, `InventLocationId` പോലുള്ള entity പേരുകളും സ്വീകരിക്കും (`config.py`-ൽ പട്ടിക).
ഫയലിന്റെ മുകളിൽ title / company വരികൾ ഉണ്ടെങ്കിലും ആദ്യ 15 വരികളിൽ header സ്വയം കണ്ടെത്തും.
Batch / Location level export ആണെങ്കിൽ Item + Warehouse അനുസരിച്ച് കൂട്ടി (sum) കാണിക്കും.

---

## 3. ഇൻസ്റ്റാൾ ചെയ്ത് ഓടിക്കുന്ന വിധം

```bash
pip install -r requirements.txt          # pandas, openpyxl

# (1) Sample D365 data ഉപയോഗിച്ച് പരീക്ഷിക്കാൻ
python d365_report.py

# (2) നിങ്ങളുടെ export ഫയലുകൾ ഉപയോഗിച്ച്
python d365_report.py -s Invoice_lines.xlsx -i OnHand.xlsx

# (3) മാസം തോറുമുള്ള പല sales ഫയലുകൾ + Top 20 by quantity + തീയതി filter
python d365_report.py -s Jan.xlsx Feb.xlsx Mar.xlsx -i OnHand.xlsx \
       --top 20 --top-by quantity --from 2026-01-01 --to 2026-03-31 \
       -o output/Q1_Report.xlsx
```

| Option | അർത്ഥം |
|---|---|
| `-s`, `--sales` | Sales invoice lines export (ഒന്നിൽ കൂടുതൽ നൽകാം) |
| `-i`, `--inventory` | On-hand inventory export |
| `-o`, `--output` | ഔട്ട്പുട്ട് ഫയൽ (default: `output/D365_Sales_Stock_Report_<തീയതി_സമയം>.xlsx`) |
| `--top` | Top എത്ര items (default 10) |
| `--top-by` | `amount` (Sales Amount, default) അല്ലെങ്കിൽ `quantity` |
| `--from`, `--to` | തീയതി പരിധി (YYYY-MM-DD) |
| `--low-days` | Stock cover ഇത്ര ദിവസത്തിൽ കുറവാണെങ്കിൽ **LOW** (default 7) |
| `--monthfirst` | text തീയതികൾ MM-DD-YYYY ആണെങ്കിൽ (default DD-MM-YYYY) |
| `--sales-sheet`, `--inventory-sheet` | ആദ്യ sheet അല്ലെങ്കിൽ sheet പേര് |
| `--create-sample` | Sample export ഫയലുകൾ മാത്രം ഉണ്ടാക്കുക |

പ്രോഗ്രാം ഓടുമ്പോൾ 6 ഘട്ടങ്ങൾ മലയാളത്തിൽ കാണിക്കും:
**വായന → പരിശോധന → കണക്ക് → Excel നിർമ്മാണം → സേവ് → ഒറിജിനൽ ഫയൽ മാറിയില്ലെന്ന് SHA-256 ഉറപ്പ്.**

---

## 4. ഔട്ട്പുട്ട് Excel — 10 Sheets

| Sheet | ഉള്ളടക്കം |
|---|---|
| **Dashboard** | KPI cards: Total Sales Amount, Total Quantity, Invoices, Customers, Items Sold, Available Stock, Out/Low Stock, Rows Excluded. Charts: Top 10 Items, Monthly Trend (Sales + Invoices), Weekly Sales, Top Customers pie, Stock by Warehouse, Data Quality Issues |
| **Item Sales** | Rank, Item, Quantity, Sales Amount, % Share, Avg Unit Price, Invoices, Customers, First/Last sale |
| **Top Items** | Top 10 + "% of Total Sales" + bar chart |
| **Customer Sales** | Rank, Account, Name, Invoices, Items, Qty, Amount, % Share, Avg Invoice Value, Last invoice |
| **Warehouse Stock** | Site/Warehouse തിരിച്ച് Physical, Reserved, Available, On order, Stock Value, Sold Qty, Out-of-stock / Low items + chart |
| **Stock Detail** | Item × Warehouse: Available, Sold Qty, Avg Daily Sales, Stock Cover (Days), **Status** (🔴 OUT OF STOCK · 🟡 LOW · ⚪ NO SALES · 🟢 OK) |
| **Weekly Summary** | ISO week (തിങ്കൾ–ഞായർ), Invoices, Customers, Qty, Amount, **WoW Growth %** + line chart |
| **Monthly Summary** | മാസം തോറും, **MoM Growth %** + chart |
| **Data Validation** | Row reconciliation (വായിച്ചത് / ഒഴിവാക്കിയത് / ഉപയോഗിച്ചത്), Check-wise summary, ഓരോ പ്രശ്നവും വരി നമ്പർ സഹിതം |
| **Report Info** | Source ഫയലുകൾ, header row, map ചെയ്ത കോളങ്ങൾ, **SHA-256** |

💡 TOTAL വരികൾ (`SUBTOTAL` — filter ചെയ്താൽ കാണുന്ന വരികളുടെ ആകെ മാത്രം), % Share,
Avg Price, Growth %, Dashboard KPIs എല്ലാം **live Excel formulas** ആണ്.

---

## 5. Data Validation നിയമങ്ങൾ

| Check | Severity | എന്ത് ചെയ്യും |
|---|---|---|
| **Duplicate record** — മുഴുവൻ വരിയും ഒന്നുതന്നെ (ഒരേ ഫയലിലോ പല ഫയലുകളിലോ) | 🔴 ERROR | ആദ്യത്തേത് മാത്രം എടുക്കും; ബാക്കി ഒഴിവാക്കും ("Same as row 42") |
| **Missing value** — Invoice date, Invoice, Customer account, Item number, Quantity, Amount | 🔴 ERROR | ഒഴിവാക്കും |
| **Invalid number** (ഉദാ: `12 pcs`), **Invalid date** (ഉദാ: `31-02-2026`) | 🔴 ERROR | ഒഴിവാക്കും |
| Missing Customer name / Product name / Warehouse | 🟡 WARNING | ഉൾപ്പെടുത്തും (മറ്റു വരികളിൽ നിന്ന് പേര് എടുക്കും) |
| Net amount ഒഴിഞ്ഞത് | 🟡 WARNING | Quantity × Unit price കൊണ്ട് കണക്കാക്കും |
| **Duplicate key** — ഒരേ Invoice + Line number, വേറെ മൂല്യങ്ങൾ | 🟡 WARNING | ഉൾപ്പെടുത്തും, പരിശോധിക്കണം |
| Amount mismatch (Qty × Price-ൽ നിന്ന് 5%-ൽ കൂടുതൽ വ്യത്യാസം) | 🟡 WARNING | ഉൾപ്പെടുത്തും |
| Zero quantity / Zero amount, Negative stock | 🟡 WARNING | ഉൾപ്പെടുത്തും |
| Return / Credit note (നെഗറ്റീവ് Quantity) | 🔵 INFO | ഉൾപ്പെടുത്തും — sales-ൽ നിന്ന് കുറയ്ക്കും |
| Batch-level stock വരികൾ കൂട്ടി | 🔵 INFO | Item + Warehouse അനുസരിച്ച് sum |
| വിറ്റ item On-hand export-ൽ ഇല്ല | 🔵 INFO | അറിയിപ്പ് മാത്രം |

---

## 6. കണക്കുകൾ (Calculation logic)

| കണക്ക് | Formula |
|---|---|
| Sales Amount | `Σ Net amount` (returns നെഗറ്റീവ് ആയി കുറയും) |
| % Share | Item Amount ÷ മൊത്തം Amount |
| Avg Unit Price | Sales Amount ÷ Quantity |
| Avg Invoice Value | Sales Amount ÷ Invoices എണ്ണം |
| Growth % | (ഈ കാലയളവ് ÷ മുൻ കാലയളവ്) − 1 |
| Avg Daily Sales | Warehouse-ൽ നിന്ന് വിറ്റ Qty ÷ കാലയളവിലെ ദിവസങ്ങൾ |
| Stock Cover (Days) | Available physical ÷ Avg Daily Sales |
| Status | Available ≤ 0 → OUT OF STOCK · Cover < 7 → LOW · വിൽപ്പന ഇല്ല → NO SALES · അല്ലെങ്കിൽ OK |
| Stock Value | Physical inventory × Cost price |

---

## 7. സുരക്ഷ — ഒറിജിനൽ ഫയലുകൾ സംരക്ഷിക്കുന്നു

| നടപടി | വിശദീകരണം |
|---|---|
| Read-only വായന | `pd.ExcelFile` വഴി വായിക്കുക മാത്രം; ഇൻപുട്ട് ഫയൽ ഒരിക്കലും save ചെയ്യുന്നില്ല |
| SHA-256 പരിശോധന | വായിക്കുന്നതിന് മുമ്പും ശേഷവും, റിപ്പോർട്ട് സേവ് ചെയ്ത ശേഷവും hash ഒത്തുനോക്കുന്നു |
| Input = Output തടയൽ | ഔട്ട്പുട്ട് പാത ഇൻപുട്ട് ഫയലിന്റേതാണെങ്കിൽ പിശക് |
| Overwrite ഇല്ല | പേര് നിലവിലുണ്ടെങ്കിൽ `_1`, `_2` ചേർക്കും; `"xb"` (exclusive create) mode |
| D365 connection ഇല്ല | Network / API / credentials ഒന്നും ഉപയോഗിക്കുന്നില്ല |

---

## 8. ഫയൽ ഘടന

```
d365_report.py                    # പ്രോഗ്രാം തുടങ്ങാൻ
d365_reporting/
├── config.py                     # D365 കോളം aliases, സ്ഥിര മൂല്യങ്ങൾ
├── loader.py                     # Excel വായന, header കണ്ടെത്തൽ, SHA-256
├── validation.py                 # Missing / Duplicate / Invalid പരിശോധന
├── reports.py                    # Item, Customer, Warehouse, Top N, Weekly, Monthly (Pandas)
├── excel_writer.py               # Sheets, formatting, charts, dashboard (OpenPyXL)
├── sample_data.py                # Sample D365 exports (മനഃപൂർവ്വം പിശകുകൾ സഹിതം)
└── cli.py                        # Command-line options
sample_data/
├── d365_sales_invoice_lines_sample.xlsx   # 1,863 invoice lines (ജനു–ജൂൺ 2026)
└── d365_onhand_inventory_sample.xlsx      # 4 warehouses, 108 വരികൾ
tests/test_d365_reporting.py      # 23 tests
```

## 9. Tests

```bash
python -m unittest discover -s tests -v
```
Loader (header, aliases, read-only), Validation (duplicates പല ഫയലുകളിലും, missing, invalid,
returns, batch aggregation), Reports (totals, Top N, weekly/monthly reconcile, stock status),
End-to-end (10 sheets, 6 charts, overwrite ഇല്ല, LibreOffice ഉപയോഗിച്ച് formulas
കണക്കാക്കി Pandas ഫലവുമായി ഒത്തുനോക്കൽ).

## 10. Sample data ഫലം

| അളവ് | മൂല്യം |
|---|---|
| Sales lines വായിച്ചത് / ഒഴിവാക്കിയത് / ഉപയോഗിച്ചത് | 1,863 / 11 / 1,852 |
| Total Sales Amount | ₹ 84,85,453.88 |
| Total Quantity | 34,889 |
| Invoices / Customers / Items | 655 / 18 / 25 |
| #1 Item | Sugar 50kg — ₹ 11,61,279.50 |
| Out of stock / Low stock (item-warehouse) | 4 / 2 |
