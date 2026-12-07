# Developing

Users install the Windows program (see README). This page is for developers who clone, run, test and build it.

## Requirements
- Anaconda or Miniconda, with Python **3.12**
- Windows cmd commands below. On macOS or Linux, use `export NAME=value` in place of `set NAME=value`.
- The legacy SAP system (Docker) makes the real export files. Without it, the app runs on `sample_data/`.

## Get the code
```cmd
git clone https://github.com/mimr05-dev/price-change-explainer.git
cd price-change-explainer
```
To suggest a change to someone else's copy: fork it on GitHub, clone your fork, then open a pull request.

## Run from source
```cmd
conda create -n pce python=3.12 -y
conda activate pce
pip install -r requirements-dev.txt
copy .env.example .env
set PYTHONPATH=src
python -m pce
```
Put your own key in `.env`. Never share or commit this file. The page opens at `http://127.0.0.1:8765/`.

Set the data folders in `.env` (`EXPORTS_DIR`, `COMPANY_DIR`), or set `USE_SAMPLE_DATA=1`. With the legacy system
running, the folders are `exports` and `company_files` next to its `docker-compose.yml`.

Other commands:
```cmd
python -m pce check --exports ..\legacy\exports --company ..\legacy\company_files
python -m pce clean clean_out --exports ..\legacy\exports --company ..\legacy\company_files
python -m pce explain 200001
```
1. `check` - our costing gives the same figures as SAP's costed BOM
2. `clean` - saves the cleaned and linked data as CSV files
3. `explain` - prints the answer of one product as Markdown

To run without AI (no key, no cost): `set LLM_PROVIDER=stub`.

## Tests
```cmd
set LLM_PROVIDER=stub
python -m pytest -q
ruff check src tests eval
```
The tests never call the AI service. They use a stand in model, and bad stand ins (a made up reason, a vague remark
used as a reason, new numbers, an obeyed prompt injection, a timeout) to prove the checks work.
GitHub Actions runs the same on every push (`.github/workflows/ci.yml`).

## Evaluation
```cmd
python eval/run_eval.py --exports <exports> --company <company_files> --model gpt-6-luna
python eval/run_eval.py --exports <exports> --company <company_files> --model gpt-5.6-luna
```
Each run adds to `logs/run_log.jsonl` and writes `eval/results_<model>.json`. Copy the printed table into
`submission/evaluation.md`.

## Sample data
`sample_data/` is cut from the full legacy folders by a script, never by hand:
```cmd
python sample_data/make_sample.py <full exports folder> <full company_files folder>
```
It keeps products 200001, 200003 and 200006. The evaluation products (200005, 200008, 200009, 200011, 200012) are
not in it.

## Build the Windows installer
Build on Windows (PyInstaller does not build for another system).
```cmd
pip install -r requirements-dev.txt
python -m PyInstaller --noconfirm installer/pce.spec
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DAppVersion=1.0.0 installer\pce.iss
```
1. PyInstaller makes `dist\PriceChangeExplainer\`
2. Inno Setup makes `dist\PriceChangeExplainer-Setup-1.0.0.exe`

Or push a tag: `git tag v1.0.0` then `git push origin v1.0.0`. `.github/workflows/release.yml` builds on a Windows
runner and attaches the installer to the GitHub Release. The installer holds Python, the libraries, the prompts and
the sample data. It has **no key, no `.env`, no company data and no tests**. Test it on a clean Windows PC (or Windows
Sandbox) with no Python installed.

## Working rules
Work on a branch and merge through a pull request. Commit small. Never commit `.env`, installer files, a key or
the company's files. Before every push, both commands must print nothing:
```cmd
git ls-files | findstr /R "\.env$"
git grep -n -I -E "sk-[A-Za-z0-9_-]{20,}"
```
A pull request says what changed and how you checked it.

## Where things live
| To change | Edit |
|---|---|
| The prompt (make a new version file, then set `PROMPT_VERSION`) | `prompts/explain_v1.md` |
| Reading the SAP downloads | `src/pce/sap_exports.py` |
| Reading the Excel price lists (column names, date formats) | `src/pce/price_lists.py` |
| Reading the old product BOM sheets | `src/pce/old_bom.py` |
| Supplier name matching | `src/pce/suppliers.py` |
| The costing rule | `src/pce/costing.py` |
| Comparison, price steps, flags, 2027 outlook | `src/pce/compare.py` |
| Which remarks count as reasons, themes | `src/pce/remarks.py` |
| AI call, validation, fallback, run log | `src/pce/ai.py` |
| The page and first run pop-up | `src/pce/web.py` |
| File limits, formula and injection handling | `src/pce/safety.py` |
| Settings (env first, then settings.json) | `src/pce/config.py` |
| Installer | `installer/pce.spec`, `installer/pce.iss`, `.github/workflows/release.yml` |
