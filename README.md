# 📦 Excel Indent Automation System

Python, **openpyxl** എന്നിവ ഉപയോഗിച്ച് കടയിലെ / ഗോഡൗണിലെ ഓരോ ഉൽപ്പന്നത്തിനും
**എത്ര സ്റ്റോക്ക് ഓർഡർ (Indent) ചെയ്യണം** എന്ന് സ്വയം കണക്കാക്കി, Excel formulas,
Dashboard, Summary എന്നിവയോടുകൂടിയ ഒരു പ്രൊഫഷണൽ Excel റിപ്പോർട്ട് ഉണ്ടാക്കുന്ന സംവിധാനം.

> 📊 **പുതിയത്:** D365 F&O Sales & Stock Reporting Automation — വിവരങ്ങൾക്ക് [D365_REPORTING_README.md](D365_REPORTING_README.md) കാണുക.

---

## 🧮 കണക്ക് എങ്ങനെ? (Calculation Logic)

| കോളം | അർത്ഥം | Formula |
|---|---|---|
| **Product Name** | ഉൽപ്പന്നത്തിന്റെ പേര് | ഇൻപുട്ട് |
| **Average Daily Sales** | ഒരു ദിവസം ശരാശരി വിൽക്കുന്ന അളവ് | ഇൻപുട്ട് |
| **Current Stock** | ഇപ്പോൾ കയ്യിലുള്ള സ്റ്റോക്ക് | ഇൻപുട്ട് |
| **Target Stock Days** | എത്ര ദിവസത്തേക്കുള്ള സ്റ്റോക്ക് വേണം (default **15**) | `=Settings!$B$4` |
| **Required Stock** | ആവശ്യമായ മൊത്തം സ്റ്റോക്ക് | `=C5*E5` |
| **Suggested Indent** | ഓർഡർ ചെയ്യേണ്ട അളവ് | `=MAX(0,F5-D5)` |
| **Stock Cover (Days)** | ഇപ്പോഴത്തെ സ്റ്റോക്ക് എത്ര ദിവസം തികയും | `=IF(C5>0,D5/C5,"-")` |
| **Status** | OK / ORDER / URGENT | `=IF(G5<=0,"OK",IF(AND(C5>0,H5<E5/2),"URGENT","ORDER"))` |

**ഉദാഹരണം:** Rice — ദിവസം 40 വിൽക്കുന്നു, കയ്യിൽ 350 ഉണ്ട്, 15 ദിവസത്തേക്ക് വേണം.

```
Required Stock   = 40 × 15          = 600
Suggested Indent = MAX(0, 600 − 350) = 250   → 250 എണ്ണം ഓർഡർ ചെയ്യണം
```

`MAX(0, …)` ഉപയോഗിക്കുന്നത് എന്തിന്? സ്റ്റോക്ക് ആവശ്യത്തിലും കൂടുതലുണ്ടെങ്കിൽ
(ഉദാ: Coconut Oil — 375 വേണം, 500 ഉണ്ട്) ഉത്തരം −125 ആകും. നെഗറ്റീവ് ഓർഡർ
അർത്ഥശൂന്യമായതിനാൽ അത് **0** ആയി കാണിക്കുന്നു.

**Status നിയമങ്ങൾ:**
- 🟢 **OK** — ഓർഡർ ആവശ്യമില്ല (Indent = 0)
- 🟡 **ORDER** — ഓർഡർ ചെയ്യണം
- 🔴 **URGENT** — ഓർഡർ വേണം, കൂടാതെ സ്റ്റോക്ക് Target Days-ന്റെ പകുതി ദിവസം പോലും തികയില്ല

---

## 📁 ഫയലുകൾ

```
excel-indent-automation/
├── indent_automation.py          # പ്രധാന പ്രോഗ്രാം
├── sample_data/
│   └── products_sample.xlsx      # 10 ഉൽപ്പന്നങ്ങളുടെ sample ഇൻപുട്ട്
├── tests/
│   └── test_calculations.py      # കണക്കുകളുടെ tests (32 എണ്ണം)
├── output/                       # ഉണ്ടാക്കുന്ന റിപ്പോർട്ടുകൾ ഇവിടെ (git-ൽ ഇല്ല)
├── requirements.txt
└── README.md
```

---

## 🚀 ഉപയോഗിക്കുന്ന വിധം — ഘട്ടം ഘട്ടമായി

### ഘട്ടം 1: Python, openpyxl ഇൻസ്റ്റാൾ ചെയ്യുക
Python 3.9 അല്ലെങ്കിൽ അതിനു ശേഷമുള്ള പതിപ്പ് വേണം.
```bash
pip install -r requirements.txt
```

