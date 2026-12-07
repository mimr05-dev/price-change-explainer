"""
This is where we compare a product's new costed BOM (SAP) with last year's frozen BOM,
item by item and supplier by supplier, and attach this year's supplier remarks.

All the maths happens here, in code. The output (the facts) is what the AI sees.
The AI never calculates anything.

How the change of one component is split (it always adds up to the line change):
1. line value = qty x average over suppliers of MYR per unit
2. change = sum over suppliers of qty x (new price / new supplier count - old price / old supplier count)
   a supplier missing on one side counts as 0
3. for a supplier on both sides, the change is split again into
   the supplier price effect (price change at today's rate) and
   the exchange rate effect (old price, rate change)
"""
import datetime as dt
from dataclasses import asdict, dataclass, field

from . import remarks as rk
from .pipeline import Dataset

EPS = 0.00005   # half of the 4th decimal, a smaller change counts as no change


@dataclass
class RemarkRef:
    id: str
    vendor: str | None
    supplier_as_written: str
    effective: str | None
    price: float | None
    currency: str
    text: str
    kind: str   # specific, vague, no_change, none or suspicious
    uncertain: bool
    themes: list[str]
    no_reply: bool
    source: str
    file: str
    sheet: str
    row: int
    issues: list[str]
    effect_myr: float = 0.0   # change in the product's material cost from the price step this remark explains


@dataclass
class SupplierChange:
    vendor: str | None
    name: str
    old_price: float | None
    old_currency: str | None
    old_per: float | None
    old_myr_unit: float | None
    new_price: float | None
    new_currency: str | None
    new_per: float | None
    new_myr_unit: float | None
    effect_myr: float
    price_effect_myr: float
    fx_effect_myr: float
    status: str   # both, added or dropped
    remark_ids: list[str] = field(default_factory=list)
    steps: list[dict] = field(default_factory=list)   # SAP price steps this year, each with its remark
    sap_source: str | None = None
    old_source: str | None = None
    flags: list[str] = field(default_factory=list)


@dataclass
class ItemChange:
    item_no: str
    component: str
    desc: str
    qty: float
    uom: str
    old_value: float | None
    new_value: float | None
    delta: float
    direction: str   # up, down, same, added or removed
    share_of_change: float | None
    suppliers: list[SupplierChange]
    explained: str   # explained, partly, unexplained, fx_only or not_applicable
    sources: dict
    flags: list[str] = field(default_factory=list)


def _f(x):
    """Decimal to float, None stays None"""
    return None if x is None else float(x)


def _year_rows(ds:Dataset, material:str, vendor:str | None, start:dt.date, end:dt.date):
    """Price list rows of the material that start between the two costing dates"""
    out = []
    for r in ds.price_rows(material):
        if vendor and r.supplier_id != vendor:
            continue
        if r.effective and start < r.effective <= end:
            out.append(r)
    return sorted(out, key=lambda r: (r.effective, r.row))


