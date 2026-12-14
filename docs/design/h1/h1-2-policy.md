# H1.2: H1.1 follow-ups, policy table v1, receipts, question dispatch

Supersedes: t-2026-12-13-plain2metta-h1-1-trace-schemas (base `acecad1`).
Source: plain2metta v3, sections 5 and 6.3-6.4 and A.4.2 (c)-(e). Code: `src/specatom_hs/interpretation_trace.py`
(schemas v2), `src/specatom_hs/interpretation_policy.py`, data `src/specatom_hs/interpretation_policy_v1.json`.

## 1. Schema v2 changes (Part A)
- **Self-citation ban** (`self_citation`): a `source_evidence` settlement may not cite a span that overlaps
  the move's own span. The prose being interpreted cannot be evidence for its own reading. Evidence
  must come from elsewhere, normally the definition clause recorded in the ledger.
- **Same clause, bound to the span (H1.2b finding 1, review-1 #1).** When source bytes are given, the citation may not overlap
  the line(s) of the move's own span, nor the line carrying `[id:<clause_id>]` (exact match: `]` closes the marker, so R-1 != R-10).
  The clause is derived from the span, not trusted from the label: if the span's line carries `[id:X]` markers and
  `clause_id` is none of them, the trace is refused (`malformed`, checked after the `trace_id` hash so a tampered trace
  still reports `hash_mismatch`). A list-valued `sink` or `move_class` raises `TraceError`, not `TypeError`.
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

**Per-item justification (H1.2b finding 4).** H1.1 is `acecad1` and H1.2 is `667e25d`. Each line applies the criterion above to the source line:
| id | H1.1 | H1.2 | why |
|---|---|---|---|
| GREET-1 | policy_default/human_answer | unchanged | the greeting text is never stated |
| GREET-2 | scope_resolution/source_evidence | term_grounding/source_evidence | "request trace identifier" is fixed by `:Greeting: is a text response associated with a request trace`; there is no scope choice |
| TASK-1 | scope_resolution/source_evidence | term_grounding/source_evidence + hole | "valid :Task:" is fixed by `:Task: is a named unit of work owned by a :User:`; "which task list" is not fixed and stays a `hole_declaration` |
| TASK-2 | scope_resolution/human_answer | unchanged | blank vs absent name is curator-settled |
| TASK-3 | term_grounding/source_evidence | same class, cites `:Task:` definition | "owner" is fixed by "owned by a :User:"; H1.1 cited its own span (now banned) |
| FORECAST-1 | temporal_reading/source_evidence | temporal_reading/human_answer | "earlier than the evaluation window" does not say start or end; H1.1 over-claimed source evidence |
| FORECAST-2 | policy_default/human_answer | unchanged | the horizon is never stated |
| FORECAST-3 | scope_resolution/source_evidence | term_grounding/source_evidence | `:Forecast:` is fixed by its definition. **Open:** "a named baseline" is fixed by no definition, so this grounding covers only the term. Which baseline is not recorded as a hole because fixtures must stay byte-identical in H1.2b. Proposed as a hole for the next fixture revision |
| FORECAST-4 | scope_resolution/source_evidence | scope_resolution/human_answer | "for each result" reads as per result or per run; the prose does not choose |

**Three structural changes (H1.2b review-1 #2).** These are not reclassifications. Each one is justified or listed open:
| change H1.1 -> H1.2 | judgement |
|---|---|
| `G-<Term>` grounding moves removed (one per `Definition` line, clause `DEF-<Term>`) | **Justified.** Each one cited its own span (`citation_span == span`), which §5 of the PDF and the `self_citation` rule now refuse. The grounding itself is not lost: it lives in the ledger (one row per definition, with `source_span`). Each requirement-level `term_grounding` cites that definition span and names it in `reading.ledger_term`. |
| every `depends_on` edge removed | **Justified for the removed targets.** In H1.1 every edge pointed at a `G-<Term>` move, and those moves are gone. The link to the definition now goes through `citation_span` plus `reading.ledger_term`. The only edges in H1.2 are `H-<id> -> R-<id>` (a hole depends on its requirement). **Open:** for non-`term_grounding` moves (e.g. FORECAST-1 on `:Observation:`), the term use is no longer recorded as an edge, so the transitive invalidation (finding 6) does not reach them when a definition changes. Proposed for the next fixture revision: definition-change invalidation keyed on the ledger term. |
| `Observation` left in the 03 ledger with no grounding move | **Open, by fixture freeze.** `:Observation:` is defined on line 2 of 03_forecast.plain, and the ledger grounds it. FORECAST-1 is the only clause that uses it, and it is a `temporal_reading`/`human_answer`, so its reading carries no `ledger_term`. H1.1 recorded the use only through the removed edge to `G-Observation`. Restoring it needs a new move, and fixtures must stay byte-identical in H1.2b. Proposed for the next fixture revision. |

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
- **`reading_hash`, by reference (deliberate, H1.2b finding 2).** The receipt records `reading_hash = content_hash(move.reading)` and not the reading or a source excerpt. The choice is deliberate: the reading already lives in the trace that `trace_ref` pins, and copying it would create a second place where it could drift. Consequence for callers: `validate_receipt(receipt)` **without** a trace checks only the shape and the hash format, so any well-formed `reading_hash` passes. Only `validate_receipt(receipt, trace=...)` proves that the receipt matches the decided reading (`stale_ref` otherwise). A receipt cannot be read on its own; the trace must travel with it.
- **What `build_receipt` validates (finding 3).** It runs `validate_trace(trace)` **without** source bytes or ledger. That covers shape, ids, sinks, the dependency graph and `trace_id` (an edited trace that is not re-hashed is refused with `hash_mismatch`; a re-hashed one is simply a new trace). It does **not** cover phrase-in-span, ledger binding, the same-clause check or the clause-label binding, because these need the source bytes. Callers must run `validate_trace(trace, source_bytes=..., ledger=...)` before issuing receipts. Passing source and ledger into `build_receipt` is open for H2.

## 6. Question dispatch
- **Phrasing** (`question`): exactly one '?', at the end; names its clause id; at most 240 characters;
  at least 2 distinct alternatives. Anything else raises `bad_phrasing`.
- **Budget** (`dispatch`): questions are sorted by `(rank, question_id)` and the first `budget` are dispatched.
  The budget is `policy.question_budget` (v1: 5) when a policy is passed. A larger explicit budget raises `over_budget` (H1.2b finding 5).
  The rest become holes with `hole_kind: over_budget`, never silent commitments. Every question gets a
  `plain2metta-question-receipt/v1` receipt carrying status, position, budget and trace_ref.
- **Intake** (`intake`): if the answer's trace_ref differs from the current trace, the result is `stale`,
  nothing is applied and the question must be re-asked. A choice outside the offered alternatives raises `bad_answer`.
  An answer to an open question is `accepted`. An answer to an unknown question id is `unknown`. A second answer to an
  already-answered id (`answered=`) is `duplicate`. Stale, unknown and duplicate are all statuses, never exceptions, and
  each applies nothing (H1.2b finding 7).
- **Late answers**: an answer to a question that already became an over-budget hole is
  `late_reopened`. The hole and every transitive dependent (`depends_on`) are listed as `invalidated`.

## 7. Open
- The policy table needs human review (section 4).
- Receipts are not yet written to disk or chained. Storage belongs to the broker (s6.4, high-trust plane), which is out of scope here.
