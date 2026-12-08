# Price change explainer (Scenario 1)

**Author:** Mohamed Irsshad bin Mohamed Ridzuan · Capstone 1 · Licence: [MIT](LICENSE)

## Which scenario fits you?
This is **Scenario 1**: the company does not change how it works. Suppliers keep emailing prices and the item
manager keeps the Excel price lists, and this tool finds the reasons behind a price change.
If your company is **ready to adopt a new supplier price submission system**, go to
[Price change explainer extended](https://github.com/mimr05-dev/price-change-explainer-extended) (Scenario 2).

## Problem
Randicor Epic Sdn Bhd builds each finished product from 15 to 20 purchased items, most bought from several local
and overseas suppliers. When a product's cost goes up, distributors ask **why**. Today a procurement officer has to
download the new BOM from SAP, compare it by hand with last year's frozen costing sheet in `Old Product Bom`, find
the items that changed, then open each item's Excel price list and read the 2026 supplier remarks. That takes most
of an hour per question, and the SAP screens have no field for the reason of a price change.

**"Fast" means:** pick a product and, in under a minute, see which items went up or down, how much each one
contributes, and the reason each supplier wrote down, each quoted word for word with the file, sheet and row
it came from. Where no reason was written, the tool says so instead of guessing.

## What it does
1. **Cleans** the SAP downloads (page headers, subtotal lines, comma decimals, trailing minus, 18-digit numbers,
   inverted TCURR dates) and the four different Excel price-list layouts (merged cells, mixed date formats,
   `"MYR 8.14"` typed as text, `pc` in the Per column, yellow "no reply yet" rows), without editing any source file.
2. **Links** every item to its suppliers (names like "Ho Chi" or "Taipei Thermal" are matched to SAP vendor
   numbers; names SAP does not know are flagged, not dropped) and to each supplier's remarks.
3. **Re-costs** every BOM line from the exports and checks that it reproduces SAP's costed BOM exactly (214 of 214
   lines). The SAP price export rounds prices to 2 decimals; SAP costs with 4, so the tool uses the price-list
   price when it rounds to SAP's figure.
4. **Compares** today's costed BOM with last year's sheet: items up and down, the share of the change, and for each
   supplier every SAP price step this year tied to the remark written for that step, plus the exchange-rate effect.
   The amounts add up exactly to the product's change.
5. **Explains** with AI: the model only groups and words the reasons. It receives the computed facts, cites remark
   ids, and its answer is checked: every cited remark must exist, belong to that item and be a real reason (not
   blank, vague, "no change" or an instruction); no new numbers. If a check fails, or the AI is slow or down,
   the same answer is built by code (no AI).
6. **Shows** one answer per product: headline, reasons by theme with quotes and sources, changes no reason
   accounts for, data issues to check, and the 2027 quotes already received (what is likely to change next).

