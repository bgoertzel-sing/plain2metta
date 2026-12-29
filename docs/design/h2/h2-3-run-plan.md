# H2.3 run plan: the first real interpreter run

Written and committed before any H2.3a code and before any model reply was seen. H2.3a builds
the tools; H2.3 is the run itself, a separate task after an operator approves the money and the
key. Nothing here changes the H1 schemas, the validator, the policy table, the legacy fixtures or
the harness's decisions.

## 1. What is run

| item | value |
|---|---|
| documents | `examples/evaluation/01_greeting.plain`, `02_task_list.plain`, `03_forecast.plain` |
| repeats | 3 per document, so 9 runs |
| family | one: `anthropic` (claude-sonnet-5-6) or `openai` (gpt-6.2-sol), whichever key the operator gives; never both in one H2.3 |
| adapter | `AnthropicMessagesAdapter` or `OpenAIChatAdapter`, unchanged |
| endpoint | Anthropic `https://api.anthropic.com/v1/messages`; OpenAI `https://api.openai.com/v1/chat/completions` |
| temperature | not sent (provider default; `SamplingSettings.temperature = None`) |
| max output tokens | 32000 (the harness default; thinking included) |
| thinking / reasoning settings | none sent; the request is exactly the adapter's payload |
| harness bounds | the `HarnessBounds` defaults: 1800 s per run, 600 s per call, 3 calls, 2 retries, 100000 tokens |
| spending limit | the amount the operator approves, at most 9 US dollars (h2-2-cost.md row) |
| prices | per 1M tokens, both models: input 2, output 10 dollars (h2-2-cost.md, read 2026-12-29); the operator may pass new prices on the command line, never lower ones without saying so in the report |

A repeat is a fresh, independent call with the same prompt. No reply is shown to a later call.

## 2. Order of calls

1. `01_greeting`, repeat 1. Then the script **stops** (section 3).
2. With `--continue`: repeat-major order, so that a budget stop still leaves every document
   covered as far as possible: 02 r1, 03 r1, 01 r2, 02 r2, 03 r2, 01 r3, 02 r3, 03 r3.

A run slot is (document, repeat). Within a slot the harness may retry a transport failure
(at most 3 calls); a bad reply is never retried (harness rule).

## 3. After the first call

The script prints, and writes to the out directory: the reply size in bytes, the reported input
and output tokens, the run's outcome (trace or named refusal), the money counted so far, and a
new estimate for the remaining 8 runs: measured output tokens of call 1 for every remaining call,
measured input tokens scaled by each document's prompt bytes. It also prints the remaining
worst case (section 4). It then exits. It goes on only when started again with `--continue`;
nothing else continues it. The operator reads the numbers and decides.

## 4. Money and when the run stops

