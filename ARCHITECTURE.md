# Architecture and data flow

![Architecture and data flow](docs/architecture.png)

## What comes from the legacy system (read only) and what is new

| Source | File | Used for |
|---|---|---|
| SAP download | `SAP_EXPORT_COSTED_BOM.csv` | today's BOM, unit costs and the material cost subtotal per product (the "new BOM") |
| SAP download | `SAP_EXPORT_PRICE_CONDITIONS.csv` | every supplier price with its validity: which suppliers count, and each price step this year |
| SAP download | `SE16_TCURR.txt` | exchange rates (dates stored as 99999999 minus the date) |
| SAP download | `SE16_LFA1.txt`, `SE16_MARA.txt` | vendor and material names, for matching |
| SAP download | `SAP_EXPORT_BOM.csv` | BOM structure (read and cleaned; the costed BOM holds the same lines) |
| Company file | `price_lists/PriceList_*.xlsx` | supplier remarks (the reasons), 4-decimal prices, 2027 quotes |
| Company file | `Old Product Bom/OldBOM_FY2025_*.xlsx` | last year's frozen cost per item and per supplier, and the rates used |
| **New** | `src/pce/*` | cleaning, linking, comparison, AI wording, the local page |
| **New** | `logs/run_log.jsonl` (installed: `%APPDATA%\PriceChangeExplainer\logs`) | one line per AI call |

The program never connects to the legacy database and never writes to the legacy folders.

## From the files to one answer, step by step

| Step | What happens | File |
|---|---|---|
| 1 | Read the SAP downloads: skip titles, repeated page headers and subtotal lines; convert `1.234,50-`, `dd.mm.yyyy`, 18-digit numbers | `sap_exports.py` |
| 2 | Read each price list: find the header row by column names, carry suppliers down merged cells, parse every date format, `"MYR 8.14"`, `pc`; keep file, sheet, row | `price_lists.py` |
| 3 | Read each old BOM sheet: item rows and supplier sub-rows, totals, FX sheet | `old_bom.py` |
| 4 | Match supplier names to SAP vendors (exact, unique prefix, close spelling); flag the rest | `suppliers.py` |
| 5 | Re-cost every line and compare with SAP's costed BOM (must match exactly) | `pipeline.py`, `costing.py` |
| 6 | Compare new vs old per item; per supplier split the change into SAP price steps (each tied to its price-list row and remark) and an exchange-rate effect; classify remarks; flag conflicts; 2027 outlook | `compare.py`, `remarks.py` |
| 7 | Send the minimal facts to the AI (no file paths); validate the reply; else build the same answer in code | `ai.py`, `prompts/explain_v1.md` |
| 8 | Show the answer with every quote's file, sheet and row; downloads as Markdown or JSON | `answer.py`, `web.py` |

## Where the AI is called, what is sent, how the answer is checked
- **Where:** `ai.Client.explain`, only on the local program side (never in the browser), with a timeout (30 s),
  retries with back-off for busy errors, and a daily call limit.
- **What is sent:** product, old and new cost, changed items with their amounts, per supplier the price steps and
  FX effect, and for each remark its text, kind (specific / vague / no_change / none / suspicious), whether it is
  marked uncertain, and suggested themes. No file names, no key, no personal data.
- **Checks on the reply:** valid JSON in the agreed shape; every cited remark id exists, belongs to an item in the
  same theme and is `specific`; components named have really changed; the exchange-rate theme only holds items with
  an FX effect; no number that is not in the facts. Any failure: the answer built by code is shown instead, and the
  log records why.
- The quotes, amounts and sources on the page always come from the code, never from the AI's text.

## Two layouts

| | Running from source | Installed (Windows) |
|---|---|---|
| Start | `python -m pce` | Start menu shortcut (console window; closing it stops the program) |
| Runtime | your Python 3.12 + `requirements.txt` | bundled by PyInstaller |
| Settings | `.env` / environment variables, then settings.json | `%APPDATA%\PriceChangeExplainer\settings.json` from the first-run pop-up |
| Data folders | `EXPORTS_DIR`, `COMPANY_DIR`, or `sample_data/` | chosen in the pop-up, or the bundled sample |
| Run log | `logs/run_log.jsonl` | `%APPDATA%\PriceChangeExplainer\logs\run_log.jsonl` |
| Address | `http://127.0.0.1:8765/` (next free port if busy) | same |