### ഘട്ടം 2: Sample ഡാറ്റ ഉപയോഗിച്ച് പരീക്ഷിക്കുക
```bash
python indent_automation.py
```
ഇൻപുട്ട് ഫയൽ നൽകിയില്ലെങ്കിൽ `sample_data/products_sample.xlsx` ഉപയോഗിക്കും
(ആ ഫയൽ ഇല്ലെങ്കിൽ ആദ്യം ഉണ്ടാക്കും). റിപ്പോർട്ട് `output/indent_report_<തീയതി_സമയം>.xlsx`
എന്ന പേരിൽ സേവ് ആകും.

Sample ഫയൽ മാത്രം ഉണ്ടാക്കാൻ:
```bash
python indent_automation.py --create-sample
```

### ഘട്ടം 3: നിങ്ങളുടെ സ്വന്തം ഡാറ്റ തയ്യാറാക്കുക
ഒരു Excel ഫയലിന്റെ ആദ്യ sheet-ൽ താഴെ പറയുന്ന headings വേണം:

| Product Name | Average Daily Sales | Current Stock | Target Stock Days *(optional)* |
|---|---|---|---|
| Rice (Matta) 5kg | 40 | 350 | |
| Sugar 1kg | 30 | 120 | 20 |

- `Item`, `Daily Sales`, `Stock`, `Target Days` തുടങ്ങിയ സമാന പേരുകളും സ്വീകരിക്കും.
- **Target Stock Days** ഒഴിച്ചിട്ടാൽ default ആയ 15 (അല്ലെങ്കിൽ `--target-days` മൂല്യം) എടുക്കും.
- ഒഴിഞ്ഞ വരികൾ ഒഴിവാക്കും. നെഗറ്റീവ് സംഖ്യകളോ അക്ഷരങ്ങളോ ഉണ്ടെങ്കിൽ വരി നമ്പർ സഹിതം പിശക് കാണിക്കും.

#### 'Sale Qty' (മൊത്തം വിൽപ്പന) മാത്രമുള്ള ഫയലുകൾ
ചില ഫയലുകളിൽ ദിവസ ശരാശരിക്ക് പകരം ഒരു കാലയളവിലെ **മൊത്തം വിൽപ്പന** (`Sale Qty`)
ആയിരിക്കും. അങ്ങനെയെങ്കിൽ ആ വിൽപ്പന എത്ര ദിവസത്തേതാണെന്ന് `--sales-days` ഉപയോഗിച്ച് നൽകുക:

```bash
python indent_automation.py -i ZCF_Indent.xlsx -s 210 -d 20   # 7 മാസം = 210 ദിവസം
```
Average Daily Sales = Sale Qty ÷ 210. `Code`, `Ctgry` പോലുള്ള മറ്റ് കോളങ്ങൾ
അവഗണിക്കും. താഴെയുള്ള "Stock Value" പോലുള്ള total വരികളും ഒഴിവാക്കും.
`--sales-days` നൽകാൻ മറന്നാൽ പ്രോഗ്രാം അത് ചോദിച്ച് പിശക് കാണിക്കും. തെറ്റായ
കണക്ക് ഉണ്ടാക്കില്ല.

#### നേരത്തെ ഇട്ട Indent-മായി താരതമ്യം (Comparison)
ഇൻപുട്ട് ഫയലിൽ **`Indent`** എന്ന കോളം ഉണ്ടെങ്കിൽ (`Existing Indent`, `Planned Indent`,
`Indent Qty` എന്നീ പേരുകളും സ്വീകരിക്കും), റിപ്പോർട്ടിൽ ഈ 3 കോളങ്ങൾ സ്വയം ചേരും:

| കോളം | Formula | അർത്ഥം |
|---|---|---|
| **Existing Indent** | ഇൻപുട്ട് | ഫയലിൽ നേരത്തെ ഇട്ട Indent |
| **Difference (Calc − Existing)** | `=IF(J5="","-",G5-J5)` | + ആണെങ്കിൽ കുറവ്, − ആണെങ്കിൽ അധികം |
| **Remark** | `=IF(J5="","-",IF(ABS(K5)<0.5,"MATCH",IF(K5>0,"INCREASE","REDUCE")))` | 🟢 MATCH / 🔴 INCREASE / 🟠 REDUCE |

