"""
This is where we put the facts (from code) and the wording (from the AI or the fallback) together
into one answer for procurement, with every reason traced back to its file, sheet and row.

1. explain     - build the facts and ask the AI to word them
2. view        - everything the page and the Markdown need, in display order
3. to_markdown - the same answer as a Markdown file
"""
from . import ai as ai_mod
from .compare import build_report
from .config import load as load_cfg
from .pipeline import Dataset

# the label shown next to a remark of each kind
KIND_LABEL = {"specific": "", "vague": "vague, not a real reason", "no_change": "says no change",
              "none": "no reason recorded",
              "suspicious": "looks like an instruction; treated as data, not a reason"}


def explain(ds:Dataset, product:str, cfg:dict | None = None, client:ai_mod.Client | None = None):
    """Build the facts of one product and get the AI (or fallback) answer"""
    cfg = cfg or load_cfg()
    report = build_report(ds, product)
    facts = ai_mod.ai_input(report)
    client = client or ai_mod.Client(cfg)
    result = client.explain(facts, product)
    return {"report": report, "facts": facts, **result}


def quote(report:dict, rid:str):
    """One remark with where it was written, ready to show"""
    r = report["remarks"][rid]
    text = r["text"] or ""
    return {"id": rid, "text": text if text else "(blank)", "kind": r["kind"],
            "label": KIND_LABEL.get(r["kind"], ""), "uncertain": r["uncertain"],
            "supplier": r["supplier_as_written"], "effective": r["effective"], "file": r["file"],
            "sheet": r["sheet"], "row": r["row"], "source": r["source"], "no_reply": r["no_reply"]}


def view(result:dict):
    """Everything the page and the Markdown need, in display order"""
    report, answer = result["report"], result["answer"]
    by_comp = {it["component"]: it for it in report["items"]}
    themes = []
    all_themes = ai_mod.themes_for_display(answer)
    # how many themes cite each remark, so a remark's effect is shared, never double counted
    cited = {}
    for t in all_themes:
        for rid in set(t.get("remark_ids", [])):
            cited[rid] = cited.get(rid, 0) + 1
    for t in all_themes:
        comps = [by_comp[c] for c in t.get("components", []) if c in by_comp]
        ids = [rid for rid in dict.fromkeys(t.get("remark_ids", [])) if rid in report["remarks"]]
        if t.get("theme") == ai_mod.FX_THEME:
            delta = sum(s["fx_effect_myr"] for c in comps for s in c["suppliers"])
            item_eff = {c["component"]: sum(s["fx_effect_myr"] for s in c["suppliers"]) for c in comps}
        else:
            delta = sum(report["remarks"][rid]["effect_myr"] / cited[rid] for rid in ids)
            item_eff = {}
            for c in comps:
                mine = {rid for s in c["suppliers"] for rid in s["remark_ids"]}
                item_eff[c["component"]] = sum(report["remarks"][rid]["effect_myr"] / cited[rid]
                                               for rid in ids if rid in mine)
        themes.append({
            "theme": t.get("theme", ""), "summary": t.get("summary", ""),
            "items": [{"component": c["component"], "desc": c["desc"], "delta": round(item_eff[c["component"]], 4),
                       "item_delta": c["delta"], "share": c["share_of_change"]} for c in comps],
            "quotes": [{**quote(report, rid), "effect": report["remarks"][rid]["effect_myr"]} for rid in ids],
            "delta": round(delta, 4),
        })
    themes.sort(key=lambda t: -abs(t["delta"]))
    unexplained = []
    for u in answer.get("unexplained", []):
        it = by_comp.get(str(u.get("component")))
        if not it:
            continue
        gaps = []
        amount = 0.0
        for s in it["suppliers"]:
            for st in s["steps"]:
                rid = st["remark_id"]
                if abs(st["effect_myr"]) < 0.00005:
                    continue
                if rid is None:
                    gaps.append({"text": "(no row in the price list)", "label": "no reason recorded",
                                 "supplier": s["name"], "effective": st["effective"], "file": st["sap_source"],
                                 "sheet": "", "row": "", "effect": st["effect_myr"], "uncertain": False})
                    amount += st["effect_myr"]
                elif report["remarks"][rid]["kind"] != "specific":
                    gaps.append({**quote(report, rid), "effect": st["effect_myr"]})
                    amount += st["effect_myr"]
            if s["status"] != "both":
                gaps.append({"text": f"supplier {s['status']} since last year", "label": "change in supplier list",
                             "supplier": s["name"], "effective": "", "file": s["sap_source"] or s["old_source"] or "",
                             "sheet": "", "row": "", "effect": s["effect_myr"], "uncertain": False})
                amount += s["effect_myr"]
        unexplained.append({"component": it["component"], "desc": it["desc"], "delta": it["delta"],
                            "unexplained_myr": round(amount, 4), "note": u.get("note", ""), "quotes": gaps})
    explained_myr = round(sum(t["delta"] for t in themes), 4)
    return {"report": report, "answer": answer, "themes": themes, "unexplained": unexplained,
            "explained_myr": explained_myr,
            "unexplained_myr": round((report["change_myr"] or 0) - explained_myr, 4),
            "used_ai": result["used_ai"], "stub": result.get("stub", False),
            "validation_errors": result["validation_errors"],
            "error": result["error"], "seconds": result["seconds"], "tokens_in": result["tokens_in"],
            "tokens_out": result["tokens_out"], "cost_usd": result["cost_usd"]}


