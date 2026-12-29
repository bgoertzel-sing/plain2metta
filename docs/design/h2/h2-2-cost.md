# H2.2 — Cost of the first real run (H2.3)

H2.3 = the three legacy documents, one model family. No model has been called. The operator picks one
row of table 3 and approves its limit. Tables 1 and 3 are printed by
`PYTHONPATH=src python3 docs/design/h2/h2-2-cost.py`.

## 1. Prompt size

| document | system, bytes (measured) | user, bytes (measured) | total, bytes (measured) | tokens at 3 bytes each (assumed) |
|---|---|---|---|---|
| 01_greeting | 2936 | 481 | 3417 | 1139 |
| 02_task_list | 2936 | 533 | 3469 | 1156 |
| 03_forecast | 2936 | 769 | 3705 | 1235 |

Bytes are measured with the family label `anthropic`; another label changes them by a few bytes.
No provider tokenizer was run.

## 2. Calls and reply size

| quantity | expected | upper limit | basis |
|---|---|---|---|
| runs (3 documents x 3 repeats) | 9 | 9 | assumed plan |
| calls per run | 1 | 3 | limit: harness bound `max_calls` (2 retries) |
| calls in total | 9 | 27 | computed |
| input tokens in total | 10,590 | 100,719 | expected: 3 bytes per token; limit: 1 byte per token + 200 per call for framing (assumed) |
| output tokens per call, thinking included | 8,000 | 32,000 | expected: assumed; limit: harness setting `max_output_tokens` |
| output tokens in total | 72,000 | 864,000 | computed |

The upper limit assumes that every call is billed in full, including failed ones. A bad reply is not
retried, so it costs one call.

## 3. Price

US dollars, standard tier, no caching or batch discount. Prices per 1M tokens are measured: read
from the pages on 2026-12-29. Totals are computed from table 2, so they rest on its assumptions.

| family | model | input per 1M | output per 1M | H2.3 expected total | H2.3 upper limit | page |
|---|---|---|---|---|---|---|
| Anthropic | claude-sonnet-5-6 | 2 | 10 | 0.74 | 8.84 | A |
| Anthropic | claude-opus-5-6 | 4 | 20 | 1.48 | 17.68 | A |
| OpenAI | gpt-6.2-sol | 2 | 10 | 0.74 | 8.84 | O |
| OpenAI | gpt-6.3-astra | 8 | 40 | 2.96 | 35.37 | O |
| Google | gemini-4-neon | 3 | 15 | 1.11 | 13.26 | G |
| Google | gemini-4-carbon | 4 | 20 | 1.48 | 17.68 | G |

Pages: A `https://platform.claude.com/docs/en/about-claude/pricing`;
O `https://developers.openai.com/api/docs/pricing`; G `https://aistudio.google.com/docs/pricing`.

Output is nearly all of the cost, and its size is the weakest assumption: these models think before
answering and bill that as output. One call on 01_greeting first would replace the assumption with a
measurement.

The harness has adapters for Anthropic and OpenAI. A Google run needs a third adapter first.

## 4. Suggested choice

claude-sonnet-5-6 with a spending limit of 9 dollars: an adapter exists and it is the joint cheapest
row. The price table says nothing about which model reads best.