Summary sheet-ൽ "Comparison" എന്ന ഭാഗത്ത് മൊത്തം Existing Indent, Excess Qty (കുറയ്ക്കാവുന്നത്),
Shortfall Qty (കൂട്ടേണ്ടത്), REDUCE / INCREASE / MATCH ഉൽപ്പന്നങ്ങളുടെ എണ്ണം എന്നിവ കാണാം.
Dashboard-ലെ രണ്ടാമത്തെ chart "Calculated vs Existing Indent" ആയി മാറും.

⚠️ Current Stock ആയി എടുക്കുന്നത് `Stock` കോളം മാത്രമാണ്, `Total Stock` (Stock + Indent) അല്ല.

### ഘട്ടം 4: റിപ്പോർട്ട് ഉണ്ടാക്കുക
```bash
python indent_automation.py -i my_stock.xlsx
python indent_automation.py -i my_stock.xlsx --target-days 20 -o reports/june.xlsx
```

| Option | അർത്ഥം |
|---|---|
| `-i`, `--input` | ഇൻപുട്ട് Excel ഫയൽ |
| `-o`, `--output` | ഔട്ട്പുട്ട് ഫയലിന്റെ പേര് |
| `-d`, `--target-days` | Target Stock Days (default 15) |
| `-s`, `--sales-days` | ഇൻപുട്ടിലെ `Sale Qty` എത്ര ദിവസത്തെ വിൽപ്പനയാണ് |
| `--create-sample` | Sample ഇൻപുട്ട് മാത്രം ഉണ്ടാക്കുക |

### ഘട്ടം 5: Excel-ൽ റിപ്പോർട്ട് തുറക്കുക
റിപ്പോർട്ടിൽ 4 sheets ഉണ്ട്:

1. **Dashboard** — KPI കാർഡുകൾ (Total Products, Total Indent, Products to Order,
   Urgent Products), *Current vs Required Stock* bar chart, *Suggested Indent* chart.
   ഉൽപ്പന്നങ്ങൾ 15-ൽ കൂടുതലാണെങ്കിൽ charts-ൽ Indent ഏറ്റവും കൂടിയ **Top 15** മാത്രം
   (LARGE/INDEX/MATCH formulas — ഡാറ്റ മാറിയാൽ ഇവയും മാറും).
2. **Indent** — ഓരോ ഉൽപ്പന്നത്തിന്റെയും മുഴുവൻ കണക്കും **live Excel formulas** ആയി.
   Status-ന് നിറം (പച്ച/മഞ്ഞ/ചുവപ്പ്), Indent-ന് data bars, filter, freeze panes, TOTAL വരി.
3. **Summary** — മൊത്തം സ്റ്റോക്ക്, മൊത്തം Indent, Status അനുസരിച്ചുള്ള എണ്ണവും അളവും,
   ഏറ്റവും കൂടുതൽ Indent വേണ്ട ഉൽപ്പന്നം, pie chart.
4. **Settings** — Target Stock Days (മഞ്ഞ സെൽ `B4`) ഇവിടെ മാറ്റാം.

💡 **നീല അക്ഷരങ്ങൾ = ഇൻപുട്ട്, കറുപ്പ് = formula.** Excel-ൽ തന്നെ Current Stock
അല്ലെങ്കിൽ `Settings!B4` മാറ്റിയാൽ Required Stock, Indent, Summary, Dashboard
എല്ലാം സ്വയം പുതുക്കും — Python വീണ്ടും ഓടിക്കേണ്ടതില്ല.

---

## 🔒 ഒറിജിനൽ ഫയലുകൾ ഒരിക്കലും Overwrite ചെയ്യില്ല

| സുരക്ഷാ നടപടി | വിശദീകരണം |
|---|---|
| ഇൻപുട്ട് read-only | ഇൻപുട്ട് ഫയൽ `read_only=True` ആയി മാത്രം തുറക്കുന്നു; ഒരിക്കലും save ചെയ്യുന്നില്ല |
| പുതിയ പേര് | ഔട്ട്പുട്ട് പേര് നിലവിലുണ്ടെങ്കിൽ `report_1.xlsx`, `report_2.xlsx` … എന്ന് പുതിയ ഫയൽ |
| Exclusive create | ഫയൽ `"xb"` mode-ൽ എഴുതുന്നു — ഫയൽ ഉണ്ടെങ്കിൽ എഴുത്ത് പരാജയപ്പെടും, overwrite സാധ്യമല്ല |
| Input = Output തടയൽ | ഔട്ട്പുട്ട് പാത ഇൻപുട്ടിന് തുല്യമെങ്കിൽ പിശക് കാണിച്ച് നിർത്തും |
| Sample സംരക്ഷണം | `products_sample.xlsx` നിലവിലുണ്ടെങ്കിൽ അതിൽ മാറ്റം വരുത്തില്ല |

