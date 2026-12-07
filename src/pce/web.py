"""
This is the local web page for procurement. It only answers on 127.0.0.1.

Pages:
1. /            - every product with last year's and today's material cost
2. /product/ID  - the comparison straight away, then the AI answer (or the answer without AI)
3. /settings    - the first run pop-up: AI key (tested), model, the two data folders, or the sample data
"""
import json
import threading
from pathlib import Path

from flask import Flask, Response, abort, jsonify, redirect, render_template_string, request, url_for

from . import ai as ai_mod
from . import answer as ans
from . import config, pipeline

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024   # only the settings form posts, there are no uploads

_state = {"ds": None, "key": None, "error": None}
_lock = threading.Lock()


# ---------- security ----------
@app.before_request
def local_only():
    """Refuse any request that is not from this computer, and any post without the form token"""
    if request.remote_addr not in ("127.0.0.1", "::1"):
        abort(403)
    host = (request.host or "").split(":")[0]
    # a page on another site that points its name at 127.0.0.1 is refused here
    if host not in ("127.0.0.1", "localhost"):
        abort(403)
    if request.method == "POST" and request.headers.get("X-Requested-With") != "pce" and \
            request.form.get("csrf") != _csrf():
        abort(403)


@app.after_request
def headers(resp:Response):
    """Security headers on every answer"""
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                               "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


# one random form token for each run of the app
_CSRF = __import__("secrets").token_urlsafe(16)


def _csrf():
    return _CSRF


# ---------- data ----------
def dataset(force:bool = False):
    """Load the data once and keep it until the folders change or reload is pressed"""
    cfg = config.load()
    exp, comp = config.data_folders(cfg)
    key = (str(exp), str(comp))
    with _lock:
        if force or _state["ds"] is None or _state["key"] != key:
            try:
                _state["ds"] = pipeline.load(exp, comp)
                _state["key"], _state["error"] = key, None
            except Exception as err:   # show a readable message instead of crashing
                _state["ds"], _state["error"] = None, f"{err.__class__.__name__}: {err}"
        return _state["ds"], _state["error"]


def describe_folder(path:str, kind:str):
    """Check a data folder has the files we need. Return (ok, message)"""
    p = Path(path)
    if not path or not p.is_dir():
        return False, "folder not found"
    if kind == "exports":
        found = [f for f in ("SAP_EXPORT_COSTED_BOM.csv", "SAP_EXPORT_PRICE_CONDITIONS.csv", "SAP_EXPORT_BOM.csv",
                             "SE16_LFA1.txt", "SE16_MARA.txt", "SE16_TCURR.txt") if (p / f).is_file()]
        ok = len(found) == 6
        return ok, f"found {len(found)} of 6 SAP download files" + ("" if ok else " (need all 6)")
    pls = list((p / "price_lists").glob("*.xlsx")) if (p / "price_lists").is_dir() else []
    obs = list((p / "Old Product Bom").glob("*.xlsx")) if (p / "Old Product Bom").is_dir() else []
    ok = bool(pls) and bool(obs)
    return ok, f"found {len(pls)} price lists and {len(obs)} old product BOM sheets"


