"""
This is where we read the item managers' Excel master price lists (company_files/price_lists).

Every workbook is laid out a little differently, so we do not fix the cell positions. Instead:
1. find the header row by looking for the known column names (COLUMN_SYNONYMS)
2. read each data row under it, and carry the supplier down through merged cells
3. keep the file, sheet and row number with every record, so each reason can be traced back

Nothing is changed in the source files. Anything odd is written into issues.
"""
import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

import openpyxl

from .safety import check_file, clean_text, looks_like_injection

# the names people use for each column in the header row
COLUMN_SYNONYMS = {
    "date": ("date", "eff. date", "eff date", "effective", "effective date", "valid from"),
    "supplier": ("supplier", "supplier name", "vendor", "vendor name"),
    "currency": ("cur", "ccy", "curr", "currency", "crcy"),
    "per": ("per", "uom qty", "price unit", "price per"),
    "price": ("price", "unit price", "new price", "after", "net price"),
    "old_price": ("old price", "before"),
    "change": ("%", "chg %", "chg", "change"),
    "remark": ("why", "reason (supplier)", "supplier remarks", "remarks", "reason", "remark"),
    "received": ("date rec'd", "recv", "received", "date received"),
    "origin": ("local/os", "origin"),
}
NO_REPLY_FILLS = {"00FFF2CC", "FFFFF2CC", "FFFFFF00", "00FFFF00"}   # yellow rows mean the supplier has not replied
YEAR_SEPARATOR = re.compile(r"^-{2,}\s*\d{4}\s*-{2,}$")
CURRENCY_IN_TEXT = re.compile(r"^\s*([A-Z]{3})\s*([0-9.,]+)\s*$")
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


@dataclass
class PriceListRow:
    material: str
    supplier_raw: str
    effective: dt.date | None
    currency: str
    per: Decimal | None
    price: Decimal | None
    remark: str
    received: str
    no_reply: bool
    file: str
    sheet: str
    row: int
    issues: list[str] = field(default_factory=list)
    supplier_id: str | None = None   # filled in by suppliers.match
    supplier_name: str | None = None

    @property
    def source(self):
        return f"{self.file} / {self.sheet} / row {self.row}"


@dataclass
class PriceListFile:
    material: str | None
    title: str
    file: str
    sheet: str
    rows: list[PriceListRow]
    issues: list[str] = field(default_factory=list)


# ---------- helpers ----------
def parse_date(value):
    """Read a date typed in any of the formats we found. Return None when it cannot be read"""
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    s = str(value).strip()
    # dd/mm/yyyy
    m = re.match(r"^(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})$", s)
    if m:
        d, mo, y = (int(x) for x in m.groups())
        y = y + 2000 if y < 100 else y
        return dt.date(y, mo, d)
    # dd-Mon-yy
    m = re.match(r"^(\d{1,2})-([A-Za-z]{3})-(\d{2,4})$", s)
    if m:
        d, mon, y = m.groups()
        y = int(y) + 2000 if len(y) == 2 else int(y)
        return dt.date(y, MONTHS[mon.lower()], int(d))
    # yyyy-mm-dd
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return dt.date(*(int(x) for x in m.groups()))
    return None


def parse_decimal(value):
    """Return the number and the currency when it is typed inside the same cell"""
    if value is None or value == "":
        return None, None
    if isinstance(value, bool):
        return None, None
    if isinstance(value, (int, float)):
        return Decimal(str(value)), None
    s = str(value).strip()
    cur = None
    m = CURRENCY_IN_TEXT.match(s)
    if m:
        cur, s = m.group(1), m.group(2)
    s = s.replace(" ", "")
    if "," in s and "." not in s:
        s = s.replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        return Decimal(s), cur
    except InvalidOperation:
        return None, cur


def _norm_header(value):
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _find_header(ws, max_scan:int = 15):
    """Find the header row and the column number of each field"""
    for r in range(1, min(ws.max_row, max_scan) + 1):
        found = {}
        for c in range(1, ws.max_column + 1):
            name = _norm_header(ws.cell(r, c).value)
            for key, names in COLUMN_SYNONYMS.items():
                if name in names and key not in found:
                    found[key] = c
        if {"date", "supplier", "price"} <= found.keys():
            return r, found
    return None


def _merged_top_left(ws):
    """For every merged cell, the top left cell that holds the value"""
    out = {}
    for rng in ws.merged_cells.ranges:
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                out[(r, c)] = (rng.min_row, rng.min_col)
    return out


def _find_material(ws, header_row:int, filename:str):
    """The material number above the header row, or in the file name"""
    for r in range(1, header_row):
        for c in range(1, ws.max_column + 1):
            v = ws.cell(r, c).value
            if isinstance(v, (int, float)) and 100000 <= v < 1000000:
                return str(int(v))
            if isinstance(v, str):
                m = re.search(r"\b(1\d{5})\b", v)
                if m:
                    return m.group(1)
    m = re.search(r"_(\d{6})_", filename)
    return m.group(1) if m else None


