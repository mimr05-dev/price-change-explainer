"""
This is where we load and clean every source file once, and link them together.

Overview of the process:
1. read the SAP downloads (BOM, costed BOM, price conditions, vendors, materials, exchange rates)
2. read the item managers' price lists and last year's old product BOMs
3. match every supplier name people typed to a SAP vendor number
4. cost today's BOM again and check we get the same figures as SAP

write_clean saves the linked data as plain CSV files.
"""
import csv
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from . import old_bom as ob
from . import price_lists as pl
from . import sap_exports as sx
from .costing import line_value, offers_on, unit_cost
from .suppliers import SupplierMatcher


@dataclass
class Dataset:
    exports_dir: Path
    company_dir: Path
    bom: list[sx.BomLine]
    costed: list[sx.CostedLine]
    costed_totals: dict
    costing_date: dt.date
    conditions: list[sx.PriceCondition]
    vendors: dict[str, sx.Vendor]
    materials: dict[str, sx.Material]
    fx: list[sx.FxRate]
    price_files: list[pl.PriceListFile]
    old_boms: dict[str, ob.OldBom]
    problems: list[str] = field(default_factory=list)
    reproduction: dict = field(default_factory=dict)

    # Lookups : products, price rows, price file, precise price, offers
    def products(self):
        """Every product number and name in the costed BOM"""
        seen = {}
        for line in self.costed:
            seen.setdefault(line.product, line.product_desc)
        return sorted(seen.items())

    def price_rows(self, material:str):
        return [r for f in self.price_files if f.material == material for r in f.rows]

    def price_file(self, material:str):
        return next((f for f in self.price_files if f.material == material), None)

    def precise_price(self, cond:sx.PriceCondition):
        """The SAP price with 4 decimals when the price list has it"""
        for r in self.price_rows(cond.material):
            if (r.supplier_id == cond.vendor and r.effective == cond.valid_from and r.price is not None
                    and abs(float(r.price) - float(cond.price)) <= 0.005 + 1e-9):
                return float(r.price)
        return float(cond.price)

    def offers(self, material:str, on:dt.date):
        """
        Every supplier offer valid on a date, with 4 decimal prices.
        SAP_EXPORT_PRICE_CONDITIONS.csv shows prices with 2 decimals, but SAP costs with 4.
        When the price list has a price for the same vendor and start date that rounds to SAP's price,
        we use the price list price.
        """
        offers = offers_on(self.conditions, self.fx, material, on)
        for o in offers:
            for r in self.price_rows(material):
                if (r.supplier_id == o.vendor and r.effective == o.valid_from and r.price is not None
                        and abs(float(r.price) - o.price) <= 0.005 + 1e-9):
                    o.price = float(r.price)
                    o.precise_source = r.source
                    break
        return offers


def _find_dir(base:Path, *names:str):
    """Find a sub folder by any of its names, ignoring case and underscores"""
    for n in names:
        p = base / n
        if p.is_dir():
            return p
    for p in base.iterdir() if base.is_dir() else []:
        if p.is_dir() and p.name.lower().replace("_", " ") in [x.lower().replace("_", " ") for x in names]:
            return p
    return base / names[0]


def load(exports_dir:Path, company_dir:Path):
    """Read every file and return one linked Dataset"""
    exports_dir, company_dir = Path(exports_dir), Path(company_dir)
    problems = []
    bom = sx.read_bom(exports_dir)
    costed, totals, costing_date = sx.read_costed_bom(exports_dir)
    if costing_date is None:
        costing_date = dt.date.today()
        problems.append("costing date not found in the costed BOM; today's date used")
    conditions = sx.read_price_conditions(exports_dir)
    vendors = sx.read_vendors(exports_dir)
    materials = sx.read_materials(exports_dir)
    fx = sx.read_fx(exports_dir)

    price_files, p1 = pl.read_all_price_lists(_find_dir(company_dir, "price_lists", "Price Lists"))
    old_boms, p2 = ob.read_all_old_boms(_find_dir(company_dir, "Old Product Bom", "old_product_bom"))
    problems += p1 + p2

    # match the typed supplier names to SAP vendors
    matcher = SupplierMatcher(vendors)
    for f in price_files:
        for r in f.rows:
            m = matcher.match(r.supplier_raw)
            r.supplier_id, r.supplier_name = m.vendor, m.name
            if m.vendor is None:
                r.issues.append(f"supplier '{r.supplier_raw}' is not a vendor in SAP ({m.how} match)")
            elif m.how == "fuzzy":
                r.issues.append(f"supplier '{r.supplier_raw}' matched to {m.name} by close spelling")
        if f.material and f.material not in materials:
            f.issues.append(f"material {f.material} is not in SAP's material master")
    for b in old_boms.values():
        for line in b.lines:
            for s in line.suppliers:
                m = matcher.match(s.supplier_raw)
                s.supplier_id, s.supplier_name = m.vendor, m.name
                if m.vendor is None:
                    b.issues.append(f"row {s.row}: supplier '{s.supplier_raw}' is not a vendor in SAP")

    ds = Dataset(exports_dir, company_dir, bom, costed, totals, costing_date, conditions, vendors,
                 materials, fx, price_files, old_boms, problems)
    ds.reproduction = check_reproduction(ds)
    return ds


