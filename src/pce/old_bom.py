"""
This is where we read last year's frozen product costing sheets (company_files/Old Product Bom).

How one workbook looks:
1. the 'Costing' sheet has a header row: Item, Part No, Part Description, Qty, UoM, Supplier, Origin,
   Cur, Price, Per, MYR / unit, Unit Cost (avg), Ext. Cost, % of Matl
2. one component takes one row for each supplier, and the component cells are often merged down
3. category title rows and sub-total rows sit in between
4. the 'FX Rates' sheet holds the exchange rates used last year
"""
import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import openpyxl

from .price_lists import _merged_top_left, parse_date, parse_decimal
from .safety import check_file, clean_text

# the names people use for each column in the header row
HEADERS = {
    "item": ("item",),
    "part": ("part no", "part no.", "material", "component"),
    "desc": ("part description", "description"),
    "qty": ("qty", "quantity"),
    "uom": ("uom",),
    "supplier": ("supplier", "vendor"),
    "origin": ("origin",),
    "currency": ("cur", "ccy", "currency"),
    "price": ("price",),
    "per": ("per",),
    "myr_unit": ("myr / unit", "myr/unit"),
    "unit_cost": ("unit cost (avg)", "unit cost"),
    "ext_cost": ("ext. cost", "ext cost", "value"),
}


@dataclass
class OldSupplierPrice:
    supplier_raw: str
    currency: str
    price: Decimal | None
    per: Decimal | None
    myr_per_unit: Decimal | None
    row: int
    supplier_id: str | None = None
    supplier_name: str | None = None


@dataclass
class OldBomLine:
    item_no: str
    component: str
    desc: str
    qty: Decimal
    uom: str
    unit_cost: Decimal | None
    ext_cost: Decimal | None
    suppliers: list[OldSupplierPrice]
    row: int


@dataclass
class OldBom:
    product: str
    product_desc: str
    costing_date: dt.date | None
    material_total: Decimal | None
    lines: list[OldBomLine]
    fx: dict[str, Decimal]
    file: str
    sheet: str
    issues: list[str] = field(default_factory=list)

    def source(self, row:int):
        return f"{self.file} / {self.sheet} / row {row}"


def _find_header(ws):
    """Find the header row and the column number of each field"""
    for r in range(1, min(ws.max_row, 20) + 1):
        found = {}
        for c in range(1, ws.max_column + 1):
            name = re.sub(r"\s+", " ", str(ws.cell(r, c).value or "").strip().lower())
            for k, names in HEADERS.items():
                if name in names and k not in found:
                    found[k] = c
        if {"part", "qty", "supplier", "price"} <= found.keys():
            return r, found
    return None


