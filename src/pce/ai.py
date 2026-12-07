"""
This is the AI step. The AI only words the explanation, it never calculates or makes up a reason.

Overview of the process for one product:

facts -> AI input -> prompt -> model call -> validation -> answer
facts -> AI input -> prompt -> model call -> validation failed -> fallback answer

1. facts come from compare.build_report, every number is worked out in code
2. the AI input keeps only the fields the model needs, no file paths
3. the prompt is read from prompts/<PROMPT_VERSION>.md
4. the model call has a timeout, retries and a daily limit
5. the answer is checked against the facts (the remark ids exist, belong to the theme, are specific, no new numbers)
6. when anything fails, the fallback answer is built by code from the same facts

Every call is written into logs/run_log.jsonl (input, output, tokens, time, cost).
"""
import datetime as dt
import hashlib
import json
import os
import re
import time
from pathlib import Path

import requests

from . import remarks as rk
from .config import app_root, data_dir
from .safety import looks_like_injection

FX_THEME = "Exchange rate (calculated, not a supplier remark)"


class AIError(RuntimeError):
    pass


# ---------- prompt ----------
def load_prompt(version:str):
    """Read the system and user parts of the prompt file"""
    text = (app_root() / "prompts" / f"{version}.md").read_text(encoding="utf-8")
    system = text.split("## system", 1)[1].split("## user", 1)[0].strip()
    user = text.split("## user", 1)[1].strip()
    return system, user


def ai_input(report:dict):
    """Only what the model needs to word the answer"""
    used = set()
    items = []
    for it in report["items"]:
        if it["direction"] == "same":
            continue
        sups = []
        for s in it["suppliers"]:
            used.update(s["remark_ids"])
            sups.append({"supplier": s["name"], "status": s["status"],
                         "price_steps": [{"effective": st["effective"], "effect_myr": st["effect_myr"],
                                          "remark_id": st["remark_id"]} for st in s["steps"]],
                         "fx_effect_myr": s["fx_effect_myr"],
                         "remark_ids": s["remark_ids"], "flags": s["flags"]})
        items.append({"component": it["component"], "desc": it["desc"], "direction": it["direction"],
                      "change_myr": it["delta"], "share_of_change_pct": it["share_of_change"],
                      "explained": it["explained"], "suppliers": sups, "flags": it["flags"]})
    remarks = {rid: {"text": r["text"], "kind": r["kind"], "uncertain": r["uncertain"],
                     "effect_myr": r["effect_myr"],
                     "suggested_themes": r["themes"], "looks_like_instruction": looks_like_injection(r["text"])}
               for rid, r in report["remarks"].items() if rid in used}
    return {"product": report["product"], "product_desc": report["product_desc"],
            "old_material_cost_myr": report["old_material_cost"], "new_material_cost_myr": report["new_material_cost"],
            "change_myr": report["change_myr"], "change_pct": report["change_pct"],
            "items": items, "remarks": remarks, "flags": report["flags"]}


# ---------- validation ----------
def _fact_numbers(facts:dict):
    """Every number in the facts, so we can spot a number the AI made up"""
    nums = set()

    def walk(x):
        if isinstance(x, bool):
            return
        if isinstance(x, (int, float)):
            for d in (0, 1, 2, 3, 4):
                nums.add(f"{abs(round(x, d)):.{d}f}")
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            for n in re.findall(r"\d+(?:\.\d+)?", x):
                nums.add(n)
    walk(facts)
    return nums


def validate(answer:dict, facts:dict):
    """Return the list of problems in the AI answer. An empty list means the answer is fine"""
    errors = []
    if not isinstance(answer, dict):
        return ["answer is not a JSON object"]
    for key, typ in (("headline", str), ("themes", list), ("unexplained", list), ("cautions", list)):
        if not isinstance(answer.get(key), typ):
            errors.append(f"'{key}' missing or wrong type")
    if errors:
        return errors
    remarks = facts["remarks"]
    comp_ids = {it["component"]: {rid for s in it["suppliers"] for rid in s["remark_ids"]} for it in facts["items"]}
    fx_effect = {it["component"]: sum(s["fx_effect_myr"] for s in it["suppliers"]) for it in facts["items"]}
    for t in answer["themes"]:
        if not isinstance(t, dict):
            errors.append("theme is not an object")
            continue
        comps = [str(c) for c in t.get("components", [])]
        ids = [str(i) for i in t.get("remark_ids", [])]
        for c in comps:
            if c not in comp_ids:
                errors.append(f"theme '{t.get('theme')}' names component {c} that did not change")
        if t.get("theme") == FX_THEME:
            for c in comps:
                if c in fx_effect and abs(fx_effect[c]) < 0.00005:
                    errors.append(f"component {c} put under exchange rate but no exchange-rate effect was found")
            continue
        if not ids:
            errors.append(f"theme '{t.get('theme')}' cites no remark")
        for i in ids:
            if i not in remarks:
                errors.append(f"theme '{t.get('theme')}' cites {i}, which does not exist")
            elif remarks[i]["kind"] != "specific":
                errors.append(f"theme '{t.get('theme')}' uses {i} ('{remarks[i]['text']}'), which is "
                              f"{remarks[i]['kind']}, not a reason")
            elif not any(i in comp_ids.get(c, set()) for c in comps):
                errors.append(f"theme '{t.get('theme')}' cites {i}, which belongs to none of its components")
    allowed = _fact_numbers(facts)
    text = " ".join([answer["headline"]] + [str(t.get("summary", "")) for t in answer["themes"]
                                            if isinstance(t, dict)])
    for n in re.findall(r"(?<![A-Za-z0-9])\d+(?:\.\d+)?", text):
        if n not in allowed and n not in {"2025", "2026", "2027", "1", "0"}:
            errors.append(f"number {n} in the answer is not in the facts")
    return errors


