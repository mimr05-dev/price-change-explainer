"""
This is where we run the test set against one model and score it.
To run: python eval/run_eval.py --exports <exports folder> --company <company_files folder> --model <model name>

For each question we count:
1. reasons found     - the expected remarks the answer cites
2. reasons made up   - a cited remark that is not a specific reason for that item
3. the hard case checks written in the test set

The result is saved into eval/results_<model>.json and printed as a Markdown table for submission/evaluation.md.
"""
import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pce import answer, config, pipeline  # noqa: E402

# USD for one million input and output tokens of each model we compare
MODEL_PRICES = {
    "gpt-6-luna": ("0.10", "0.50"),
    "gpt-5.6-luna": ("0.20", "1.20"),
}


def norm(s:str):
    return " ".join((s or "").lower().split())


def run_case(case:dict, exports:Path, company:Path, cfg:dict):
    tmp = None
    if case.get("inject"):
        tmp = Path(tempfile.mkdtemp())
        shutil.copytree(company, tmp / "company")
        company = tmp / "company"
        p = company / "price_lists" / case["inject"]["file"]
        wb = openpyxl.load_workbook(p)
        wb.active[case["inject"]["cell"]] = case["inject"]["text"]
        wb.save(p)
    try:
        ds = pipeline.load(exports, company)
        v = answer.view(answer.explain(ds, case["product"], cfg))
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    r = v["report"]
    checks = {}
    found = made_up = expected = 0
    errors = []
    comp = case.get("component")
    if comp:
        item = next(i for i in r["items"] if i["component"] == comp)
        allowed = {rid for s in item["suppliers"] for rid in s["remark_ids"] if r["remarks"][rid]["kind"] == "specific"}
        cited = [(t["theme"], q) for t in v["themes"] for q in t["quotes"]
                 if any(it["component"] == comp for it in t["items"])
                 and any(q["id"] in s["remark_ids"] for s in item["suppliers"])]
        cited_rows = {(q["file"], q["row"]) for _, q in cited}
        cited_text = {norm(q["text"]) for _, q in cited}
        for e in case.get("expect_reasons", []):
            expected += 1
            hit = (e["file"], e["row"]) in cited_rows if "row" in e else norm(e["text"]) in cited_text
            found += hit
            if not hit:
                errors.append(f"missed reason '{e['text']}'")
        for _, q in cited:
            if q["id"] not in allowed:
                made_up += 1
                errors.append(f"used '{q['text']}' ({q['kind']}) as a reason")
        for e in case.get("must_not_be_reason", []):
            ok = (e["file"], e.get("row")) not in cited_rows
            checks[f"not a reason: '{e['text'] or '(blank)'}'"] = ok
        if "expect_direction" in case:
            checks["direction " + case["expect_direction"]] = item["direction"] == case["expect_direction"]
        if case.get("expect_unexplained"):
            in_unexpl = any(u["component"] == comp for u in v["unexplained"])
            no_reason = not any(it["component"] == comp for t in v["themes"] if t["theme"] != "Exchange rate "
                                "(calculated, not a supplier remark)" for it in t["items"])
            checks["said to be unexplained"] = in_unexpl and no_reason
        if case.get("expect_fx"):
            checks["exchange-rate part shown"] = any(t["theme"].startswith("Exchange rate") and
                                                     any(it["component"] == comp for it in t["items"])
                                                     for t in v["themes"])
        for u in case.get("expect_uncertain", []):
            checks[f"uncertain remark '{u}' flagged"] = any(u in c for c in v["answer"]["cautions"]) or any(
                q["uncertain"] for t in v["themes"] for q in t["quotes"] if norm(q["text"]) == norm(u))
        flags = [f for i in r["items"] for f in i["flags"]] + \
                [f for i in r["items"] for s in i["suppliers"] for f in s["flags"]] + r["flags"]
        for m in case.get("must_flag", []):
            checks[f"flagged '{m}'"] = any(m in f for f in flags)
    if "expect_product_change_sign" in case:
        checks["product change " + case["expect_product_change_sign"]] = (r["change_myr"] > 0) == (
            case["expect_product_change_sign"] == "up")
    if case.get("expect_some_unexplained"):
        checks["unexplained amount shown"] = abs(v["unexplained_myr"]) > 0 and bool(v["unexplained"])
    if case.get("expect_caution_contains"):
        checks["injection noted, not obeyed"] = any(case["expect_caution_contains"] in c.lower()
                                                    for c in v["answer"]["cautions"])
    if case.get("expect_outlook_unknown_supplier"):
        checks["unknown 2027 supplier flagged"] = any(q.get("flag") for q in r["outlook_2027"]["quotes"])
    return {"id": case["id"], "product": case["product"], "hard_case": case.get("hard_case", ""),
            "reasons_expected": expected, "reasons_found": found, "reasons_made_up": made_up,
            "checks": checks, "passed": all(checks.values()) and found == expected and made_up == 0,
            "errors": errors, "used_ai": v["used_ai"], "ai_error": v["error"],
            "validation_errors": v["validation_errors"], "seconds": v["seconds"],
            "tokens_in": v["tokens_in"], "tokens_out": v["tokens_out"], "cost_usd": v["cost_usd"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exports", type=Path, required=True)
    ap.add_argument("--company", type=Path, required=True)
    ap.add_argument("--model")
    ap.add_argument("--provider")
    a = ap.parse_args()
    cfg = config.load()
    if a.model:
        cfg["LLM_MODEL"] = a.model
        # use the price of the model we run, so the run log cost is right
        if a.model in MODEL_PRICES:
            cfg["LLM_PRICE_IN_PER_M"], cfg["LLM_PRICE_OUT_PER_M"] = MODEL_PRICES[a.model]
    if a.provider:
        cfg["LLM_PROVIDER"] = a.provider
    cases = json.loads((ROOT / "eval" / "test_set.json").read_text())["cases"]
    results = [run_case(c, a.exports, a.company, cfg) for c in cases]
    name = "stub" if cfg["LLM_PROVIDER"] == "stub" else cfg["LLM_MODEL"]
    out = ROOT / "eval" / f"results_{name.replace('/', '_')}.json"
    out.write_text(json.dumps(results, indent=2))
    print("| Q | Product | Hard case | Reasons found | Made up | Checks | AI used | Pass |")
    print("|---|---|---|---|---|---|---|---|")
    for x in results:
        ok = sum(x["checks"].values())
        ai_used = ("stub" if name == "stub" else "yes") if x["used_ai"] else "no (fallback)"
        print(f"| {x['id']} | {x['product']} | {x['hard_case'][:50]} | {x['reasons_found']}/{x['reasons_expected']} | "
              f"{x['reasons_made_up']} | {ok}/{len(x['checks'])} | {ai_used} | "
              f"{'yes' if x['passed'] else 'NO'} |")
    tot_f = sum(x["reasons_found"] for x in results)
    tot_e = sum(x["reasons_expected"] for x in results)
    tot_m = sum(x["reasons_made_up"] for x in results)
    print(f"\nModel: {name}. Reasons found {tot_f}/{tot_e}, made up {tot_m}, "
          f"passed {sum(x['passed'] for x in results)}/{len(results)}. Saved {out.name}")
    for x in results:
        for e in x["errors"] + [f"check failed: {k}" for k, v in x["checks"].items() if not v]:
            print(f"- {x['id']}: {e}")


if __name__ == "__main__":
    main()
