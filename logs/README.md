# Run log

`run_log.jsonl` gets one line per AI call: date, product, provider, model, prompt version, the full input sent,
the raw output, tokens in and out, seconds, cost in USD, whether the answer passed validation, and any error.
The key is never written here. Run the evaluation (DEVELOPING.md) with your own key to fill it, then check that
`submission/cost_estimate.md` agrees with it.