def _m(x, sign=False):
    """Format MYR with 4 decimals, with a + or - sign when asked"""
    if x is None:
        return "n/a"
    return f"{x:+,.4f}" if sign else f"{x:,.4f}"


def to_markdown(v:dict):
    """The answer as a Markdown file"""
    r, a = v["report"], v["answer"]
    out = [f"# Why did {r['product_desc']} ({r['product']}) change in cost?", ""]
    out.append(f"Material cost {_m(r['old_material_cost'])} MYR ({r['old_costing_date']}) -> "
               f"{_m(r['new_material_cost'])} MYR ({r['new_costing_date']}): "
               f"**{_m(r['change_myr'], True)} MYR ({r['change_pct']:+.2f}%)**. "
               f"{r['items_up']} items up, {r['items_down']} down.")
    if v.get("stub"):
        label = "stand-in model, AI is switched off"
    elif v["used_ai"]:
        label = "AI, checked against the data"
    else:
        label = "built without AI"
    out += ["", f"**Answer** ({label}): "
            f"{a['headline']}", ""]
    out.append("## Reasons by theme")
    for t in v["themes"]:
        out.append(f"### {t['theme']} ({_m(t['delta'], True)} MYR)")
        out.append(t["summary"])
        for it in t["items"]:
            out.append(f"- {it['component']} {it['desc']}: {_m(it['delta'], True)} MYR from this theme "
                       f"(item total {_m(it['item_delta'], True)} MYR)")
        for q in t["quotes"]:
            flag = " (marked uncertain)" if q["uncertain"] else ""
            out.append(f"  - \"{q['text']}\"{flag} [{_m(q['effect'], True)} MYR]: {q['supplier']}, effective "
                       f"{q['effective']}; source {q['file']}, sheet '{q['sheet']}', row {q['row']}")
        out.append("")
    out.append(f"Explained by recorded reasons and exchange rates: {_m(v['explained_myr'], True)} MYR. "
               f"Not explained by any recorded reason: {_m(v['unexplained_myr'], True)} MYR.")
    out.append("")
    if v["unexplained"]:
        out.append("## Changes no supplier reason accounts for")
        for u in v["unexplained"]:
            out.append(f"- {u['component']} {u['desc']}: {_m(u['unexplained_myr'], True)} MYR of "
                       f"{_m(u['delta'], True)} MYR has no recorded reason. {u['note']}")
            for q in u["quotes"]:
                lab = f" ({q['label']})" if q["label"] else ""
                where = f"{q['file']} / {q['sheet']} / row {q['row']}" if q["sheet"] else q["file"]
                out.append(f"  - \"{q['text']}\"{lab} [{_m(q['effect'], True)} MYR]: {q['supplier']}, {where}")
        out.append("")
    out.append("## Item by item")
    out.append("| Item | Component | Old MYR | New MYR | Change | Share | Explained |")
    out.append("|---|---|---:|---:|---:|---:|---|")
    for it in r["items"]:
        out.append(f"| {it['item_no']} | {it['component']} {it['desc']} | {_m(it['old_value'])} | "
                   f"{_m(it['new_value'])} | {_m(it['delta'], True)} | "
                   f"{'' if it['share_of_change'] is None else str(it['share_of_change']) + '%'} | {it['explained']} |")
    if a.get("cautions"):
        out += ["", "## Check before you rely on this"] + [f"- {c}" for c in a["cautions"]]
    item_flags = [(it["component"], f) for it in r["items"] for f in it["flags"]] + \
                 [(it["component"], f) for it in r["items"] for s in it["suppliers"] for f in s["flags"]]
    if item_flags:
        out += ["", "## Data issues found"] + [f"- {c}: {f}" for c, f in item_flags]
    o = r["outlook_2027"]
    if o["quotes"]:
        out += ["", f"## Next year (2027 quotes received): {_m(o['projected_change_myr'], True)} MYR if applied",
                o["note"]]
        for q in o["quotes"]:
            status = "no reply yet" if q["no_reply"] else f"{q['quoted_currency']} {q['quoted_price']}"
            now = f"{q['currency']} {q['current_price']}" if q["current_price"] is not None else "new supplier"
            extra = f" [{q['flag']}]" if q.get("flag") else ""
            out.append(f"- {q['component']} {q['desc']} / {q['name']}: {now} -> "
                       f"{status} \"{q['remark']}\" ({q['source']}){extra}")
    out += ["", f"Sources: new BOM {r['sources']['new_bom']}, prices {r['sources']['prices']}, "
                f"rates {r['sources']['fx']}, last year {r['sources']['old_bom']}."]
    return "\n".join(out)