## Install and use (user copy)
1. **Download** `PriceChangeExplainer-Setup-<version>.exe` from the
   [Releases page](https://github.com/mimr05-dev/price-change-explainer/releases).
2. **Run it.** Windows may say "Windows protected your PC" because the installer is not code-signed: click
   **More info**, then **Run anyway**. Click Next, then Finish. (Tested on my own Windows 11 computer.)
3. **Open** "Price Change Explainer" from the Start menu or the desktop. A small window opens (closing it stops the
   program) and your browser opens the page.
4. **First time only:** paste your AI key and press **Test key**; choose the folder with the SAP export files and
   the folder with the company's Excel files (or press **Use sample data**); press **Save and start**.

   ![First-run setup](docs/first_run.png)
5. **Use it:** choose a product. The comparison appears at once; the explanation follows within 30 seconds.

**Your key, your cost.** The key is yours and the AI service bills your account: about **USD 0.0015 per question**
with gpt-6-luna (see [cost estimate](submission/cost_estimate.md)). The key is stored only on your computer in
`%APPDATA%\PriceChangeExplainer\settings.json` and is never shown again in full.

**Your data** stays where it is: the program only reads the two folders you chose. Settings and the run log live in
`%APPDATA%\PriceChangeExplainer`. **Uninstall** from Windows Settings, Apps; you are asked whether to remove your
data too (default: keep it).

**Sample data:** products 200001 RICE COOKER 1.8L, 200003 ELECTRIC KETTLE 1.7L and 200006 STANDING FAN 16IN.
Try first: *"Why did the RICE COOKER 1.8L cost more this year?"* (open 200001).

**Troubleshooting**
| Problem | What to do |
|---|---|
| The page does not open | Look at the small window: it prints the address (for example `http://127.0.0.1:8765/`). Open it in your browser. |
| Key rejected | Settings, paste the key again, Test key. Check the key has credit with your AI provider. The comparison still works without AI. |
| Port in use | Nothing to do: the program picks the next free port and prints it. |
| Folder not accepted | The SAP folder must hold all 6 download files; the company folder must hold `price_lists` and `Old Product Bom`. |

## Demo video


https://github.com/user-attachments/assets/2e44092a-869a-43bb-9496-901af4d71159



*(About 2 minutes: re-costing check, installing from the release, first-run setup, the comparison, the AI answer
with its sources, and the hard case of blank or vague supplier remarks.)*

## Architecture
![Architecture and data flow](docs/architecture.png)

Details in [ARCHITECTURE.md](ARCHITECTURE.md).

## Run from source (developers)
See [DEVELOPING.md](DEVELOPING.md). In short (Python 3.12, PowerShell):
```powershell
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env   # put your key in .env
$env:PYTHONPATH="src"; python -m pce
```

## Example
`python -m pce explain 200001` on the full data (no AI, same structure as the AI answer):

> Material cost 58.0214 MYR (2025-12-31) -> 61.6005 MYR (2026-12-01): **+3.5791 MYR (+6.17%)**. 11 items up, 4 down.
> Explained by recorded reasons and exchange rates: +3.1324 MYR. Not explained by any recorded reason: +0.4467 MYR.
> *Import duty / tax* ... "Duty up, shared 50/50": Guangzhou Pearl, effective 2026-04-01; source
> PriceList_100009_INNER_POT_STAINLESS_304.xlsx, sheet 'PRICE LIST', row 20 ...
> *Changes no supplier reason accounts for:* 100012 COPPER HEATING COIL 1500W: -0.6568 MYR, all three suppliers' remarks blank.

## Time saved
One question: "why did product X cost more?", for a product with 15 to 19 items of which about 15 changed price,
with 2 to 4 suppliers each. "Before" minutes are my estimate of the manual steps in the brief; "after" was measured
on the prototype (file loading 1.5 s, comparison 0.2 s, AI answer up to 30 s; reading the answer timed by hand).

| Step | Before implementation (minutes) | After implementation (minutes) |
| --- | --- | --- |
| Download the new BOM from SAP (EXPORT screen) | 3 | 1 (re-create downloads, still needed) |
| Find and open last year's Old Product Bom sheet | 2 | 0 |
| Compare the two BOMs line by line, find items up and down | 15 | 0.1 (automatic) |
| Open each changed item's price list (about 15 files) | 10 | 0 |
| Read the 2026 remarks of every supplier, match them to the price changes | 20 | 0.5 (AI answer) |
| Work out each item's contribution and write the reply | 10 | 3 (read, check sources, copy) |
| **Total** | **60** | **4.6** |

Time saved: **about 55 minutes (92%)** per question. Assumptions: an experienced officer, files at hand, no
interruptions. Measured on my own computer with gpt-6-luna: the AI answer for RICE COOKER 1.8L took 6.2 s
(7,256 tokens in, 988 out, USD 0.0012).

## Cost estimate
Measured on the evaluation run: about 8,600 input and 1,300 output tokens per question (output includes the model's
reasoning tokens), **USD 0.0015 per question** with gpt-6-luna, about **USD 0.76 a month** at 500 questions.
Details: [submission/cost_estimate.md](submission/cost_estimate.md).

## Evaluation
8 test questions with known answers on 5 products **not used while building**, including blank reasons, vague
reasons, several suppliers, a price decrease, an exchange-rate effect, a conflicting price, an unknown supplier and
a hidden instruction. With gpt-6-luna: **11/11 reasons found, 0 made up, 8/8 questions passed**. gpt-5.6-luna, the
comparison model, passed 7/8 and took twice as long. Details and every error explained:
[submission/evaluation.md](submission/evaluation.md).

## Security
- **No database access.** Only the exported files are read; the legacy system is not touched.
- **Files:** only `.csv`, `.txt`, `.xlsx`; 20 MB limit per file; real `.xlsx` check; formulas are never run (shown
  as text with a leading `'`); hidden sheets flagged; one broken file does not stop the others.
- **Prompt injection:** supplier text is data. It is sent inside a `<facts>` block with rules that say so;
  remarks that read like instructions are marked `suspicious`, never count as a reason, and are listed under
  "check before you rely on this"; the answer is validated against the data, so an obeyed instruction is rejected.
- **Secrets:** no key in the code or repository; `.env` is ignored; `.env.example` lists every setting; the key is
  never written to the log or sent back to the browser. Only the fields the AI needs are sent (no file paths).
- **Local only:** the page listens on 127.0.0.1, rejects other host names, requires a token for every change, and
  sends CSP, no-sniff and no-framing headers.

## Assumptions, risks and limits
- The costing rule (simple average of all suppliers valid on the costing date, at that date's rate) is the one
  written on every Old Product Bom sheet; the tool **verifies** it against SAP before comparing.
- A price-list row belongs to a SAP price step when supplier, item and start date match. If the item manager typed a
  different date, the remark is shown but flagged as unmatched.
- **When not to trust the answer:** where the page lists data issues (Excel price differs from SAP, remark says "no
  change" but the price changed, remark points the other way, unknown supplier); where a remark ends with `?` (the
  item manager was unsure); and for any amount under "not explained": nobody recorded a reason, so the tool cannot know it.
- The tool finds only reasons someone wrote down. It cannot check whether a supplier's reason is true.
- Built: everything above. Only designed: nothing in this scenario; Scenario 2 is the system that changes how
  reasons are captured.

## Improvement plan
**Prototype:** add an "explain all products" export for the sales team; let the item manager mark a flagged
conflict as resolved; read `.xls` and `.csv` price lists too; a small test set from the item manager to tune the
vague-reason list; code-sign the installer so Windows does not warn.

**The company's way of working:** the tool can only find reasons someone wrote down; 12 to 32% of this year's
change has none (blank, "price up", "-"). Without a new system the cheapest fix is a **required "reason" column**
in one standard price-list template (dropdown of themes plus free text), a data-validation rule that blocks
saving a new price without a reason, and a short monthly check (this tool's "data issues" list) by the item
manager. Next step is Scenario 2: suppliers enter the reason themselves.

**Plan:** (1) standard template and the reason rule, 2 weeks, item managers change how they record, almost no cost;
(2) monthly data-issue review, 1 hour a month; (3) pilot Scenario 2 with the five largest suppliers after six
months. Risks: item managers keep their own layouts (mitigation: the tool still reads any layout and flags missing
reasons), suppliers keep giving vague reasons (mitigation: ask them back, tracked in the issue list).

## AI assistance
I used an AI coding assistant (Claude) to help write and review the code and documents. I checked the data
analysis, ran every test and can explain each part.

## License
MIT, see [LICENSE](LICENSE).
