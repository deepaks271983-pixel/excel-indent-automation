"""
D365 Export Excel ഫയലുകൾ വായിക്കൽ.

സുരക്ഷ: ഫയലുകൾ pandas/openpyxl വഴി read-only ആയി മാത്രം തുറക്കുന്നു. വായിക്കുന്നതിന്
മുമ്പും ശേഷവും SHA-256 എടുത്ത് ഒറിജിനൽ ഫയലിൽ മാറ്റം വന്നിട്ടില്ലെന്ന് ഉറപ്പാക്കുന്നു.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import pandas as pd

from .config import (
    HEADER_SCAN_ROWS,
    INVENTORY_COLUMNS,
    INVENTORY_QTY_ANY,
    INVENTORY_REQUIRED,
    SALES_AMOUNT_ANY,
    SALES_COLUMNS,
    SALES_REQUIRED,
    DISPLAY_NAMES,
)

SUPPORTED_EXT = {".xlsx", ".xlsm", ".xls"}


class D365InputError(ValueError):
    """ഇൻപുട്ട് ഫയലിൽ പരിഹരിക്കേണ്ട പ്രശ്നം (കോളം ഇല്ല, header ഇല്ല...)."""


@dataclass
class SourceFile:
    """വായിച്ച ഓരോ ഫയലിന്റെയും വിവരം — Report Info sheet-ൽ കാണിക്കാൻ."""
    path: Path
    kind: str                      # "Sales" / "Inventory"
    sheet: str
    header_row: int                # Excel row number (1-based)
    rows_read: int
    sha256: str
    mapped_columns: dict[str, str] = field(default_factory=dict)   # canonical -> original
    ignored_columns: list[str] = field(default_factory=list)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm(text) -> str:
    """'Item Number ' / 'ItemNumber' / 'item_number' → 'item number' / 'itemnumber'."""
    s = str(text).strip().lower().replace("_", " ").replace("\n", " ")
    return re.sub(r"\s+", " ", s)


def _build_lookup(columns: dict[str, list[str]]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for canon, aliases in columns.items():
        for a in [canon.replace("_", " ")] + aliases:
            lookup.setdefault(_norm(a), canon)
            lookup.setdefault(_norm(a).replace(" ", ""), canon)
    return lookup


def map_columns(headers: list, columns: dict[str, list[str]]) -> tuple[dict[str, str], list[str]]:
    """Header list → {canonical: original header}. ആദ്യം കാണുന്ന പൊരുത്തം മാത്രം എടുക്കും."""
    lookup = _build_lookup(columns)
    mapped: dict[str, str] = {}
    ignored: list[str] = []
    for h in headers:
        if h is None or (isinstance(h, float) and pd.isna(h)) or str(h).strip() == "":
            continue
        key = _norm(h)
        canon = lookup.get(key) or lookup.get(key.replace(" ", ""))
        if canon and canon not in mapped:
            mapped[canon] = h
        else:
            ignored.append(str(h))
    return mapped, ignored


def _find_header_row(raw: pd.DataFrame, columns: dict[str, list[str]], required: list[str]) -> int:
    """ആദ്യ HEADER_SCAN_ROWS വരികളിൽ നിർബന്ധ കോളങ്ങൾ ഏറ്റവും കൂടുതൽ ഉള്ള വരി കണ്ടെത്തുന്നു.
    (D365 export-ന് മുകളിൽ title / filter വരികൾ ഉണ്ടാകാം.)"""
    best_row, best_hits = -1, 0
    for i in range(min(HEADER_SCAN_ROWS, len(raw))):
        mapped, _ = map_columns(list(raw.iloc[i].values), columns)
        hits = sum(1 for r in required if r in mapped)
        if hits > best_hits:
            best_row, best_hits = i, hits
    if best_hits < max(2, len(required) // 2):
        raise D365InputError("Header വരി കണ്ടെത്താനായില്ല — " +
                             ", ".join(DISPLAY_NAMES[r] for r in required) +
                             " പോലുള്ള കോളങ്ങൾ ആദ്യ വരികളിൽ ഉണ്ടെന്ന് ഉറപ്പാക്കുക.")
    return best_row


def _read(path: Path, kind: str, columns: dict[str, list[str]], required: list[str],
          any_of: list[str], sheet: Optional[str] = None) -> tuple[pd.DataFrame, SourceFile]:
    path = Path(path)
    if not path.is_file():
        raise D365InputError(f"ഫയൽ കണ്ടെത്താനായില്ല: {path}")
    if path.suffix.lower() not in SUPPORTED_EXT:
        raise D365InputError(f"Excel ഫയൽ മാത്രം (.xlsx/.xls): {path.name}")

    digest_before = sha256_of(path)
    with pd.ExcelFile(path) as xl:              # read-only access
        sheet_name = sheet if sheet is not None else xl.sheet_names[0]
        if sheet_name not in xl.sheet_names:
            raise D365InputError(f"'{sheet_name}' എന്ന sheet {path.name}-ൽ ഇല്ല. "
                                 f"ലഭ്യമായവ: {', '.join(xl.sheet_names)}")
        raw = xl.parse(sheet_name, header=None, dtype=object)

    hdr = _find_header_row(raw, columns, required)
    mapped, ignored = map_columns(list(raw.iloc[hdr].values), columns)
    missing = [r for r in required if r not in mapped]
    if any_of and not any(c in mapped for c in any_of):
        missing.append(" / ".join(DISPLAY_NAMES[c] for c in any_of))
    if missing:
        raise D365InputError(f"{path.name}: നിർബന്ധ കോളങ്ങൾ ഇല്ല — " +
                             ", ".join(DISPLAY_NAMES.get(m, m) for m in missing))

    body = raw.iloc[hdr + 1:].copy()
    body.columns = list(raw.iloc[hdr].values)
    df = pd.DataFrame({canon: body[orig].values for canon, orig in mapped.items()})
    # മുഴുവൻ ഒറിജിനൽ വരിയുടെയും 'signature' — Batch / Location പോലുള്ള map ചെയ്യാത്ത
    # കോളങ്ങൾ കൂടി ഉൾപ്പെടുത്തി കൃത്യമായ duplicate കണ്ടെത്താൻ.
    df["_row_signature"] = ["\x1f".join("" if _is_blank(v) else str(v).strip() for v in row)
                            for row in body.itertuples(index=False)]
    # Excel വരി നമ്പർ (validation റിപ്പോർട്ടിൽ ഉപയോക്താവിന് കണ്ടെത്താൻ)
    df.insert(0, "_source_row", [hdr + 2 + i for i in range(len(df))])
    df.insert(0, "_source_file", path.name)
    # പൂർണ്ണമായും ഒഴിഞ്ഞ വരികൾ ഒഴിവാക്കുന്നു
    data_cols = [c for c in df.columns if not c.startswith("_")]
    df = df[~df[data_cols].map(_is_blank).all(axis=1)].reset_index(drop=True)

    if sha256_of(path) != digest_before:     # ഒരിക്കലും സംഭവിക്കരുത്
        raise RuntimeError(f"സുരക്ഷാ പിശക്: {path.name} വായിക്കുമ്പോൾ മാറി!")

    info = SourceFile(path=path, kind=kind, sheet=str(sheet_name), header_row=hdr + 1,
                      rows_read=len(df), sha256=digest_before,
                      mapped_columns={k: str(v) for k, v in mapped.items()},
                      ignored_columns=ignored)
    return df, info


def _is_blank(v) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and pd.isna(v):
        return True
    return isinstance(v, str) and v.strip() == ""


def read_sales(paths: list[Path], sheet: Optional[str] = None) -> tuple[pd.DataFrame, list[SourceFile]]:
    """ഒന്നോ അതിലധികമോ Sales export ഫയലുകൾ (ഉദാ: മാസം തോറും) ഒന്നിച്ച് ചേർക്കുന്നു."""
    frames, infos = [], []
    for p in paths:
        df, info = _read(p, "Sales", SALES_COLUMNS, SALES_REQUIRED, SALES_AMOUNT_ANY, sheet)
        frames.append(df)
        infos.append(info)
    return pd.concat(frames, ignore_index=True, sort=False), infos


def read_inventory(path: Path, sheet: Optional[str] = None) -> tuple[pd.DataFrame, SourceFile]:
    return _read(path, "Inventory", INVENTORY_COLUMNS, INVENTORY_REQUIRED, INVENTORY_QTY_ANY, sheet)
