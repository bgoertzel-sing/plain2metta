# H2.2 — Interpreter harness (single family, tested with synthetic replies only)

Status: design note, committed before any harness code (order step 1).
Source: plain2metta-hive v3, §5 (six move kinds, three sinks), §6.1 (Interpreters, Verifier),
A.2 rule 5 (fail closed) and rule 7 (bounded everything), A.3 (role P2), A.4.3 (H2 slice).
Frozen inputs used unchanged: `interpretation_trace.py` (trace/ledger v2 schemas, `MOVE_CLASSES`,
`READING_SHAPES`, `SINKS`, `validate_trace`, `build_trace`, `build_ledger`). Style follows the
provider-neutral seams `elaboration_backend.py` / `elaboration_prompt.py`.
No model is called and no key is read anywhere in this slice. H2.3 (the first real run) needs an
operator's approval of the cost table (§9) and the operator supplies the transport.

## 1. Modules (all new; nothing existing is edited)

| module | role |
|---|---|
| `interpreter_prompt.py` | canonical prompt from source bytes + move taxonomy; prompt hash |
| `interpreter_adapters.py` | `InterpreterAdapter` protocol, two family adapters, injected `Transport` |
| `interpreter_reply.py` | reply parser, named refusals, ledger + trace builder, validator gate |
| `interpreter_harness.py` | bounds, retry policy, clock, run record |

## 2. The prompt

Two messages, `system` then `user` (as in `elaboration_prompt.py`).
- `system` is one constant text, identical for every document. It states the job (one complete
  candidate reading as typed moves), the reply envelope (§3), and the move taxonomy rendered
  **from the frozen constants** (`MOVE_CLASSES` risk/sinks, `READING_SHAPES`, `SINKS` fields), so
  the prompt cannot drift from the schema. It contains no example trace, no example document,
  no expected reading and no benchmark text.
- `user` is a canonical JSON object: `{schema, source_sha256, byte_length, family, line_offsets,
  source_text}`. The source path is not sent, because a path can name a document's role. `source_text` is the exact source bytes decoded as UTF-8
  (refused before any call if not valid UTF-8). `line_offsets` lists the byte offset at which
  each line starts, because spans are byte offsets and models count bytes poorly; it is a pure
  function of the bytes, not a hint about the reading.
- Isolation (order step 3): the builder's only inputs are the source bytes, the source path
  (kept for the trace, not sent), the family label and the constants. It has no parameter for another run's output, a hand trace, a
  ledger or an answer, so nothing else can reach the prompt. A test builds the prompt for each
  legacy source and checks that no string from the hand-written traces/ledgers that is not in the
  source itself appears in the prompt, and that the system text names no legacy document.
- `prompt_hash` = sha256 of the canonical JSON of both messages.

## 3. What the model must return

Exactly one JSON object, nothing before or after it (no Markdown fence):
```
{"schema": "plain2metta-interpreter-reply/v1",
 "source_sha256": "sha256:<hex of the document it read>",
 "groundings": [{"term", "grounding", "family", "source_span": {start,end}, "quote"}],
 "moves": [{"move_id", "move_class", "clause_id", "span": {start,end}, "quote",
            "depends_on": [...], "families": [...], "reading": {...},
            "sink", "settlement": {...}}]}
```
`quote` is the exact text of `source[start:end)`. It is the model's own check of its offsets and
is what lets us tell "span outside the document" from "quoted text not in the source".
Sinks open to a single interpreter: `source_evidence` and `hole`. `human_answer` needs a human
(H4) and `consensus` needs two families (H3), so a reply using either is refused (§4), never
re-routed. High-risk classes therefore can only be declared holes here, as the policy table says.

## 4. From reply to trace: parse, refuse or build — never repair

The parser stops at the first failure with a named refusal (`InterpreterRefusal(kind, detail)`).
Text and envelope checks (1-6) come first; then each grounding and each move is checked in reply
order (family, fields, class, spans, quote, sink); the frozen validator decides last. No field is defaulted, trimmed, re-offset, re-quoted,
re-classed or dropped to make a reply pass.

| # | refusal kind | trigger |
|---|---|---|
| 1 | `truncated` | the adapter puts the stop reason in class `truncated` (token limit, context window, server timeout; H2.5), or the JSON ends early: it does not parse and, trailing white space aside, is a proper prefix of some JSON text |
| 1b | `abnormal_stop` | the stop reason is neither the normal end nor a truncation (e.g. `refusal`, `content_filter`, `tool_use`, any unknown value), or an OpenAI `message.refusal` text is present (H2.5) |
| 2 | `empty_reply` | reply text empty or whitespace only |
| 3 | `not_json` | text does not start with a JSON value that parses |
| 4 | `extra_text` | a JSON object parses but other text precedes or follows it (fences included); a reply that starts with `{` and is broken JSON stays `not_json`, even if an inner object parses (H2.5) |
| 5 | `bad_envelope` | not an object, wrong schema, missing/extra fields, wrong types (including a `families` entry that is not text) |
| 6 | `wrong_document_hash` | `source_sha256` is not the hash of the document we sent |
| 7 | `unknown_move_class` | a move class not in `MOVE_CLASSES` |
| 8 | `span_outside_document` | a move/grounding/citation span outside `[0, byte_length)` |
| 9 | `quote_not_in_source` | `quote` occurs nowhere in the source |
| 10 | `span_quote_mismatch` | `quote` occurs, but not at the stated span |
| 11 | `missing_family` | `families` / grounding `family` absent or empty |
| 12 | `family_mismatch` | a family other than the run's own family is claimed (the run's own family listed twice goes to the validator: `trace_invalid`) |
| 13 | `sink_unavailable` | `human_answer` or `consensus` used by a single interpreter |
| 14 | `cyclic_dependency` | the validator reports `cycle` |
| 15 | `trace_invalid` | any other validator code (detail carries the code, e.g. `bad_reading`) |