# ---------- pages ----------
BASE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{{ title }} - Price change explainer</title>
<style>
:root{--ink:#1d2433;--muted:#5b6476;--line:#d9dee8;--bg:#f6f7fb;--up:#b42318;--down:#067647;--accent:#1f4fd1}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,Segoe UI,Arial,sans-serif;color:var(--ink);background:var(--bg)}
header{background:#fff;border-bottom:1px solid var(--line);padding:10px 20px;display:flex;gap:16px;align-items:center}
header b{font-size:16px}header nav a{margin-right:12px}a{color:var(--accent)}
main{max-width:1100px;margin:0 auto;padding:20px}.card{background:#fff;border:1px solid var(--line);border-radius:8px;padding:16px;margin:12px 0}
table{border-collapse:collapse;width:100%;background:#fff}th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}.up{color:var(--up)}.down{color:var(--down)}
.muted{color:var(--muted)}.pill{display:inline-block;padding:1px 8px;border-radius:10px;background:#eef1f7;font-size:12px}
.warn{background:#fff6e5;border-color:#f5c26b}.err{background:#fdecec;border-color:#f3a5a5}
blockquote{margin:4px 0 4px 0;padding:4px 10px;border-left:3px solid var(--accent);background:#f2f5fd}
button,input,select{font:inherit}button{padding:6px 14px;border-radius:6px;border:1px solid var(--accent);background:var(--accent);color:#fff;cursor:pointer}
button.secondary{background:#fff;color:var(--accent)}button:disabled{opacity:.5;cursor:not-allowed}
input[type=text],input[type=password]{width:100%;padding:6px 8px;border:1px solid var(--line);border-radius:6px}
label{display:block;font-weight:600;margin-top:10px}:focus-visible{outline:3px solid #f59e0b;outline-offset:2px}
.spin{display:inline-block;width:14px;height:14px;border:2px solid #c7d2fe;border-top-color:var(--accent);border-radius:50%;animation:s 1s linear infinite}
@keyframes s{to{transform:rotate(360deg)}}@media(max-width:700px){.hide-sm{display:none}}
</style></head><body><header><b>Price change explainer</b><nav><a href="/">Products</a><a href="/settings">Settings</a></nav>
<span class="muted" style="margin-left:auto">Scenario 1 &middot; reads SAP downloads and Excel files only</span></header>
<main>{{ body|safe }}</main></body></html>"""


def page(title:str, body:str):
    return render_template_string(BASE, title=title, body=body)


@app.get("/")
def home():
    cfg = config.load()
    if not config.is_configured(cfg):
        return redirect(url_for("settings"))
    ds, err = dataset()
    if err:
        return page("Error", render_template_string(
            '<div class="card err"><b>The data could not be read.</b><p>{{ e }}</p>'
            '<p><a href="/settings">Check the folders in Settings</a></p></div>', e=err))
    from .compare import build_report
    rows = []
    for pid, desc in ds.products():
        try:
            r = build_report(ds, pid)
            rows.append(r)
        except Exception as err:   # show the error on that product's row
            rows.append({"product": pid, "product_desc": desc, "error": str(err)})
    body = render_template_string("""
<h1>Products</h1>
<p class="muted">Today's cost from SAP ({{ ds.costing_date }}), last year's from the Old Product Bom sheets.
{% if cfg.USE_SAMPLE_DATA == '1' %}<span class="pill">sample data</span>{% endif %}
{% if not ds.reproduction.ok %}<span class="pill">re-costing check failed: see data issues</span>
{% else %}<span class="pill">re-costing reproduces SAP: {{ ds.reproduction.lines_checked }} lines</span>{% endif %}</p>
{% if ds.problems %}<div class="card warn"><b>Files that could not be read</b><ul>{% for p in ds.problems %}<li>{{ p }}</li>{% endfor %}</ul></div>{% endif %}
<table><thead><tr><th>Product</th><th class="n">Last year MYR</th><th class="n">Today MYR</th><th class="n">Change</th>
<th class="n hide-sm">Items up / down</th></tr></thead><tbody>
{% for r in rows %}<tr><td><a href="/product/{{ r.product }}">{{ r.product }} {{ r.product_desc }}</a></td>
{% if r.error %}<td colspan="4" class="up">{{ r.error }}</td>{% else %}
<td class="n">{{ '%.4f'|format(r.old_material_cost) if r.old_material_cost is not none else 'n/a' }}</td>
<td class="n">{{ '%.4f'|format(r.new_material_cost) }}</td>
<td class="n {{ 'up' if (r.change_myr or 0) > 0 else 'down' }}">{% if r.change_myr is not none %}{{ '%+.4f'|format(r.change_myr) }} ({{ '%+.2f'|format(r.change_pct) }}%){% else %}n/a{% endif %}</td>
<td class="n hide-sm">{{ r.items_up }} / {{ r.items_down }}</td>{% endif %}</tr>{% endfor %}
</tbody></table>
<form method="post" action="/reload"><input type="hidden" name="csrf" value="{{ csrf }}"><p><button class="secondary">Re-read the files</button></p></form>
""", rows=rows, ds=ds, cfg=cfg, csrf=_csrf())
    return page("Products", body)


@app.post("/reload")
def reload():
    dataset(force=True)
    return redirect(url_for("home"))


@app.get("/product/<pid>")
def product(pid:str):
    if not pid.isdigit() or len(pid) > 18:
        abort(404)
    ds, err = dataset()
    if err or ds is None:
        return redirect(url_for("home"))
    from .compare import build_report
    try:
        r = build_report(ds, pid.lstrip("0"))
    except KeyError:
        abort(404)
    body = render_template_string(PRODUCT_TEMPLATE, r=r, csrf=_csrf())
    return page(r["product_desc"], body)


PRODUCT_TEMPLATE = """
<p><a href="/">&larr; All products</a></p>
<h1>{{ r.product_desc }} <span class="muted">({{ r.product }})</span></h1>
<div class="card"><b>Material cost:</b> {{ '%.4f'|format(r.old_material_cost or 0) }} MYR on {{ r.old_costing_date }}
&rarr; {{ '%.4f'|format(r.new_material_cost) }} MYR on {{ r.new_costing_date }}:
<b class="{{ 'up' if (r.change_myr or 0) > 0 else 'down' }}">{{ '%+.4f'|format(r.change_myr or 0) }} MYR
({{ '%+.2f'|format(r.change_pct or 0) }}%)</b>. {{ r.items_up }} items up, {{ r.items_down }} down,
{{ r.items_total - r.items_changed }} unchanged.</div>

<div id="answer" class="card" aria-live="polite"><span class="spin" aria-hidden="true"></span>
 Writing the explanation from this year's supplier remarks&hellip; (up to 30 seconds)</div>

<h2>Item by item</h2>
<table><thead><tr><th>Item</th><th>Component</th><th class="n">Last year</th><th class="n">Today</th><th class="n">Change</th>
<th class="n hide-sm">Share</th><th class="hide-sm">Explained</th></tr></thead><tbody>
{% for it in r["items"] %}<tr><td>{{ it.item_no }}</td><td>{{ it.component }} {{ it.desc }}</td>
<td class="n">{{ '%.4f'|format(it.old_value) if it.old_value is not none else 'new' }}</td>
<td class="n">{{ '%.4f'|format(it.new_value) if it.new_value is not none else 'removed' }}</td>
<td class="n {{ 'up' if it.delta > 0 else ('down' if it.delta < 0 else '') }}">{{ '%+.4f'|format(it.delta) }}</td>
<td class="n hide-sm">{{ '%.1f%%'|format(it.share_of_change) if it.share_of_change is not none else '' }}</td>
<td class="hide-sm"><span class="pill">{{ it.explained.replace('_',' ') }}</span></td></tr>{% endfor %}
</tbody></table>
<p><a href="/product/{{ r.product }}/download.md">Download the answer (Markdown)</a> &middot;
<a href="/product/{{ r.product }}/download.json">Download the data (JSON)</a></p>
<script>
fetch('/api/explain/{{ r.product }}', {method:'POST', headers:{'X-Requested-With':'pce'}})
 .then(r => r.ok ? r.text() : Promise.reject(r.status))
 .then(html => { document.getElementById('answer').innerHTML = html; })
 .catch(e => { document.getElementById('answer').innerHTML =
   '<b>The explanation could not be produced.</b> The comparison below is still correct. (' + e + ')'; });
</script>
"""

ANSWER_TEMPLATE = """
{% set r = v.report %}
<p><span class="pill">{% if v.stub %}Stand-in model, AI is switched off{% elif v.used_ai %}AI answer, every reason checked against the files{% else %}Answer built without AI{% endif %}</span>
{% if not v.used_ai and v.error %}<span class="muted"> &mdash; AI not used: {{ v.error }}</span>{% endif %}
{% if not v.used_ai and v.validation_errors %}<span class="muted"> &mdash; the AI answer failed the checks, so it was not shown</span>{% endif %}</p>
<p style="font-size:17px"><b>{{ v.answer.headline }}</b></p>
<p>Explained by recorded reasons and exchange rates: <b>{{ '%+.4f'|format(v.explained_myr) }} MYR</b>.
Not explained by any recorded reason: <b>{{ '%+.4f'|format(v.unexplained_myr) }} MYR</b>.</p>
<h2>Reasons by theme</h2>
{% for t in v.themes %}<div class="card"><h3 style="margin:0">{{ t.theme }}
<span class="{{ 'up' if t.delta > 0 else 'down' }}">{{ '%+.4f'|format(t.delta) }} MYR</span></h3>
<p class="muted">{{ t.summary }}</p>
<ul>{% for it in t["items"] %}<li>{{ it.component }} {{ it.desc }}: {{ '%+.4f'|format(it.delta) }} MYR from this theme
 (item total {{ '%+.4f'|format(it.item_delta) }})</li>{% endfor %}</ul>
{% for q in t.quotes %}<blockquote>&ldquo;{{ q.text }}&rdquo; {% if q.uncertain %}<span class="pill">marked uncertain</span>{% endif %}
<span class="muted">&mdash; {{ q.supplier }}, effective {{ q.effective }}, {{ '%+.4f'|format(q.effect) }} MYR.
Source: {{ q.file }}, sheet &lsquo;{{ q.sheet }}&rsquo;, row {{ q.row }}</span></blockquote>{% endfor %}
</div>{% else %}<p>No recorded supplier reason applies to this change.</p>{% endfor %}
{% if v.unexplained %}<h2>Changes no supplier reason accounts for</h2>
{% for u in v.unexplained %}<div class="card warn"><b>{{ u.component }} {{ u.desc }}</b>:
{{ '%+.4f'|format(u.unexplained_myr) }} MYR of {{ '%+.4f'|format(u.delta) }} MYR has no recorded reason. {{ u.note }}
{% for q in u.quotes %}<blockquote>&ldquo;{{ q.text }}&rdquo; <span class="pill">{{ q.label }}</span>
<span class="muted">&mdash; {{ q.supplier }}, {{ '%+.4f'|format(q.effect) }} MYR. {{ q.file }}{% if q.sheet %}, sheet &lsquo;{{ q.sheet }}&rsquo;, row {{ q.row }}{% endif %}</span></blockquote>{% endfor %}
</div>{% endfor %}{% endif %}
{% if v.answer.cautions or flags %}<div class="card warn"><b>Check before you rely on this</b><ul>
{% for c in v.answer.cautions %}<li>{{ c }}</li>{% endfor %}{% for c, f in flags %}<li>{{ c }}: {{ f }}</li>{% endfor %}</ul></div>{% endif %}
{% set o = r.outlook_2027 %}{% if o.quotes %}<h2>Next year: quotes received for 2027</h2>
<p>If all 2027 quotes apply (at today's exchange rates): <b>{{ '%+.4f'|format(o.projected_change_myr) }} MYR</b> per product.</p>
<table><thead><tr><th>Component</th><th>Supplier</th><th class="n">Today</th><th class="n">2027 quote</th><th>Remark</th></tr></thead><tbody>
{% for q in o.quotes %}<tr><td>{{ q.component }} {{ q.desc }}</td><td>{{ q.name }}{% if q.flag %} <span class="pill">{{ q.flag }}</span>{% endif %}</td>
<td class="n">{% if q.current_price is not none %}{{ q.currency }} {{ q.current_price }}{% else %}new supplier{% endif %}</td>
<td class="n">{% if q.no_reply %}<span class="pill">no reply yet</span>{% else %}{{ q.quoted_currency }} {{ q.quoted_price }}{% endif %}</td>
<td>{{ q.remark or '(blank)' }} <span class="muted">{{ q.source }}</span></td></tr>{% endfor %}</tbody></table>{% endif %}
<p class="muted">{{ 'AI time %.1f s, %d tokens in, %d out, about USD %.5f'|format(v.seconds, v.tokens_in, v.tokens_out, v.cost_usd) }}</p>
"""


def _flags(r:dict):
    """Every data issue of the items and suppliers, with the component number"""
    return [(it["component"], f) for it in r["items"] for f in it["flags"]] + \
        [(it["component"], f) for it in r["items"] for s in it["suppliers"] for f in s["flags"]]


# the last answer of each product, used for the downloads
_answers = {}


def _explain(pid:str):
    """Build the answer of one product and keep it for the downloads"""
    ds, err = dataset()
    if ds is None:
        raise RuntimeError(err or "no data")
    v = ans.view(ans.explain(ds, pid))
    _answers[pid] = v
    return v


@app.post("/api/explain/<pid>")
def api_explain(pid:str):
    if not pid.isdigit():
        abort(404)
    try:
        v = _explain(pid.lstrip("0"))
    except KeyError:
        abort(404)
    return render_template_string(ANSWER_TEMPLATE, v=v, flags=_flags(v["report"]))


@app.get("/product/<pid>/download.<fmt>")
def download(pid:str, fmt:str):
    if not pid.isdigit() or fmt not in ("md", "json"):
        abort(404)
    v = _answers.get(pid) or _explain(pid)
    if fmt == "md":
        return Response(ans.to_markdown(v), mimetype="text/markdown",
                        headers={"Content-Disposition": f"attachment; filename=price_change_{pid}.md"})
    return Response(json.dumps({k: v[k] for k in ("report", "answer", "used_ai")}, indent=2, default=str),
                    mimetype="application/json",
                    headers={"Content-Disposition": f"attachment; filename=price_change_{pid}.json"})


# ---------- settings and first run ----------
SETTINGS_TEMPLATE = """
<h1>{{ 'Welcome: first-time setup' if first else 'Settings' }}</h1>
<div class="card">
<form method="post" action="/settings" id="f"><input type="hidden" name="csrf" value="{{ csrf }}">
<label for="key">AI service key (your own; your AI account is charged)</label>
<input type="password" id="key" name="LLM_API_KEY" autocomplete="off" placeholder="{{ masked or 'paste your key' }}">
<p class="muted">Get a key from your AI provider, for example <a href="https://platform.openai.com/api-keys" target="_blank" rel="noopener">platform.openai.com/api-keys</a>.
The key is saved only on this computer, in {{ path }}. It is never shown again in full.</p>
<button type="button" class="secondary" id="test">Test key</button> <span id="testmsg" role="status"></span>
<details><summary>Advanced</summary>
<label for="model">Model</label><input type="text" id="model" name="LLM_MODEL" value="{{ cfg.LLM_MODEL }}">
<label for="url">AI service address (OpenAI-compatible)</label><input type="text" id="url" name="LLM_BASE_URL" value="{{ cfg.LLM_BASE_URL }}">
<label for="prov">Provider</label><select id="prov" name="LLM_PROVIDER">
<option value="openai" {% if cfg.LLM_PROVIDER=='openai' %}selected{% endif %}>AI service</option>
<option value="stub" {% if cfg.LLM_PROVIDER=='stub' %}selected{% endif %}>No AI (answers built by the program only)</option></select>
</details>
<label for="exp">Folder with the SAP export files</label>
<input type="text" id="exp" name="EXPORTS_DIR" value="{{ cfg.EXPORTS_DIR }}" placeholder="e.g. C:\\legacy-sap\\exports">
<button type="button" class="secondary" data-pick="exp">Browse&hellip;</button> <span id="exp-msg" role="status"></span>
<label for="comp">Folder with the company's Excel files (price_lists and Old Product Bom)</label>
<input type="text" id="comp" name="COMPANY_DIR" value="{{ cfg.COMPANY_DIR }}" placeholder="e.g. C:\\legacy-sap\\company_files">
<button type="button" class="secondary" data-pick="comp">Browse&hellip;</button> <span id="comp-msg" role="status"></span>
<input type="hidden" name="USE_SAMPLE_DATA" id="sample" value="{{ cfg.USE_SAMPLE_DATA }}">
<p><button type="button" class="secondary" id="usesample">Use sample data instead</button> <span id="sample-msg">{% if cfg.USE_SAMPLE_DATA=='1' %}Sample data selected.{% endif %}</span></p>
<p><button id="save" {% if first %}disabled{% endif %}>Save and start</button></p>
{% if msg %}<p class="up" role="alert">{{ msg }}</p>{% endif %}
</form></div>
<script>
const H = {'X-Requested-With':'pce','Content-Type':'application/json'};
let keyOk = {{ 'true' if not first else 'false' }};
let dataOk = {{ 'true' if (cfg.USE_SAMPLE_DATA=='1' or (cfg.EXPORTS_DIR and cfg.COMPANY_DIR)) else 'false' }};
function upd(){ document.getElementById('save').disabled = !(keyOk && dataOk); }
document.getElementById('test').onclick = async () => {
  const m = document.getElementById('testmsg'); m.textContent = 'Testing...';
  const r = await fetch('/api/test-key', {method:'POST', headers:H, body: JSON.stringify({
     key: document.getElementById('key').value, model: document.getElementById('model').value,
     url: document.getElementById('url').value, provider: document.getElementById('prov').value})});
  const j = await r.json(); m.textContent = j.message; keyOk = j.ok; upd(); };
async function check(id, kind){ const v = document.getElementById(id).value;
  const r = await fetch('/api/check-folder', {method:'POST', headers:H, body: JSON.stringify({path:v, kind:kind})});
  const j = await r.json(); document.getElementById(id+'-msg').textContent = j.message; return j.ok; }
async function both(){ const a = await check('exp','exports'); const b = await check('comp','company');
  dataOk = (a && b) || document.getElementById('sample').value === '1'; upd(); }
document.getElementById('exp').onchange = both; document.getElementById('comp').onchange = both;
document.querySelectorAll('[data-pick]').forEach(b => b.onclick = async () => {
  const r = await fetch('/api/pick-folder', {method:'POST', headers:H, body:'{}'}); const j = await r.json();
  if (j.path) { document.getElementById(b.dataset.pick).value = j.path; document.getElementById('sample').value='0'; both(); } });
document.getElementById('usesample').onclick = () => { document.getElementById('sample').value = '1';
  document.getElementById('sample-msg').textContent = 'Sample data selected (3 fictional products).'; dataOk = true; upd(); };
document.getElementById('prov').onchange = () => { if (document.getElementById('prov').value === 'stub') { keyOk = true; upd(); } };
</script>
"""


@app.get("/settings")
def settings():
    cfg = config.load()
    first = not config.is_configured(cfg)
    return page("Settings", render_template_string(
        SETTINGS_TEMPLATE, cfg=cfg, first=first, masked=config.masked(cfg["LLM_API_KEY"]),
        path=str(config.settings_path()), csrf=_csrf(), msg=request.args.get("msg", "")))


@app.post("/settings")
def save_settings():
    """Save the settings form. A wrong data folder sends the user back with the reason"""
    f = request.form
    values = {k: f.get(k, "").strip() for k in ("LLM_MODEL", "LLM_BASE_URL", "LLM_PROVIDER", "EXPORTS_DIR",
                                                  "COMPANY_DIR", "USE_SAMPLE_DATA")}
    if f.get("LLM_API_KEY", "").strip():
        values["LLM_API_KEY"] = f["LLM_API_KEY"].strip()
    if values["USE_SAMPLE_DATA"] != "1":
        for k, kind in (("EXPORTS_DIR", "exports"), ("COMPANY_DIR", "company")):
            ok, why = describe_folder(values[k], kind)
            if not ok:
                return redirect(url_for("settings", msg=f"{k.replace('_', ' ').title()}: {why}"))
    config.save({k: v for k, v in values.items() if k in config.DEFAULTS})
    dataset(force=True)
    return redirect(url_for("home"))


@app.post("/api/test-key")
def api_test_key():
    """Test the key typed in the form before it is saved"""
    j = request.get_json(silent=True) or {}
    cfg = config.load()
    cfg.update({"LLM_PROVIDER": j.get("provider") or cfg["LLM_PROVIDER"],
                "LLM_MODEL": j.get("model") or cfg["LLM_MODEL"], "LLM_BASE_URL": j.get("url") or cfg["LLM_BASE_URL"]})
    if j.get("key"):
        cfg["LLM_API_KEY"] = j["key"]
    if cfg["LLM_PROVIDER"] != "stub" and not cfg["LLM_API_KEY"]:
        return jsonify(ok=False, message="Paste a key first.")
    ok, msg = ai_mod.Client(cfg).test_key()
    return jsonify(ok=ok, message=("Key works." if ok else f"Key test failed: {msg}"))


@app.post("/api/check-folder")
def api_check_folder():
    j = request.get_json(silent=True) or {}
    ok, msg = describe_folder(str(j.get("path", ""))[:500], "exports" if j.get("kind") == "exports" else "company")
    return jsonify(ok=ok, message=msg)


@app.post("/api/pick-folder")
def api_pick_folder():
    """Open the Windows folder picker"""
    try:
        import tkinter
        from tkinter import filedialog
        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askdirectory()
        root.destroy()
    except Exception:
        path = ""
    return jsonify(path=path or "")


@app.get("/api/health")
def health():
    ds, err = dataset()
    return jsonify(status="ok" if ds else "degraded", data_loaded=ds is not None,
                   reproduction_ok=bool(ds and ds.reproduction.get("ok")), error=err)