---

## ⚙️ പ്രോഗ്രാം ഉള്ളിൽ എന്ത് ചെയ്യുന്നു? (Step-by-step)

പ്രോഗ്രാം ഓടുമ്പോൾ terminal-ൽ ഈ 4 ഘട്ടങ്ങൾ മലയാളത്തിൽ കാണിക്കും:

1. **ഇൻപുട്ട് തയ്യാറാക്കൽ** (`create_sample_input`) — ഇൻപുട്ട് നൽകിയില്ലെങ്കിൽ sample ഫയൽ ഉപയോഗിക്കുന്നു.
2. **ഡാറ്റ വായിക്കൽ** (`read_products`) — ആദ്യ 10 വരികളിൽ header കണ്ടെത്തി,
   ഓരോ വരിയും `Product` object ആക്കുന്നു; തെറ്റായ ഡാറ്റ പരിശോധിക്കുന്നു.
3. **കണക്കുകൂട്ടൽ** (`calculate_row`) — Python-ൽ Required Stock, Indent, Cover,
   Status കണക്കാക്കി terminal-ൽ പട്ടികയായി കാണിക്കുന്നു.
4. **Excel നിർമ്മാണം** (`build_report`) — Indent sheet-ൽ formulas എഴുതുന്നു,
   തുടർന്ന് Summary, Settings, Dashboard (charts സഹിതം) ഉണ്ടാക്കി,
   `save_new_workbook` വഴി പുതിയ ഫയലായി മാത്രം സേവ് ചെയ്യുന്നു.

Excel തുറക്കുമ്പോൾ എല്ലാ formulas-ഉം വീണ്ടും കണക്കാക്കാൻ `fullCalcOnLoad` സജ്ജമാക്കിയിട്ടുണ്ട്.

---

## 🧪 Tests ഓടിക്കുക

```bash
python -m unittest discover -s tests -v
```

| Test വിഭാഗം | എന്ത് പരിശോധിക്കുന്നു |
|---|---|
| `TestPureCalculations` | Required Stock, `MAX(0, …)`, 0 സ്റ്റോക്ക്, 0 sales, Status നിയമങ്ങൾ, 10 sample ഉൽപ്പന്നങ്ങളുടെ കൃത്യ ഫലം (മൊത്തം Indent = 1262.5) |
| `TestFileSafety` | Overwrite ഇല്ല, ഇൻപുട്ട് ഫയലിന്റെ SHA-256 മാറുന്നില്ല, input = output തടയൽ |
| `TestInputReading` | Header aliases, optional Target Days, നെഗറ്റീവ് / header ഇല്ലാത്ത ഫയലുകൾ നിരസിക്കൽ |
| `TestWorkbookFormulas` | Sheets, ശരിയായ formulas, charts |
| `TestComparison`, `TestComparisonRecalculated` | Existing Indent വായന, Difference/Remark, Summary comparison കണക്കുകൾ (LibreOffice recalc) |
| `TestRecalculatedValues` | LibreOffice ഉപയോഗിച്ച് formulas കണക്കാക്കി Python ഫലവുമായി ഒത്തുനോക്കുന്നു (LibreOffice ഇല്ലെങ്കിൽ skip) |

---

## 📊 Sample ഡാറ്റയുടെ ഫലം (Target = 15 ദിവസം)

| Product | Avg Sales | Stock | Required | Indent | Status |
|---|---:|---:|---:|---:|---|
| Rice (Matta) 5kg | 40 | 350 | 600 | 250 | 🟡 ORDER |
| Coconut Oil 1L | 25 | 500 | 375 | 0 | 🟢 OK |
| Sugar 1kg | 30 | 120 | 450 | 330 | 🔴 URGENT |
| Tea Powder 250g | 18 | 300 | 270 | 0 | 🟢 OK |
| Wheat Flour (Atta) 5kg | 22 | 90 | 330 | 240 | 🔴 URGENT |
| Toor Dal 1kg | 15 | 225 | 225 | 0 | 🟢 OK |
| Milk Powder 500g | 12.5 | 120 | 187.5 | 67.5 | 🟡 ORDER |
| Salt 1kg | 20 | 450 | 300 | 0 | 🟢 OK |
| Bath Soap 100g | 35 | 300 | 525 | 225 | 🟡 ORDER |
| Detergent Powder 1kg | 10 | 0 | 150 | 150 | 🔴 URGENT |
| **TOTAL** | | | **3412.5** | **1262.5** | |