def build_report(ds:Dataset, product:str):
    """Build the full comparison (the facts) of one product"""
    new_lines = [c for c in ds.costed if c.product == product]
    if not new_lines:
        raise KeyError(f"product {product} is not in the SAP costed BOM export")
    old = ds.old_boms.get(product)
    product_desc = new_lines[0].product_desc
    on_new = ds.costing_date
    on_old = old.costing_date if old and old.costing_date else dt.date(on_new.year - 1, 12, 31)
    flags = []
    if old is None:
        flags.append("no Old Product Bom sheet found for this product: last year's cost is unknown")
    elif old.issues:
        flags += [f"old BOM: {i}" for i in old.issues]

    remark_refs = {}
    counter = [0]

    def ref_for(r):
        """Give each price list row one remark id, R1, R2 and so on"""
        key = f"{r.file}|{r.sheet}|{r.row}"
        for rid, ref in remark_refs.items():
            if f"{ref.file}|{ref.sheet}|{ref.row}" == key:
                return rid
        counter[0] += 1
        rid = f"R{counter[0]}"
        remark_refs[rid] = RemarkRef(
            id=rid, vendor=r.supplier_id, supplier_as_written=r.supplier_raw,
            effective=r.effective.isoformat() if r.effective else None, price=_f(r.price), currency=r.currency,
            text=r.remark, kind=rk.classify(r.remark), uncertain=rk.is_uncertain(r.remark),
            themes=rk.themes_of(r.remark) if rk.classify(r.remark) == "specific" else [],
            no_reply=r.no_reply, source=r.source, file=r.file, sheet=r.sheet, row=r.row, issues=list(r.issues))
        return rid

    old_by_comp = {ln.component: ln for ln in (old.lines if old else [])}
    new_by_comp = {c.component: c for c in new_lines}
    components = list(dict.fromkeys([c.component for c in new_lines] + list(old_by_comp)))
    items = []

    for comp in components:
        new = new_by_comp.get(comp)
        oldl = old_by_comp.get(comp)
        desc = new.component_desc if new else (ds.materials.get(comp).desc if comp in ds.materials else oldl.desc)
        qty = float(new.qty if new else oldl.qty)
        new_value = _f(new.value) if new else None
        old_value = _f(oldl.ext_cost) if oldl else None
        delta = round((new_value or 0.0) - (old_value or 0.0), 4)
        item_flags = []
        if new and oldl and abs(float(new.qty) - float(oldl.qty)) > 1e-9:
            item_flags.append(f"quantity changed from {float(oldl.qty):g} to {float(new.qty):g} {new.uom}")
        if new is None:
            direction = "removed"
        elif oldl is None:
            direction = "added"
        elif delta > EPS:
            direction = "up"
        elif delta < -EPS:
            direction = "down"
        else:
            direction = "same"

        # step 1 : split the change by supplier
        new_offers = {o.vendor: o for o in ds.offers(comp, on_new)} if new else {}
        old_offers = {}
        if oldl:
            for s in oldl.suppliers:
                key = s.supplier_id or f"?{s.supplier_raw}"
                old_offers[key] = s
        n_new, n_old = len(new_offers), len(old_offers)
        sup_changes = []
        for v in list(dict.fromkeys(list(old_offers) + list(new_offers))):
            o, n = old_offers.get(v), new_offers.get(v)
            old_myr = _f(o.myr_per_unit) if o else None
            new_myr = n.myr_per_unit if n else None
            q_new = float(new.qty) if new else 0.0
            q_old = float(oldl.qty) if oldl else 0.0
            effect = (q_new * (new_myr or 0.0) / n_new if n_new and n else 0.0) - \
                     (q_old * (old_myr or 0.0) / n_old if n_old and o else 0.0)
            price_eff = fx_eff = 0.0
            sflags = []
            if o and n and n_new and q_new:
                old_unit_ccy = float(o.price) / float(o.per) if o.price is not None and o.per else None
                new_unit_ccy = n.price / n.per
                old_rate = float(old.fx.get(o.currency, 0)) if old else 0.0
                if old_unit_ccy is not None and old_rate:
                    if o.currency != n.currency:
                        sflags.append(f"currency changed from {o.currency} to {n.currency}")
                    price_eff = q_new / n_new * (new_unit_ccy - old_unit_ccy) * n.rate
                    fx_eff = q_new / n_new * old_unit_ccy * (n.rate - old_rate)
                    # what is left is the effect of a different number of suppliers on the average
            name = (n.vendor_name if n else None) or (o.supplier_name if o and o.supplier_name else None) \
                or (o.supplier_raw if o else v)
            status = "both" if (o and n) else ("added" if n else "dropped")
            if status == "added":
                sflags.append("supplier added since last year's costing (changes the average)")
            if status == "dropped":
                sflags.append("supplier no longer has a valid SAP price (changes the average)")
            if o and o.supplier_id is None:
                sflags.append(f"old BOM supplier '{o.supplier_raw}' is not a vendor in SAP")
            sc = SupplierChange(
                vendor=v if not v.startswith("?") else None, name=name,
                old_price=_f(o.price) if o else None, old_currency=o.currency if o else None,
                old_per=_f(o.per) if o else None, old_myr_unit=old_myr,
                new_price=n.price if n else None, new_currency=n.currency if n else None,
                new_per=n.per if n else None, new_myr_unit=round(new_myr, 5) if new_myr is not None else None,
                effect_myr=round(effect, 4), price_effect_myr=round(price_eff, 4), fx_effect_myr=round(fx_eff, 4),
                status=status, sap_source=n.source if n else None,
                old_source=old.source(o.row) if (o and old) else None, flags=sflags)

            # step 2 : this year's price steps in SAP, each tied to the price list row written for it
            vendor_id = sc.vendor
            if vendor_id:
                conds = sorted((c for c in ds.conditions if c.material == comp and c.vendor == vendor_id),
                               key=lambda c: c.valid_from)
                sap_by_date = {c.valid_from: c for c in conds}
                rows_by_date = {}
                for r in _year_rows(ds, comp, vendor_id, on_old, on_new):
                    rid = ref_for(r)
                    sc.remark_ids.append(rid)
                    rows_by_date.setdefault(r.effective, []).append((rid, r))
                    sap_c = sap_by_date.get(r.effective)
                    if sap_c is None:
                        valid = next((c for c in conds if c.valid_from <= r.effective <= c.valid_to), None)
                        if valid is None:
                            sc.flags.append(f"price list row {rid} ({r.effective}) has no SAP price valid then")
                        elif r.price is not None and abs(float(r.price) - float(valid.price)) > 0.005 + 1e-9:
                            sc.flags.append(f"price list says {r.currency} {float(r.price):g} from {r.effective} "
                                            f"but SAP kept {valid.currency} {float(valid.price):g} ({rid})")
                    elif r.price is not None and abs(float(r.price) - float(sap_c.price)) > 0.005 + 1e-9:
                        sc.flags.append(f"price list says {r.currency} {float(r.price):g} from {r.effective} "
                                        f"but SAP says {sap_c.currency} {float(sap_c.price):g} ({rid})")
                    if rk.classify(r.remark) == "no_change" and sap_c is not None:
                        before = [c for d, c in sap_by_date.items() if d < r.effective]
                        prev = max(before, key=lambda c: c.valid_from) if before else None
                        if prev is not None and abs(float(sap_c.price) - float(prev.price)) > 0.005:
                            sc.flags.append(f"remark {rid} says no change, but SAP's price changed from "
                                            f"{float(prev.price):g} to {float(sap_c.price):g} on {r.effective}")
                if n and n_new and q_new:
                    base = next((c for c in conds if c.valid_from <= on_old <= c.valid_to), None)
                    if base is not None:
                        prev_unit = ds.precise_price(base) / float(base.per)
                        if o and o.price is not None and o.per and \
                                abs(prev_unit - float(o.price) / float(o.per)) > 0.00051:
                            sc.flags.append(f"old BOM price {o.currency} {float(o.price):g} differs from SAP's price "
                                            f"{base.currency} {float(base.price):g} valid on {on_old}")
                    elif o and o.price is not None and o.per:
                        prev_unit = float(o.price) / float(o.per)
                    else:
                        prev_unit = None
                    for c in conds:
                        if not (on_old < c.valid_from <= on_new) or prev_unit is None:
                            continue
                        unit = ds.precise_price(c) / float(c.per)
                        eff = round(q_new / n_new * (unit - prev_unit) * n.rate, 4)
                        prev_unit = unit
                        tied = rows_by_date.get(c.valid_from, [])
                        rid = tied[0][0] if tied else None
                        sc.steps.append({"effective": c.valid_from.isoformat(), "effect_myr": eff,
                                         "remark_id": rid, "sap_source": c.source})
                        if rid:
                            ref = remark_refs[rid]
                            ref.effect_myr = round(ref.effect_myr + eff, 4)
                            if rk.suggests_decrease(ref.text) and eff > EPS:
                                sc.flags.append(f"remark {rid} suggests a lower price, but the price went up")
                            elif ref.kind == "specific" and not rk.suggests_decrease(ref.text) and eff < -EPS \
                                    and "Exchange rate" not in ref.themes:
                                sc.flags.append(f"remark {rid} gives a cost-increase reason, but SAP's price went down")
                        elif abs(eff) > EPS:
                            sc.flags.append(f"SAP price changed on {c.valid_from} but the price list has no row "
                                            f"(no reason recorded)")
            sup_changes.append(sc)

        # step 3 : SAP vendors that the price list does not mention at all
        pfile = ds.price_file(comp)
        if pfile is None and new:
            item_flags.append("no price list file found for this item")
        elif pfile:
            known = {r.supplier_id for r in pfile.rows if r.supplier_id}
            for v in new_offers:
                if v not in known:
                    item_flags.append(f"SAP vendor {new_offers[v].vendor_name} has no rows in the price list")
            unknown = sorted({r.supplier_raw for r in pfile.rows if r.supplier_id is None})
            for u in unknown:
                rows_u = [r for r in pfile.rows if r.supplier_raw == u]
                if any(r.effective and on_old < r.effective <= on_new for r in rows_u):
                    item_flags.append(f"price list has supplier '{u}' that SAP does not know (not in costing)")
            item_flags += [f"price list: {i}" for i in pfile.issues]

        # step 4 : how well is the change explained
        explained = "not_applicable"
        if direction in ("up", "down"):
            steps = [st for s in sup_changes for st in s.steps]
            price_part = sum(abs(st["effect_myr"]) for st in steps)
            fx_part = sum(abs(s.fx_effect_myr) for s in sup_changes)
            with_reason = sum(abs(st["effect_myr"]) for st in steps
                              if st["remark_id"] and remark_refs[st["remark_id"]].kind == "specific")
            if price_part <= EPS and fx_part > EPS:
                explained = "fx_only"
            elif price_part <= EPS and any(s.status != "both" for s in sup_changes):
                explained = "supplier_mix"
            elif price_part > EPS and with_reason >= price_part - EPS:
                explained = "explained"
            elif with_reason > EPS:
                explained = "partly"
            else:
                explained = "unexplained"
        sources = {
            "new": new.source if new else None,
            "old": old.source(oldl.row) if (old and oldl) else None,
        }
        items.append(ItemChange(
            item_no=(new.item_no if new else oldl.item_no), component=comp, desc=desc.strip(), qty=qty,
            uom=(new.uom if new else oldl.uom), old_value=old_value, new_value=new_value, delta=delta,
            direction=direction, share_of_change=None, suppliers=sup_changes, explained=explained,
            sources=sources, flags=item_flags))

    new_total = round(sum(i.new_value or 0.0 for i in items), 4)
    sap_total = _f(ds.costed_totals.get(product))
    old_total = _f(old.material_total) if old else None
    if sap_total is not None and abs(new_total - sap_total) > 0.00011:
        flags.append(f"our sum of SAP lines {new_total} differs from SAP's subtotal {sap_total}")
    total_delta = round((sap_total if sap_total is not None else new_total) - (old_total or 0.0), 4) \
        if old_total is not None else None
    changed = [i for i in items if i.direction != "same"]
    for i in items:
        if total_delta and i.direction != "same":
            i.share_of_change = round(i.delta / total_delta * 100, 1)
    items.sort(key=lambda i: -abs(i.delta))

    # step 5 : next year's outlook, from the quotes already received
    outlook = _outlook(ds, items, on_new)

    return {
        "product": product,
        "product_desc": product_desc.strip(),
        "old_costing_date": on_old.isoformat(),
        "new_costing_date": on_new.isoformat(),
        "old_material_cost": old_total,
        "new_material_cost": sap_total if sap_total is not None else new_total,
        "change_myr": total_delta,
        "change_pct": round(total_delta / old_total * 100, 2) if (old_total and total_delta is not None) else None,
        "items_total": len(items),
        "items_changed": len(changed),
        "items_up": sum(1 for i in items if i.direction == "up"),
        "items_down": sum(1 for i in items if i.direction == "down"),
        "items": [asdict(i) for i in items],
        "remarks": {k: asdict(v) for k, v in remark_refs.items()},
        "outlook_2027": outlook,
        "reproduction_ok": ds.reproduction.get("ok", False),
        "flags": flags,
        "sources": {
            "new_bom": "SAP_EXPORT_COSTED_BOM.csv",
            "prices": "SAP_EXPORT_PRICE_CONDITIONS.csv",
            "fx": "SE16_TCURR.txt",
            "old_bom": old.file if old else None,
        },
    }


