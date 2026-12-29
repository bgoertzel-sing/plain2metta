# H2.1 interface note: joining two interpretation traces

Written before the code. The join is a program, not a judgement: it says where two
traces of the same document agree, where they differ, and what it could not line up.
It makes no model calls and does not decide which side is right.

## 1. Inputs

`join_traces(source_bytes, (trace, ledger), (trace, ledger))`

- Both traces and both ledgers are first validated by the unchanged H1 validator against
  the source bytes. Its error codes pass through (`cycle`, `span_overflow`,
  `missing_family`, ...), so nothing invalid is joined.
- Traces of different source bytes are refused with `source_mismatch`.
- The ledgers may differ; that is reported, not refused (section 5).
- Sides are ordered by trace content hash and called `a` and `b`. Swapping the inputs
  therefore gives the same bytes.

**For H2.2:** a generated trace needs nothing beyond the H1 schema. `move_id` is free: it is
never compared as content, only used to break ties (H2.5). Quote `phrase` exactly from the source and use the ledger's term names,
because these are what moves are aligned on.

## 2. Join key (H1 question Q5)

**`clause_id` alone is not enough.** In `02_task_list`, TASK-1 carries two moves over the same
span [90,155): `R-TASK-1` (`term_grounding` of `:Task:`) and `H-TASK-1` (`hole_declaration`,
"Which task list?"). Keyed on `clause_id`, or even on clause and span, a trace that has only
the grounding would look like a match for either one.

The key is **clause + move class + anchor**. No sub-clause ids, so no schema change.

- Clause: `clause_id` when that marker is on the span's line(s), which the validator checks.
  On a line without a marker `clause_id` is a free label, so the byte offset of the line
  start is used instead.
- Anchor: `ledger_term` for `term_grounding`; `phrase` for `scope_resolution` and
  `temporal_reading`; `predicate` for `world_assumption`; `situation` for `policy_default`;
  `question` for `hole_declaration`.

The last three anchors are free text, and two readers will rarely word them alike. So
alignment runs in passes, each on the moves still left, always within one clause:

| pass | basis | pairs moves with |
|---|---|---|
| 1a | `identical` | the same class, span, reading, sink and settlement, and dependencies already paired with each other (repeated until nothing new pairs; H2.5) |
| 1b | `identical` | the same class, span, reading, sink and settlement |
| 2 | `anchor_and_span` | the same class, anchor and span |
| 3 | `anchor` | the same class and anchor |
| 4 | `only_one_of_class` | the same class, when each side has exactly one left |
| 5 | `only_one_in_clause` | any class, when each side has exactly one left in the clause |

Passes 2 and 3 pair only when each side has exactly one candidate. In pass 1 surplus
duplicates stay unpaired. A tie in 1a goes to the candidate in the same dependency shape (an
id-free colour, `h2-5-fixes.md` §1), then, as in 1b, to the lowest `move_id`. Every pair states its basis.
Passes 4 and 5 pair by elimination: they say "compare these two", not "these are the
same move".

Whatever is left is `unaligned`, with reason `no_counterpart` (the other side has nothing left
in that clause) or `ambiguous` (it has, but no pass could choose).

## 3. Status and kinds of difference

A pair is `agreed` only when it has no differences at all. Otherwise it is `divergent`, and
every difference is listed with field, both values and level:

| level | fields |
|---|---|
| `structural` | move class, span, sink, `depends_on`, `ledger_term`, `phrase`, `world`, `citation_span`, `hole_kind`; a field or list entry only one side has (list entries compared after case and white space are set aside, so a reworded entry counts; H2.5); the grounded term's ledger entry missing or citing another span |
| `text` | other reading text, settlement question and answer, the grounded term's definition text |
| `surface` | such text differing only in case or whitespace, or a list (including `depends_on`) only in order or in the case or white space of its entries |
| `record` | `answered_at`, `skeptic_budget` |

A program cannot tell rewording from a changed meaning. A pair whose differences are all
`text` or lower is therefore still `divergent`, but marked `wording_only` and counted
separately. It never counts as agreement, and it never hides among structural differences.

- When the classes differ, reading and settlement are shown whole on both sides, as one
  structural difference each, because their fields are not comparable.
- When the sinks differ, the settlement is treated the same way.
- `depends_on` is compared through the pairing: a dependency matches when the two targets
  are paired with each other. A dependency on an unaligned move is a difference.
- `families` is evidence, not content. Each entry lists the families on each side, and a pair
  has `single_family: true` when both sides together name only one. Agreement within one
  family is weak evidence, so it is counted separately.

## 4. Output: `plain2metta-trace-join/v1`

- `schema`, `join_id` (derived from the canonical bytes, as for `trace_id`)
- `source`: content hash and byte length
- `sides.a`, `sides.b`: trace id and content hash, ledger id, version and content hash, producer
- `pairs`: status, basis, clause, both move ids, both family lists, `single_family`,
  `wording_only`, `differences`, `changed_terms`
- `unaligned`: side, move id, clause, class, span, families, reason
- `ledger_differences`: section 5
- `coverage`: for each side and for both together, the marked clauses and other non-blank
  lines that no move's span touches
- `summary`: counts only

The summary gives total moves per side, agreed pairs, divergent pairs (`wording_only` and
others), unaligned moves per side, pairs by basis, and single-family agreed pairs. The only
agreement figure is `agreed_moves` over `total_moves`, both as integers, where the total counts
**every** move of both inputs. Unaligned moves can thus only lower it.

The code asserts before returning that each move of each input appears exactly once. The
output has no times, paths or machine names.

## 5. Different ledgers

Entries are matched by term: only in `a`, only in `b`, or changed (definition text, source span).
Family is shown but is not a difference.

- Two `term_grounding` moves on a term whose entries differ do not agree: the difference is
  listed on the pair.
- Any other pair whose span uses `:Term:` for such a term keeps its status, and the term is
  listed in `changed_terms`. The summary counts agreed pairs flagged this way.

## 6. H1 leftover: changed definitions

H1.2 records that a changed definition does not reach moves other than `term_grounding`, such as
FORECAST-1, which uses `:Observation:`. `interpretation_trace.moves_using_terms(trace,
source_bytes, terms)` now returns every move that a change to those terms reaches: moves whose
span contains `:Term:`, moves that ground the term, and everything that depends on them. It needs
no new field.

- Limit: a clause that relies on a term without writing `:Term:` is not reached.
- H1 has no step that handles a changed definition (`interpretation_policy.intake` handles
  answers only), so nothing calls this function yet. Whoever builds that step should call it.

## 7. Schema changes

None to the H1 trace, ledger or policy table. The join output is a new schema.
