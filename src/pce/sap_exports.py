"""
This is where we read the SAP downloads (EXPORT screen) into clean python records.

The files are report downloads, so they are messy:
1. cp1252 text, separated by ';' (SE16 tables are separated by tab)
2. title lines and a page header repeated on every page
3. subtotal lines that start with '*' or '**'
4. 18 digit material numbers and 10 digit vendor numbers
5. comma decimals, '.' thousand separators and a minus sign at the end
6. dd.mm.yyyy dates (SE16 uses yyyymmdd), 31.12.9999 means no end date

Nothing here talks to the legacy database. We only read files.
"""

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .safety import check_file

BOM_FILE = "SAP_EXPORT_BOM.csv"
COSTED_BOM_FILE = "SAP_EXPORT_COSTED_BOM.csv"
PRICE_FILE = "SAP_EXPORT_PRICE_CONDITIONS.csv"
MARA_FILE = "SE16_MARA.txt"
LFA1_FILE = "SE16_LFA1.txt"
TCURR_FILE = "SE16_TCURR.txt"

OPEN_END = dt.date(9999, 12, 31)


# ---------- helpers ----------
def sap_number(text:str):
    """Turn a SAP number into a Decimal. An empty cell is 0"""
    clean = (text or "").strip()
    if not clean:
        return Decimal(0)
    # SAP puts the minus sign at the end
    negative = clean.endswith("-")
    if negative:
        clean = clean[:-1]
    clean = clean.replace(".", "").replace(",", ".")
    try:
        value = Decimal(clean)
    except InvalidOperation as err:
        raise ValueError(f"not a SAP number: {text!r}") from err
    return -value if negative else value


def sap_date(text:str):
    """Read a SAP date, either dd.mm.yyyy or yyyymmdd"""
    clean = (text or "").strip()
    if len(clean) == 8 and clean.isdigit():
        return dt.date(int(clean[:4]), int(clean[4:6]), int(clean[6:]))
    day, month, year = clean.split(".")
    return dt.date(int(year), int(month), int(day))


def short_id(text:str):
    """Remove the leading zeros SAP adds to material and vendor numbers"""
    clean = (text or "").strip()
    return clean.lstrip("0") or "0"


def _read_lines(path:Path):
    check_file(path, allowed={".csv", ".txt"})
    raw = path.read_bytes()
    try:
        text = raw.decode("cp1252")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
    return text.splitlines()


def _data_rows(path:Path, header_first:str):
    """
    Return (line number, fields) for the real data lines only.
    Titles, page headers, dashed lines, blank lines and subtotal lines are skipped.
    """
    out = []
    for no, line in enumerate(_read_lines(path), start=1):
        fields = line.split(";")
        first = fields[0].strip()
        if not first or first.startswith("*") or first.startswith("-"):
            continue
        if first == header_first:
            continue
        # title and page header lines do not start with a number
        if not first[0].isdigit():
            continue
        out.append((no, [f.strip() for f in fields]))
    return out


# ---------- records ----------
@dataclass(frozen=True)
class BomLine:
    product: str
    product_desc: str
    item_no: str
    component: str
    component_desc: str
    qty: Decimal
    uom: str
    source: str   # file name and line number


@dataclass(frozen=True)
class CostedLine:
    product: str
    product_desc: str
    item_no: str
    component: str
    component_desc: str
    qty: Decimal
    uom: str
    unit_cost: Decimal
    value: Decimal
    currency: str
    source: str


@dataclass(frozen=True)
class PriceCondition:
    vendor: str
    vendor_name: str
    material: str
    material_desc: str
    price: Decimal
    currency: str
    per: Decimal
    uom: str
    valid_from: dt.date
    valid_to: dt.date
    source: str

    @property
    def unit_price(self):
        return self.price / self.per


@dataclass(frozen=True)
class Vendor:
    vendor: str
    name: str
    country: str
    city: str
    currency: str


@dataclass(frozen=True)
class Material:
    material: str
    mtype: str
    group: str
    desc: str
    uom: str


