# H1.2: H1.1 follow-ups, policy table v1, receipts, question dispatch

Supersedes: t-2026-12-13-plain2metta-h1-1-trace-schemas (base `acecad1`).
Source: plain2metta v3, sections 5 and 6.3-6.4 and A.4.2 (c)-(e). Code: `src/specatom_hs/interpretation_trace.py`
(schemas v2), `src/specatom_hs/interpretation_policy.py`, data `src/specatom_hs/interpretation_policy_v1.json`.

## 1. Schema v2 changes (Part A)
- **Self-citation ban** (`self_citation`): a `source_evidence` settlement may not cite a span that overlaps
  the move's own span. The prose being interpreted cannot be evidence for its own reading. Evidence
  must come from elsewhere, normally the definition clause recorded in the ledger.
- **Ledger binding**: the ledger now carries `source {path, content_hash, byte_length}`. `ledger_ref` is
  typed (`ledger_id` is an identifier, `content_hash` is `sha256:<64 hex>`, `version` is an int >= 1). When source
  bytes are given, every ledger `source_span` must lie inside them (`span_overflow`) and the ledger's
  source hash must match the trace's (`stale_ref`).
- **Lone surrogates**: any string with an unpaired UTF-16 surrogate, whether a key or a value, raises
  `TraceError("malformed")` instead of a UnicodeEncodeError. This matches the spine's `content_sha256` behaviour.
- **Consensus sink**: settlement `{skeptic_budget}`. The schema allows it only for classes whose
  taxonomy row auto-commits (low/medium), with skeptic_budget >= 1 and at least 2 families. High-risk classes reject it (`bad_sink`).

## 2. Per-class reading shapes (`READING_SHAPES`)
| class | required keys |
|---|---|
| term_grounding | ledger_term (ident; with a ledger it must be a ledger term, else `stale_ref`), phrase |
| scope_resolution | phrase, scope, alternatives |
| temporal_reading | phrase, evaluated_at, alternatives |
| world_assumption | predicate, world in {closed, open} |
| policy_default | situation, default |
| hole_declaration | question, alternatives |

`phrase` must occur inside the move's own span bytes. `alternatives` must not contain the chosen
reading (`scope`/`evaluated_at`). The only optional key is `assertions`, used by the legacy re-expressions.
Violations raise `bad_reading`.

## 3. Re-judgement of the legacy traces (TASK-3 and the rest)
Criterion: a requirement whose content is fixed by a `Definition` line is a `term_grounding` that cites
that definition. Content that only the curator supplied is a `human_answer` (the curator answered). A
choice that neither the prose nor the curator settles is a `hole`. TASK-3, previously cited to itself,
now cites the `:Task:` definition. GREET-1 and FORECAST-2 are `policy_default`/human_answer (the text never
states the greeting or the horizon). TASK-1 keeps a `hole_declaration` for "which task list". Moves
and judgements are in `scripts/build_legacy_traces.py` (`CLASSIFY`, `HOLES`).

## 4. Policy table v1 (data + loader)
The file is `interpretation_policy_v1.json` (`plain2metta-policy-table/v1`). It has one row per move class with
`risk, sinks, auto_commit, min_families, min_skeptic_budget`, a `question_budget`, and a `review` block.
`policy_id` is the content hash. `validate_policy` refuses the following:
- a missing class (`missing_class`);
- a risk that differs from the taxonomy (`risk_mismatch`);
- a sink the taxonomy does not admit (`bad_sink`);
- duplicate sinks (`duplicate`);
- `auto_commit` that disagrees with whether consensus is a sink;
- consensus with min_families < 2;
- an edited body (`hash_mismatch`);
- and, as the non-negotiable check, **any high-risk row that auto-commits or lists consensus** (`high_risk_auto_commit`).

`gate_move(policy, move)` admits a move only if its sink is in the row. For consensus it also requires
at least `min_families` distinct families and `skeptic_budget >= min_skeptic_budget`.
**Review procedure:** a change bumps `version` and recomputes `policy_id`. A human approves the diff and
fills `review.approved_by/approved_at` before the table is used. v1 ships `pending-human-review`.

## 5. Receipt schema (`plain2metta-interpretation-receipt/v1`)
Fields: `receipt_id` (content hash), `trace_id`, `trace_ref` (hash of the whole trace document),
`move_id`, `clause_id`, `proposed_by`, `families_concurred`, `skeptic {budget, attacks[]}`,
`settled_by {sink, settlement}` and `policy_ref {policy_id, version}`. `build_receipt` runs the gate first.
`validate_receipt` checks shape and hash. Against a trace or policy it raises `stale_ref` if the trace changed,
the move is gone, the receipt disagrees with the move, or the policy differs.

## 6. Question dispatch
- **Phrasing** (`question`): exactly one '?', at the end; names its clause id; at most 240 characters;
  at least 2 distinct alternatives. Anything else raises `bad_phrasing`.
- **Budget** (`dispatch`): questions are sorted by `(rank, question_id)` and the first `budget` are dispatched.
  The rest become holes with `hole_kind: over_budget`, never silent commitments. Every question gets a
  `plain2metta-question-receipt/v1` receipt carrying status, position, budget and trace_ref.
- **Intake** (`intake`): if the answer's trace_ref differs from the current trace, the result is `stale`,
  nothing is applied and the question must be re-asked. A choice outside the offered alternatives raises `bad_answer`.
  An answer to an open question is `accepted`.
- **Late answers**: an answer to a question that already became an over-budget hole is
  `late_reopened`. The hole and every transitive dependent (`depends_on`) are listed as `invalidated`.

## 7. Open
- The policy table needs human review (section 4).
- Receipts are not yet written to disk or chained. Storage belongs to the broker (s6.4, high-trust plane), which is out of scope here.