def _outlook(ds:Dataset, items:list, on_new:dt.date):
    """Quotes for next year (starting after the costing date) from the price lists"""
    rows = []
    projected_delta = 0.0
    for it in items:
        if it.direction == "removed":
            continue
        offers = {o.vendor: o for o in ds.offers(it.component, on_new)}
        if not offers:
            continue
        future = {}
        for r in ds.price_rows(it.component):
            if r.effective and r.effective > on_new and r.supplier_id in offers:
                future[r.supplier_id] = r
        new_units = []
        for v, o in offers.items():
            fr = future.get(v)
            if fr and fr.price is not None:
                # a price list without a Per column quotes for SAP's price unit
                per = float(fr.per) if fr.per else o.per
                new_units.append(float(fr.price) / per * o.rate)
            else:
                new_units.append(o.myr_per_unit)
            if fr:
                rows.append({
                    "component": it.component, "desc": it.desc, "vendor": v, "name": o.vendor_name,
                    "current_price": o.price, "currency": o.currency,
                    "quoted_price": _f(fr.price), "quoted_currency": fr.currency or o.currency,
                    "effective": fr.effective.isoformat(), "remark": fr.remark, "kind": rk.classify(fr.remark),
                    "no_reply": fr.no_reply or fr.price is None, "source": fr.source,
                })
        for r in ds.price_rows(it.component):
            if r.effective and r.effective > on_new and r.supplier_id is None:
                rows.append({
                    "component": it.component, "desc": it.desc, "vendor": None, "name": r.supplier_raw,
                    "current_price": None, "currency": r.currency, "quoted_price": _f(r.price),
                    "quoted_currency": r.currency, "effective": r.effective.isoformat(), "remark": r.remark,
                    "kind": rk.classify(r.remark), "no_reply": r.no_reply or r.price is None, "source": r.source,
                    "flag": "supplier not in SAP: not included in the projection until it is set up as a vendor",
                })
        projected_unit = round(sum(new_units) / len(new_units), 5)
        projected_delta += round(it.qty * projected_unit, 4) - (it.new_value or 0.0)
    return {"quotes": rows, "projected_change_myr": round(projected_delta, 4),
            "note": "next-year quotes at today's exchange rates; suppliers with no quote keep today's price"}