def _is_no_reply(ws, r:int, cols:dict):
    """True when the row is coloured yellow"""
    for c in cols.values():
        cell = ws.cell(r, c)
        if cell.fill is not None and cell.fill.fill_type and cell.fill.fgColor is not None:
            if str(cell.fill.fgColor.rgb).upper() in NO_REPLY_FILLS:
                return True
    return False


# ---------- main reader ----------
def read_price_list(path:Path):
    """Read every sheet of one price list workbook"""
    check_file(path, allowed={".xlsx"})
    # formulas are read as text and never run
    wb = openpyxl.load_workbook(path, data_only=False)
    cached = openpyxl.load_workbook(path, data_only=True)
    out = []
    for ws in wb.worksheets:
        found = _find_header(ws)
        if not found:
            continue
        header_row, cols = found
        material = _find_material(ws, header_row, path.name)
        title = clean_text(ws.cell(1, 1).value)
        merged = _merged_top_left(ws)
        wsv = cached[ws.title]
        file_issues = []
        # hidden sheets are read too, but flagged
        if ws.sheet_state != "visible":
            file_issues.append(f"sheet '{ws.title}' is hidden in Excel")
        if material is None:
            file_issues.append("material number not found in the sheet or file name")
        rows = []
        last_supplier = ""
        for r in range(header_row + 1, ws.max_row + 1):

            def raw(key, _r=r):
                """Value of one field in this row, read from the top left cell when merged"""
                c = cols.get(key)
                if c is None:
                    return None
                rr, cc = merged.get((_r, c), (_r, c))
                return ws.cell(rr, cc).value

            def val(key, _r=r):
                """Same as raw, but a formula gives the value Excel saved for it"""
                c = cols.get(key)
                if c is None:
                    return None
                rr, cc = merged.get((_r, c), (_r, c))
                v = ws.cell(rr, cc).value
                if isinstance(v, str) and v.startswith("="):
                    cv = wsv.cell(rr, cc).value
                    return v if cv is None else cv   # Excel never saved a value, so keep the formula text
                return v

            values = [ws.cell(r, c).value for c in cols.values()]
            if all(v is None or str(v).strip() == "" for v in values):
                continue
            first = str(ws.cell(r, 1).value or "").strip()
            if YEAR_SEPARATOR.match(first):
                continue
            issues = []
            date_raw = val("date")
            effective = parse_date(date_raw)
            supplier = clean_text(raw("supplier"))
            if supplier:
                last_supplier = supplier
            elif effective is not None:
                supplier = last_supplier
                issues.append("supplier carried down from the row above")
            if effective is None and not supplier:
                continue   # notes, totals or decoration
            if effective is None:
                issues.append(f"date not readable: {clean_text(date_raw)!r}")
            for key in ("price", "remark", "per"):
                rv = raw(key)
                if isinstance(rv, str) and rv.startswith("="):
                    issues.append(f"{key} cell holds a formula; cached value used, formula not run")
            price, cur_in_price = parse_decimal(val("price"))
            currency = clean_text(val("currency")).upper()
            if cur_in_price and currency and cur_in_price != currency:
                issues.append(f"price written as {cur_in_price} but currency column says {currency}")
            if cur_in_price and not currency:
                currency = cur_in_price
            if cur_in_price:
                issues.append(f"price typed as text ('{clean_text(val('price'))}')")
            if val("price") not in (None, "") and price is None:
                issues.append(f"price not readable: {clean_text(val('price'))!r}")
            per_raw = val("per")
            per, _ = parse_decimal(per_raw)
            if per_raw is not None and per is None:
                issues.append(f"price unit written as '{clean_text(per_raw)}', read as 1")
                per = Decimal(1)
            remark = clean_text(val("remark"))
            if looks_like_injection(remark):
                issues.append("remark contains text that looks like an instruction; treated as data only")
            received = val("received")
            rec_date = parse_date(received)
            rows.append(PriceListRow(
                material=material or "",
                supplier_raw=supplier,
                effective=effective,
                currency=currency,
                per=per,
                price=price,
                remark=remark,
                received=rec_date.isoformat() if rec_date else clean_text(received),
                no_reply=_is_no_reply(ws, r, cols),
                file=path.name,
                sheet=ws.title,
                row=r,
                issues=issues,
            ))
        out.append(PriceListFile(material, title, path.name, ws.title, rows, file_issues))
    return out


def read_all_price_lists(folder:Path):
    """Read every price list workbook in the folder"""
    files, problems = [], []
    for path in sorted(folder.glob("*.xlsx")):
        if path.name.startswith("~$"):
            continue
        try:
            files.extend(read_price_list(path))
        except Exception as err:   # a broken file must not stop the others
            problems.append(f"{path.name}: could not be read ({err.__class__.__name__}: {err})")
    return files, problems