def check_reproduction(ds:Dataset):
    """Cost today's BOM again from the price conditions and compare it with SAP"""
    mismatches = []
    per_product = {}
    for line in ds.costed:
        offers = ds.offers(line.component, ds.costing_date)
        uc = unit_cost(offers)
        val = line_value(float(line.qty), uc) if uc is not None else None
        per_product[line.product] = round(per_product.get(line.product, 0.0) + (val or 0.0), 4)
        if uc is None or abs(uc - float(line.unit_cost)) > 1e-9 or abs(val - float(line.value)) > 1e-9:
            mismatches.append({"product": line.product, "component": line.component,
                               "sap_unit": float(line.unit_cost), "ours": uc, "source": line.source})
    total_mismatch = [p for p, v in per_product.items()
                      if p in ds.costed_totals and abs(v - float(ds.costed_totals[p])) > 0.00011]
    return {"lines_checked": len(ds.costed), "line_mismatches": mismatches,
            "total_mismatches": total_mismatch, "ok": not mismatches and not total_mismatch}


# ---------- clean CSV output ----------
def write_clean(ds:Dataset, out:Path):
    """Save the linked data as plain CSV files"""
    out.mkdir(parents=True, exist_ok=True)
    written = []

    def w(name, header, rows):
        p = out / name
        with p.open("w", newline="", encoding="utf-8") as fh:
            wr = csv.writer(fh)
            wr.writerow(header)
            for r in rows:
                wr.writerow(["'" + str(x) if isinstance(x, str) and x[:1] in "=+@" else x for x in r])
        written.append(p)

    w("bom_current.csv", ["product", "product_desc", "item", "component", "component_desc", "qty", "uom",
                          "unit_cost_myr", "value_myr", "source"],
      [(c.product, c.product_desc, c.item_no, c.component, c.component_desc, c.qty, c.uom, c.unit_cost,
        c.value, c.source) for c in ds.costed])
    w("price_conditions.csv", ["vendor", "vendor_name", "material", "material_desc", "price", "currency", "per",
                               "uom", "valid_from", "valid_to", "source"],
      [(c.vendor, c.vendor_name, c.material, c.material_desc, c.price, c.currency, c.per, c.uom, c.valid_from,
        c.valid_to, c.source) for c in ds.conditions])
    w("vendors.csv", ["vendor", "name", "country", "city", "currency"],
      [(v.vendor, v.name, v.country, v.city, v.currency) for v in ds.vendors.values()])
    w("fx_rates.csv", ["currency", "valid_from", "myr_per_unit"],
      [(r.from_cur, r.valid_from, r.rate) for r in sorted(ds.fx, key=lambda r: (r.from_cur, r.valid_from))])
    w("price_list_rows.csv", ["material", "supplier_as_written", "vendor", "vendor_name", "effective", "currency",
                              "per", "price", "remark", "received", "no_reply_yet", "file", "sheet", "row",
                              "issues"],
      [(r.material, r.supplier_raw, r.supplier_id, r.supplier_name, r.effective, r.currency, r.per, r.price,
        r.remark, r.received, r.no_reply, r.file, r.sheet, r.row, " | ".join(r.issues))
       for f in ds.price_files for r in f.rows])
    rows = []
    for b in ds.old_boms.values():
        for ln in b.lines:
            for s in ln.suppliers or [None]:
                rows.append((b.product, b.product_desc, b.costing_date, ln.item_no, ln.component, ln.desc, ln.qty,
                             ln.uom, ln.unit_cost, ln.ext_cost,
                             s.supplier_raw if s else "", s.supplier_id if s else "", s.currency if s else "",
                             s.price if s else "", s.per if s else "", s.myr_per_unit if s else "",
                             b.file, b.sheet, s.row if s else ln.row))
    w("old_bom_lines.csv", ["product", "product_desc", "costing_date", "item", "component", "desc", "qty", "uom",
                            "unit_cost_myr", "ext_cost_myr", "supplier_as_written", "vendor", "currency", "price",
                            "per", "myr_per_unit", "file", "sheet", "row"], rows)
    return written