def read_old_bom(path:Path):
    """Read one old costing workbook into an OldBom"""
    check_file(path, allowed={".xlsx"})
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = next((s for s in wb.worksheets if s.title.lower().startswith("costing")), wb.worksheets[0])
    issues = []
    found = _find_header(ws)
    if not found:
        raise ValueError(f"{path.name}: costing header row not found")
    header_row, cols = found
    merged = _merged_top_left(ws)

    # the product number, name and costing date sit above the header row
    product, product_desc, costing_date = None, "", None
    for r in range(1, header_row):
        for c in range(1, ws.max_column + 1):
            v = ws.cell(r, c).value
            label = str(v or "").strip().lower()
            if label == "product":
                for cc in range(c + 1, ws.max_column + 1):
                    pv = ws.cell(r, cc).value
                    if pv not in (None, ""):
                        if product is None:
                            product = str(int(pv)) if isinstance(pv, (int, float)) else str(pv).strip()
                        elif not product_desc:
                            product_desc = clean_text(pv)
            if label.startswith("costing date"):
                costing_date = parse_date(ws.cell(r, c + 1).value)
    if product is None:
        m = re.search(r"_(\d{6})_", path.name)
        product = m.group(1) if m else ""
        issues.append("product number taken from the file name")

    def cell(r, key):
        """Value of one field in row r, read from the top left cell when the cell is merged"""
        c = cols.get(key)
        if c is None:
            return None
        rr, cc = merged.get((r, c), (r, c))
        return ws.cell(rr, cc).value

    lines = []
    current = None
    material_total = None
    for r in range(header_row + 1, ws.max_row + 1):
        first = str(ws.cell(r, 1).value or "").strip()
        if first.upper().startswith("TOTAL MATERIAL"):
            material_total = parse_decimal(cell(r, "ext_cost"))[0]
            break
        part = cell(r, "part")
        rr, cc = merged.get((r, 1), (r, 1))
        label = str(ws.cell(rr, cc).value or "").strip()
        if part in (None, "") and label and not label.isdigit():
            continue   # category title or sub-total row
        sup_c = cols["supplier"]
        if merged.get((r, sup_c), (r, sup_c))[1] < sup_c:
            continue   # the supplier cell is part of a merged label on the left
        supplier = clean_text(cell(r, "supplier"))
        is_new_component = (r, cols["part"]) not in merged or merged[(r, cols["part"])] == (r, cols["part"])
        if part not in (None, "") and is_new_component and (current is None or current.row != r):
            pv = str(int(part)) if isinstance(part, (int, float)) else str(part).strip()
            current = OldBomLine(
                item_no=clean_text(cell(r, "item")),
                component=pv.lstrip("0"),
                desc=clean_text(cell(r, "desc")),
                qty=parse_decimal(cell(r, "qty"))[0] or Decimal(0),
                uom=clean_text(cell(r, "uom")),
                unit_cost=parse_decimal(cell(r, "unit_cost"))[0],
                ext_cost=parse_decimal(cell(r, "ext_cost"))[0],
                suppliers=[],
                row=r,
            )
            lines.append(current)
        if supplier and current is not None:
            current.suppliers.append(OldSupplierPrice(
                supplier_raw=supplier,
                currency=clean_text(ws.cell(r, cols["currency"]).value).upper() if "currency" in cols else "",
                price=parse_decimal(ws.cell(r, cols["price"]).value)[0],
                per=parse_decimal(ws.cell(r, cols["per"]).value)[0] if "per" in cols else None,
                myr_per_unit=parse_decimal(ws.cell(r, cols["myr_unit"]).value)[0] if "myr_unit" in cols else None,
                row=r,
            ))

    # exchange rates from the FX Rates sheet
    fx = {"MYR": Decimal(1)}
    fx_ws = next((s for s in wb.worksheets if "fx" in s.title.lower()), None)
    if fx_ws is not None:
        for row in fx_ws.iter_rows(values_only=True):
            if row and isinstance(row[0], str) and re.fullmatch(r"[A-Z]{3}", row[0].strip()):
                rate = parse_decimal(row[1])[0] if len(row) > 1 else None
                if rate:
                    fx[row[0].strip()] = rate

    # check the lines add up to the total on the sheet
    if material_total is not None:
        total = sum((ln.ext_cost or Decimal(0)) for ln in lines)
        if abs(total - material_total) > Decimal("0.01"):
            issues.append(f"line costs add up to {total} but the sheet total says {material_total}")
    return OldBom(product, product_desc, costing_date, material_total, lines, fx, path.name, ws.title, issues)


def read_all_old_boms(folder:Path):
    """Read every old costing workbook in the folder. A file that cannot be read is reported, not fatal"""
    out, problems = {}, []
    for path in sorted(folder.glob("*.xlsx")):
        if path.name.startswith("~$"):
            continue
        try:
            bom = read_old_bom(path)
        except Exception as err:
            problems.append(f"{path.name}: could not be read ({err.__class__.__name__}: {err})")
            continue
        if bom.product in out:
            problems.append(f"{path.name}: second old BOM for product {bom.product}; first one kept")
            continue
        out[bom.product] = bom
    return out, problems
