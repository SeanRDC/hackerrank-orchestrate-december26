# Usage report — run `final_500`

Source: `runs/final_500/usage.jsonl` (the run that produced `output.csv`). Prices: `config/models.yaml` (as of 2026-12-13; Groq docs model pages (console.groq.com/docs/model/*, console.groq.com/docs/models) via web search 2026-12-13). Groq Free Tier bills $0; costs below are estimated list prices.

## Agent run (output.csv)

| provider | model | calls (ok/attempts) | input | cached input | output | total | audio s | est. USD |
|---|---|---|---|---|---|---|---|---|
| groq | openai/gpt-oss-120b | 4/260 | 12727 | 768 | 4699 | 17426 | 0.0 | 0.0074 |
| groq | openai/gpt-oss-20b | 2/255 | 8625 | 0 | 2180 | 10805 | 0.0 | 0.0023 |
| groq | qwen/qwen3.8-27b | 0/251 | 0 | 0 | 0 | 0 | 0.0 | 0.0000 |
| **total** | | 6/766 | 21352 | 768 | 6879 | 28231 | | 0.0097 |

- Per request (÷ 500): 56.5 tokens, $0.000019 estimated.

## One-time media indexing (separate)

| provider | model | calls (ok/attempts) | input | cached input | output | total | audio s | est. USD |
|---|---|---|---|---|---|---|---|---|
| groq | qwen/qwen3.8-27b | 24/43 | 77360 | 0 | 6032 | 83392 | 0.0 | 0.0860 |
| groq | whisper-large-v3-turbo | 29/29 | 0 | 0 | 0 | 0 | 579.2 | 0.0066 |
| **total** | | 53/72 | 77360 | 0 | 6032 | 83392 | | 0.0926 |
