# Cost estimate

| | |
|---|---|
| Model | gpt-6-luna (comparison model: gpt-5.6-luna, the previous generation) |
| Prices read | OpenAI model page https://developers.openai.com/api/docs/models/gpt-6-luna and pricing page https://developers.openai.com/api/docs/pricing, read 7 December 2026 |
| gpt-6-luna | USD 0.10 per million input tokens, USD 0.50 per million output tokens |
| gpt-5.6-luna | USD 0.20 per million input tokens, USD 1.20 per million output tokens |
| Run log | `logs/run_log.jsonl`, run on 7 December 2026: 1 test question and 2 evaluation runs of 8 questions (8 with gpt-6-luna, 8 with gpt-5.6-luna). 8 calls to gpt-6-sol were refused because the course project does not allow that model; they cost nothing and are kept in the log as they happened |

## Tokens per question
Measured from the prompts the program builds for all 12 products: 22,700 to 30,700 characters, average 26,350,
which is about **6,600 input tokens** (4 characters per token). The answer JSON is about 3,800 characters, about
**1,000 visible output tokens**. GPT-6 models are reasoning models: their hidden reasoning tokens are billed as
output. With `LLM_REASONING_EFFORT=low` I estimate about 500 more, so **about 1,500 output tokens**. Only the
changed items and their remarks are sent; sending whole price lists would be about ten times more.

## Cost
| | gpt-6-luna | gpt-5.6-luna |
|---|---|---|
| One question: 6,600 in + 1,500 out | **USD 0.0014** (6,600 x 0.10/1M + 1,500 x 0.50/1M) | USD 0.0031 |
| One month, 500 questions | **USD 0.71** | USD 1.56 |

**Volume:** 12 products; after the year-end price round, sales and procurement ask about each product a few times
a week; about 2 questions per working day per product family, rounded up to 500 a month to leave room for re-runs.
Even at ten times that volume, Luna stays under USD 8 a month.

## Check against the run log
Averages over the 8 evaluation questions of each model, from `logs/run_log.jsonl` (the `cost_usd` there uses the prices above):

| Model | Questions | Avg tokens in | Avg tokens out | Avg cost per question (log) | Estimate | Gap |
|---|---|---|---|---|---|---|
| gpt-6-luna | 8 | 8,571 | 1,318 | USD 0.00152 | USD 0.0014 | +9% |
| gpt-5.6-luna | 8 | 8,571 | 1,491 | USD 0.00350 | USD 0.0031 | +13% |

Both are inside 20%. Input was 30% above my estimate (8,571 against 6,600 tokens), because the evaluation products
have more changed items than the average product, and the system prompt adds about 600 tokens I did not count. Output
was 12% below my estimate (1,318 against 1,500), so the two partly cancel. With the measured figures, a month of 500
questions costs about **USD 0.76** with gpt-6-luna and USD 1.75 with gpt-5.6-luna.

## Failure and load
If the AI is slow (over 30 s) or unavailable, the comparison and the raw supplier reasons are still shown, built by
code; nothing is lost. The program runs on each user's own PC, so load is one user per copy; a page needs about
0.2 s and file loading 1.5 s on the full data. A shared deployment would be limited by the AI provider's rate limit,
not by the program: at 0.2 s per comparison, one copy could serve hundreds of questions per minute.