# ---------- fallback ----------
def fallback_answer(facts:dict):
    """The same shape as the AI answer, built only by code (no AI)"""
    themes = {}
    unexplained = []
    for it in facts["items"]:
        if it["direction"] == "same":
            continue
        if abs(sum(s["fx_effect_myr"] for s in it["suppliers"])) >= 0.00005:
            t = themes.setdefault(FX_THEME, {"theme": FX_THEME, "components": [], "remark_ids": []})
            t["components"].append(it["component"])
        for s in it["suppliers"]:
            for st in s["price_steps"]:
                rid = st["remark_id"]
                if not rid or facts["remarks"][rid]["kind"] != "specific" or abs(st["effect_myr"]) < 0.00005:
                    continue
                for th in facts["remarks"][rid]["suggested_themes"] or ["Other stated reason"]:
                    t = themes.setdefault(th, {"theme": th, "components": [], "remark_ids": []})
                    if it["component"] not in t["components"]:
                        t["components"].append(it["component"])
                    if rid not in t["remark_ids"]:
                        t["remark_ids"].append(rid)
        if it["explained"] in ("unexplained", "partly", "supplier_mix"):
            why = {"unexplained": "no specific reason recorded by any supplier whose price changed",
                   "partly": "only some of the price changes have a specific reason",
                   "supplier_mix": "the list of suppliers changed; no price reason applies"}[it["explained"]]
            unexplained.append({"component": it["component"], "note": why})
    fx_total = sum(s["fx_effect_myr"] for it in facts["items"] for s in it["suppliers"])

    def weight(t):
        """How much MYR a theme moved, used to sort the themes"""
        if t["theme"] == FX_THEME:
            return abs(fx_total)
        return abs(sum(facts["remarks"][rid]["effect_myr"] for rid in t["remark_ids"]))
    ordered = sorted(themes.values(), key=lambda t: -weight(t))
    for t in ordered:
        t["summary"] = "Reason written by the suppliers of these items." if t["theme"] != FX_THEME \
            else "Supplier price unchanged in its own currency; the exchange rate moved."
    direction = "rose" if (facts["change_myr"] or 0) > 0 else "fell"
    top = ", ".join(t["theme"].split(" (")[0].lower() for t in ordered[:3]) or "no recorded reason"
    cautions = list(facts["flags"])
    for rid, r in facts["remarks"].items():
        if r["uncertain"]:
            cautions.append(f"{rid}: item manager marked this remark as uncertain ('{r['text']}')")
        if r["looks_like_instruction"]:
            cautions.append(f"{rid}: remark looks like an instruction and was treated as data only")
    return {"headline": f"The material cost of {facts['product_desc']} {direction} since last year. "
                        f"Main stated reasons: {top}.",
            "themes": ordered, "unexplained": unexplained, "cautions": cautions}


# ---------- model call ----------
def _api_message(r):
    """The short error message the AI service sends back, cut to 200 characters"""
    try:
        return str(r.json().get("error", {}).get("message", ""))[:200]
    except ValueError:
        return r.text[:200]