@dataclass(frozen=True)
class FxRate:
    from_cur: str
    to_cur: str
    valid_from: dt.date
    rate: Decimal   # MYR for 1 unit of from_cur


# ---------- readers ----------
def read_bom(folder:Path):
    path = folder / BOM_FILE
    rows = []
    for no, f in _data_rows(path, "Product"):
        rows.append(BomLine(short_id(f[0]), f[1], f[2], short_id(f[3]), f[4],
                            sap_number(f[5]), f[6], f"{BOM_FILE}:{no}"))
    return rows


def read_costed_bom(folder:Path):
    """Return the lines, the material cost subtotal of each product and the costing date"""
    path = folder / COSTED_BOM_FILE
    lines = _read_lines(path)
    costing_date = None
    for line in lines[:5]:
        if "Costing date:" in line:
            costing_date = sap_date(line.split("Costing date:")[1].split(";")[0])
    rows = []
    for no, f in _data_rows(path, "Product"):
        rows.append(CostedLine(short_id(f[0]), f[1], f[2], short_id(f[3]), f[4],
                               sap_number(f[5]), f[6], sap_number(f[7]), sap_number(f[8]),
                               f[9], f"{COSTED_BOM_FILE}:{no}"))
    totals = {}
    for line in lines:
        f = line.split(";")
        if f[0].strip() == "*" and len(f) > 8 and "Material cost" in line:
            label = next(x for x in f if "Material cost" in x)
            product = short_id(label.split("Material cost")[1].strip(" :"))
            totals[product] = sap_number(f[8])
    return rows, totals, costing_date


def read_price_conditions(folder:Path):
    path = folder / PRICE_FILE
    rows = []
    for no, f in _data_rows(path, "Vendor"):
        rows.append(PriceCondition(short_id(f[0]), f[1], short_id(f[2]), f[3], sap_number(f[4]),
                                   f[5], sap_number(f[6]), f[7], sap_date(f[8]), sap_date(f[9]),
                                   f"{PRICE_FILE}:{no}"))
    return rows


def _se16(path:Path):
    """Read a SE16 table download into a list of dicts {column name : value}"""
    lines = _read_lines(path)
    header = None
    out = []
    for line in lines:
        if "\t" not in line:
            continue
        fields = [x.strip() for x in line.split("\t")]
        if header is None:
            header = fields
            continue
        out.append(dict(zip(header, fields, strict=False)))
    return out


def read_vendors(folder:Path):
    rows = _se16(folder / LFA1_FILE)
    return {short_id(r["LIFNR"]): Vendor(short_id(r["LIFNR"]), r["NAME1"], r["LAND1"],
                                         r.get("ORT01", ""), r["WAERS"]) for r in rows}


def read_materials(folder:Path):
    rows = _se16(folder / MARA_FILE)
    return {short_id(r["MATNR"]): Material(short_id(r["MATNR"]), r["MTART"], r["MATKL"],
                                           r["MAKTX"], r["MEINS"]) for r in rows}


def read_fx(folder:Path):
    """Read the exchange rates. TCURR keeps the date as 99999999 minus the date"""
    out = []
    for r in _se16(folder / TCURR_FILE):
        inverted = int(r["GDATU"])
        real = str(99999999 - inverted)
        valid = dt.date(int(real[:4]), int(real[4:6]), int(real[6:]))
        rate = Decimal(r["UKURS"]) * Decimal(r.get("TFACT") or 1) / Decimal(r.get("FFACT") or 1)
        out.append(FxRate(r["FCURR"], r["TCURR"], valid, rate))
    return out


def fx_on(rates:list, currency:str, on:dt.date):
    """MYR for 1 unit of the currency, using the latest rate valid on that date"""
    if currency == "MYR":
        return Decimal(1)
    candidates = [r for r in rates if r.from_cur == currency and r.valid_from <= on]
    if not candidates:
        raise KeyError(f"no {currency}->MYR rate valid on {on}")
    return max(candidates, key=lambda r: r.valid_from).rate