Then the harness builds the ledger (`build_ledger`, version 1, groundings without `quote`) and
the trace (`build_trace`, moves without `quote`, producer `{role: interpreter, version:
h2.2/<family>/<model>}`), and calls `validate_trace(trace, source_bytes, ledger)`. The trace is
returned only if the frozen validator accepts it; a validator error becomes refusal 14/15.
`quote` is an envelope field only: it is checked, then left out because the frozen trace schema
has no place for it. The raw reply is kept (hash in the run record, text in the result), so
nothing the model said is lost; an OpenAI `message.refusal` text counts as reply text (H2.5).

## 5. Adapters and transport

`InterpreterAdapter.complete(prompt, settings, deadline_s) -> Completion(text, stop_reason,
input_tokens, output_tokens, model_version)`. Two family adapters ship now:
`AnthropicMessagesAdapter` (Messages API shape) and `OpenAIChatAdapter` (Chat Completions
shape). Each only builds a request dict and reads the response dict. I/O goes through an injected
`Transport` callable `(TransportRequest) -> TransportResponse(status, body)`; the adapters import
no HTTP or socket module and never touch credentials: authentication is entirely the transport's
job, supplied by the operator for H2.3. Every transport declares `kind` (`synthetic` or `live`);
the run record copies it, so a synthetic reply can never be reported as a model run.
Temperature is optional: unset means not sent and recorded as null, because some current models
no longer take it. Anthropic thinking blocks are the provider's labelled reasoning, not the reply:
they are not parsed, but their tokens count as output and against `max_output_tokens`.
Status 429/5xx and transport timeouts are `retryable`; other non-2xx are `fatal`.
Each adapter sorts the provider's stop reason into `normal` (Anthropic `end_turn`, OpenAI `stop`),
`truncated` (`max_tokens`, `model_context_window_exceeded`, `server_timeout`; `length`) or
`abnormal` (everything else, known or not); see `h2-5-fixes.md` §3 for the sources. Any other
exception raised by the transport is wrapped as `TransportException` (H2.5).

## 6. Bounds and retries (A.2 rule 7)

`HarnessBounds`: `max_wall_s` (whole run), `max_call_s` (per call, passed to the transport
as its deadline and re-checked with the harness clock), `max_prompt_bytes` (checked before any
call), `max_output_tokens` (sent to the provider; a reply that reports more is refused),
`max_total_tokens` (input+output over all attempts), `max_calls`, `max_retries`.
Reaching any bound ends the run with a refusal naming it: `time_limit`, `call_time_limit`,
`prompt_too_large`, `token_limit`, `call_limit`, `retry_limit`, plus `usage_unreported` when a
provider omits token counts (we cannot enforce a token bound without them) and `transport_error`
for a fatal status and `provider_reply_malformed` for a body without the documented shape, and
`transport_exception` when the transport raises anything else (H2.5): it is never retried, since
the provider may have received, run and billed the request.
`max_call_s` is a contract with the transport: the harness cannot interrupt a transport that ignores
its deadline, but it refuses the late reply. Token counts are known only after a call, so what
limits spending in advance is `max_calls` x (`max_prompt_bytes` + `max_output_tokens`).
Retries cover transport failures only, with a fixed backoff through an injected `sleep`.
A bad reply is **not** retried: re-sampling until something parses would make the result
say more about our loop than about the model. Repeats (independent samples of the same
document, for H3 divergence) are separate runs with separate records.
Clock and sleep are injected, so the bound tests are deterministic and take no real time.

## 7. Run record (`plain2metta-interpreter-run/v1`)

`{schema, run_id, transport_kind, family, adapter, model, model_version, sampling{temperature,
max_output_tokens}, source{path, sha256, byte_length}, prompt_hash, bounds{...}, attempts[
{n, request_hash, reply_hash|null, status, stop_reason, input_tokens, output_tokens,
elapsed_ms, error|null, billing}], totals{calls, retries, input_tokens, output_tokens, elapsed_ms,
unknown_billing_calls}, outcome{kind: trace|refusal, trace_id|null, ledger_id|null, refusal|null,
coverage|null}}`; `status` is the HTTP status, null when no response came back; `billing` is
`reported`, `not_billed` (non-2xx) or `unknown`; `coverage` lists untouched clauses with
`clauses_untouched_share`, and `lines_touched_share` (H2.5, `h2-5-fixes.md` §4); `run_id` is the
canonical-hash id, as for traces. Floats (temperature, seconds) are written as decimal text, the H1
canonical-JSON rule.

## 8. Tests (all provider-free, $0)

Synthetic replies against a test-only document (not a legacy one): a good reply passes the
validator; each refusal kind in §4 and §6 has its own case; a no-network guard patches socket
connect, `create_connection` and `urlopen` to fail the test if anything tries the network, and
an import scan checks the harness modules import no network library and name no credential;
the prompt-isolation test of §2. Suite before/after on `main` 9156fd0 is in the report.

## 9. Cost table for H2.3

Kept in `docs/design/h2/h2-2-cost.md`: measured prompt sizes for the three legacy documents,
assumed reply sizes and token ratio, calls including repeats and retries, prices for three model
families with price page and date, a total and an upper limit.

## 10. Proposals (not done: frozen H1 schema)

P1. The ledger requires at least one grounding, so a document with no `:Term:` cannot yield a
valid trace; the harness reports `trace_invalid(malformed)` rather than inventing a term. Propose
allowing an empty ledger in a later schema version.
P2. The trace schema has no field for the model's quote of each span; add an optional one so
the evidence the Verifier checked travels with the trace.