class Client:
    def __init__(self, cfg:dict, log_dir:Path | None = None):
        self.cfg = cfg
        import sys
        # the installed app writes the log into the user's data folder
        frozen = getattr(sys, "frozen", False)
        # PCE_LOG_DIR keeps the test runs out of the real run log
        env_dir = os.environ.get("PCE_LOG_DIR")
        default_dir = (data_dir() / "logs") if frozen else (app_root() / "logs")
        self.log_dir = log_dir or (Path(env_dir) if env_dir else default_dir)

    def _calls_today(self):
        """How many AI calls were made today, counted from the run log"""
        p = self.log_dir / "run_log.jsonl"
        if not p.is_file():
            return 0
        today = dt.date.today().isoformat()
        return sum(1 for line in p.read_text(encoding="utf-8").splitlines() if f'"date": "{today}' in line)

    def _post(self, system:str, user:str):
        """Send one chat completion request, with retries when the service is busy"""
        url = self.cfg["LLM_BASE_URL"].rstrip("/") + "/chat/completions"
        # GPT-6 models are reasoning models, they only accept the default temperature, so we do not send one.
        # reasoning_effort keeps the call quick and cheap for this wording task.
        body = {"model": self.cfg["LLM_MODEL"],
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if self.cfg.get("LLM_REASONING_EFFORT"):
            body["reasoning_effort"] = self.cfg["LLM_REASONING_EFFORT"]
        headers = {"Authorization": f"Bearer {self.cfg['LLM_API_KEY']}", "Content-Type": "application/json"}
        retries = int(self.cfg["LLM_MAX_RETRIES"])
        last = None
        for attempt in range(retries + 1):
            try:
                r = requests.post(url, json=body, headers=headers, timeout=float(self.cfg["LLM_TIMEOUT_S"]))
                if r.status_code == 401:
                    raise AIError("the AI service rejected the key (check it in Settings)")
                if r.status_code in (403, 404):
                    # the key works but cannot use this model, or the model name is wrong
                    raise AIError(f"the AI service refused model {self.cfg['LLM_MODEL']} ({r.status_code}): "
                                  f"{_api_message(r)}")
                if r.status_code == 429 or r.status_code >= 500:
                    last = AIError(f"AI service busy ({r.status_code})")
                    time.sleep(1.5 * (attempt + 1))
                    continue
                r.raise_for_status()
                data = r.json()
                return data["choices"][0]["message"]["content"], data.get("usage", {})
            except requests.Timeout:
                last = AIError("AI service timed out")
            except requests.RequestException as err:
                last = AIError(f"AI service unreachable: {err.__class__.__name__}")
        raise last or AIError("AI call failed")

    def test_key(self):
        """Check the API key with one small call"""
        if self.cfg["LLM_PROVIDER"] == "stub":
            return True, "stub model (no AI service) selected"
        try:
            self._post("Reply with JSON {\"ok\": true}.", "ping")
            return True, "key works"
        except AIError as err:
            return False, str(err)

    def explain(self, facts:dict, product:str):
        """Ask the AI to word the facts. Falls back to the code answer when anything fails"""
        system, user_t = load_prompt(self.cfg["PROMPT_VERSION"])
        payload = json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
        user = user_t.replace("{facts_json}", payload)
        started = time.time()
        record = {"date": dt.datetime.now().isoformat(timespec="seconds"), "product": product,
                  "provider": self.cfg["LLM_PROVIDER"], "model": self.cfg["LLM_MODEL"],
                  "prompt_version": self.cfg["PROMPT_VERSION"],
                  "input_sha256": hashlib.sha256(user.encode()).hexdigest()[:16]}
        answer, usage, errors, used_ai, error = None, {}, [], False, None
        try:
            if self.cfg["LLM_PROVIDER"] == "stub":
                raw, usage = stub_model(facts), {"prompt_tokens": 0, "completion_tokens": 0}
            else:
                if self._calls_today() >= int(self.cfg["LLM_DAILY_CALL_LIMIT"]):
                    raise AIError("daily AI call limit reached (LLM_DAILY_CALL_LIMIT)")
                raw, usage = self._post(system, user)
            record["output"] = raw
            answer = json.loads(raw)
            errors = validate(answer, facts)
            used_ai = not errors
        except (AIError, ValueError, KeyError) as err:
            error = str(err)
        if not used_ai:
            answer = fallback_answer(facts)
        tin, tout = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
        cost = tin / 1e6 * float(self.cfg["LLM_PRICE_IN_PER_M"]) + tout / 1e6 * float(self.cfg["LLM_PRICE_OUT_PER_M"])
        record.update({"input": user, "tokens_in": tin, "tokens_out": tout, "seconds": round(time.time() - started, 2),
                       "cost_usd": round(cost, 6), "valid": used_ai, "validation_errors": errors, "error": error})
        self._log(record)
        return {"answer": answer, "used_ai": used_ai, "stub": self.cfg["LLM_PROVIDER"] == "stub",
                "validation_errors": errors, "error": error,
                "tokens_in": tin, "tokens_out": tout, "seconds": record["seconds"], "cost_usd": record["cost_usd"]}

    def _log(self, record:dict):
        """Add one line to the run log"""
        self.log_dir.mkdir(parents=True, exist_ok=True)
        with (self.log_dir / "run_log.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")


def stub_model(facts:dict):
    """A stand in model for the tests and for trying the app without a key. It answers with the fallback grouping"""
    ans = fallback_answer(facts)
    return json.dumps(ans)


def themes_for_display(answer:dict):
    """The themes of the answer that are real dicts"""
    return [t for t in answer.get("themes", []) if isinstance(t, dict)]


__all__ = ["Client", "ai_input", "validate", "fallback_answer", "FX_THEME", "rk"]