**Worst case of one call** = (prompt bytes + 200) input tokens + 32000 output tokens, at the
prices above (h2-2-cost.md's upper-limit rule: one byte per token). For these documents that is
about 0.33 dollars a call, 0.98 a slot (3 calls), 8.84 for all 27 possible calls.

**Ledger.** One append-only file in the out directory. Before each call the script writes a
`reserve` line (call id, slot, worst case) and forces it to disk; after the call it writes the
provider's raw body to disk and then a `settle` line (billing class, tokens, dollars). Money
counted for a call:

| ledger state of the call | counted |
|---|---|
| settled, billing `reported` (both token counts given) | tokens x price |
| settled, billing `not_billed` (the provider answered with a non-2xx status) | 0 |
| settled, billing `unknown` (no usage in the reply, or an exception during the call) | its worst case |
| reserved, never settled (crash or kill between the two lines) | its worst case |

A call starts only if counted money + this call's worst case <= the limit. A slot starts only if
counted money + the slot's worst case (3 calls) <= the limit, so a slot is never cut off midway by
money. Counted money can therefore never pass the limit, whatever the provider returns or the
process does. A token count above the worst case (impossible under `max_tokens`, but counted as
reported) is flagged in the report.

**Restart.** The script reads the ledger first. A slot with a complete run record is done and is
skipped. A slot with ledger lines but no run record was interrupted: its money stays counted, its
saved bodies stay on disk, it is listed as `interrupted`, and the slot is tried once more
(budget permitting) as attempt 2. A slot is never tried a third time.

**Two runs at once.** The script holds an exclusive lock on the out directory for its whole life.
A second start on the same directory exits at once with an error and calls nothing.

**The run stops** (and needs a new start, with `--continue`) when:
1. the first call is done (section 3);
2. the next slot's worst case does not fit under the limit (`budget_stop`);
3. a slot ends in `transport_error` with status 400, 401, 403 or 404, or in `transport_exception`:
   the request or the key is wrong, or something unknown happened; the operator looks first;
4. all 9 slots are done.
A bad reply (any interpreter refusal) does **not** stop the run: it is a result.

## 5. What is recorded

Per slot, in the out directory: the harness run record (`plain2metta-interpreter-run/v1`,
unchanged), the reply text, the trace and ledger when there is one, and the raw provider body of
every call. Plus the spending ledger and a run log. Every file is labelled `live` or `synthetic`
from the transport's declared kind. The key is in none of them (section 9). Nothing from the run
goes into the repository until a later task decides what to keep.

## 6. How the results are judged

All figures are integers over integers, from the stored records only, built by the report script
with no network. Synthetic records are never mixed into a live table.

**Validity rate.** Slots that ended in a trace / slots that ran (attempt counted once, the last
one). Every refusal is listed by name. Slots never run (budget stop) are listed, not counted.
Interrupted attempts are listed with their money and are not in the rate.

**Join against the hand traces.** Each generated trace is joined (`join_traces`, unchanged) with
the legacy fixture of its document, model side first. Reported per slot and in total:
`agreed_moves` / `total_moves`, divergent pairs (`wording_only` apart), unaligned moves per side.
Every pair is single-family by construction; the table says so.

**Repeat-to-repeat agreement.** For each document, the three traces are joined pairwise (r1-r2,
r1-r3, r2-r3), with the same figure. A document with fewer than two traces has no figure.

**Classes of divergence.** Every divergent pair and every unaligned move of a model-to-hand join
gets exactly one class, **by the first rule that matches**, applied by the report script. The
rules use only the join output and the lists in section 7, all fixed now.

| rule | matches | class |
|---|---|---|
| D1 | a disputed move named in 7a as "a hole is better", where the model settles that clause with a hole (a paired move whose model side has sink `hole`, or an unaligned model hole on that clause while the hand move is unaligned; then both unaligned items) | hand trace wrong |
| D2 | an unaligned model move with sink `hole` on a gap clause of 7b | hand trace wrong |
| D3 | a pair whose only structural differences are the sink and the settlement, with hand sink `human_answer` and model sink `hole` | both defensible (a single interpreter may not use `human_answer`; it must leave a hole) |
| D4 | a pair marked `wording_only` | both defensible |
| D5 | anything else: other structural differences, a hand move the model missed, a model move with no hand counterpart | model wrong |

Afterwards a reader may move an item **only towards "model wrong"**, never away from it, and only
by quoting a source line the model's text contradicts; each such change is listed with its quote,
and both counts (by rule, after reading) are printed. A divergence the reader thinks shows a new
fault in the hand trace stays "model wrong" here and is listed as a new dispute for a later task.
So no class can be chosen after the fact to improve the model's figures.

**Schema too narrow** is kept apart because it changes no figure. A run refused with
`unknown_move_class`, `sink_unavailable` or `bad_envelope` stays invalid in the validity rate and
its divergences stay as classed above. The refusal goes on a "schema too narrow?" list; it is
confirmed only if the reader quotes the reply content that has no place in the reply schema and a
source span that supports that content. Confirmed items become proposals against H1, not changes.

## 7. Lists fixed in advance (from h2-1-legacy-review.md)

**7a. The three disputed hand moves.**

| move | clause | review's view | what D1 does with it |
|---|---|---|---|
| R-FORECAST-4 | FORECAST-4 | the answer does not choose "per result" or "once per run"; better a hole or a real answer | a model hole: hand trace wrong |
| R-GREET-1 | GREET-1 | "hello" is a sample input in the profile, not evidence of the greeting text; better a hole or a confirmed answer | a model hole: hand trace wrong |
| R-FORECAST-1 | FORECAST-1 | the reading looks right (profile code keeps x < 20 with evaluation_start = 20) but the answer alone does not say "from the start"; better an answer that says so | not under D1 (a hole is not named as better): a model hole falls to D3, both defensible; a different reading falls to D5, model wrong |

**7b. Gap clauses** (the move holds, the clause has an unrecorded gap): FORECAST-3 ("a named
baseline" undefined), TASK-1 ("valid" and `:User:` undefined), GREET-2 (keeping the identifier in
the response comes only from the clause).

## 8. Limits of this plan

One family and three short documents: agreement within one family is weak evidence (h2-1-join.md
s3), and nine runs give no rate with a useful interval. H2.3 measures whether a real reply passes
the harness and how far it is from the hand traces; it does not rank models.

## 9. The key

The key is read from a file named on the command line (`--key-file`), held in memory by the live
transport only, sent only in the provider's auth header, and never printed, logged, stored or put
in an error text. Every file the scripts write is checked for the key bytes before it is written;
a match aborts the write. The tests plant a fake key and search every output for it.

## 10. Addendum, 2026-12-29: written with the code, before any model reply

Sections 1 to 9 are as committed before the code, and stay as they were. Building the tools showed
these points; where they differ from the text above, this section holds. No real reply had been
seen: the only replies so far are the fake server's.

**Judging**
- `reading.assertions` and `reading.alternatives` are lists of free text. The join calls any
  reworded entry structural, and the hand traces' `assertions` come from the curated profile, which
  the model never sees. Under s6 as first written, every hand move with assertions would have been
  "model wrong" for that alone and D3 could never match. So these two fields never decide a class;
  they stay visible in the join. "Wording only" in D4 is read the same way. Any other structural
  difference, a different span included, still gives D5.
- D1 needs the hand move to be one of the two in 7a where a hole is named as better.
- s6 says every pair is single-family. That holds for repeat pairs only: the hand traces carry the
  family `legacy-curated-profile`.
- The join orders its two sides by content hash, so the report finds the model's side by trace id.

**Money** (each change is stricter)
- A 5xx answer counts at its worst case, not as `not_billed`: a gateway may give up after the model
  has run. The harness's own run record still says `not_billed` for it; the spending ledger decides.
- The model is fixed per provider and a price below the plan's is refused, since either would let
  the guard undercount.
- If the ledger or a reply cannot be written, the run stops and the call is not retried.
- After an interrupted first slot, the next start does that slot again and stops; no other slot
  runs before a first call has been measured.
- The limit belongs to one out directory. A second directory has its own ledger, so one approval
  means one directory.
- The guarantee rests on the provider's bill for a call not passing its worst case (one token per
  prompt byte plus 200, and the output limit sent). A higher reported count is counted as reported
  and flagged.

**Key**
- It goes to the provider's own address or to this machine only. Redirects are not followed. A key
  file inside the repository is refused, as is a key under 16 characters.
- If a reply repeats the key, it is replaced by `[credential removed]` before anything else sees the
  reply. From an error answer only the status and a one-word error type are kept, because providers
  quote part of the key in the message.

**Records**
- Trace, ledger and reply files carry `live` or `synthetic` in their names, since the H1 schemas
  have no field for it.

**Commands**, from the repository root (the second only after reading the first one's numbers):

    python3 scripts/h2-3-run.py --provider anthropic --key-file KEY --limit 9 --out DIR
    python3 scripts/h2-3-run.py --provider anthropic --key-file KEY --limit 9 --out DIR --continue
    python3 scripts/h2-3-report.py --out DIR [--notes NOTES.json]

NOTES.json holds the reader's changes (s6), a list of objects: `kind` (`model_wrong` or
`schema_too_narrow`), `slot`, `source_quote`, `reason`, and `item` (as listed in the JSON report) or
`reply_quote`. The report refuses any other kind, and a quote that is not in the document or reply.
