# H1.5: benchmark specifications O1-O4

Source: plain2metta v3, Appendix B.1 (common rules), B.3-B.6 (O1-O4), B.7 (order and portfolio gates),
A.4.2 (g) and its exit gate. Base: `main` 74bf64b. Design only: nothing here runs a backend.

| file | what it is |
|---|---|
| `O1.md` ... `O4.md` | one page per benchmark: obligation table, backend ownership, mutants, plantings, scoring, open questions, per-section sources |
| `benchmarks/specs/O<n>.json` | the machine-readable manifest (`plain2metta-benchmark-spec/v1`) |
| `benchmarks/specs/schema.json` | JSON Schema (absolute `$id`); a test validates every manifest with it when `jsonschema` is installed and keeps its field sets equal to the parser's |
| `benchmarks/specs/INDEX.json` | pack index: version and canonical content hash of each manifest |
| `src/specatom_hs/benchmark_spec.py` | the validating parser (`validate_spec`, `load_pack`); stdlib only |
| `scripts/build_benchmark_index.py` | rebuilds INDEX.json; refuses if any manifest fails validation |
| `tests/test_benchmark_specs.py` | provider-free tests: the committed pack, plus malformed, duplicate, stale and hash-mismatched fixtures |

I1 (B.2) is not in this pack. Its corpus and gold are P5-authored and sealed from the hive, so they
cannot live in a repository the Interpreter and Skeptic agents read.

## What each benchmark tests that the others don't
Build in this order (B.7 Sequencing; I1, the interpretation benchmark, is 1 and not in this pack).
Each benchmark is the only one in the pack that exercises its column-3 concern.

| build | benchmark (`shape`) | what it tests that the others don't | page |
|---|---|---|---|
| 2 | O1 (`stateful_saga`) transactional reservation and payment saga | State transitions in a finite model: idempotency keys, duplicate requests, partial failure, compensation, recovery at enumerated crash points, externally visible effects. It has the pack's only liveness obligation (OB7, Unknown without stated fairness) and the only planting classes the paper fixes (a, c, e). First because its finite model gives every backend, TLC and Lean included, a small job. | [O1.md](O1.md) |
| 3 | O4 (`evidence_under_conflict`) evidence-based policy decision | Reasoning over incomplete, conflicting, differently sourced evidence, where MeTTa is load-bearing: ignorance versus balanced conflict, dependent reports never counted as independent, provenance through aggregation, abstention, non-monotonic retraction. No state machine (TLC inapplicable). Its follow-on runs the O4 machinery on the interpretation hive itself, recorded but not gated. Early on purpose (Section 4). | [O4.md](O4.md) |
| 4 | O2 (`concurrency_revocation`) concurrent authorization with revocation | Security under concurrency and time: tenant isolation, default deny, non-widening delegation, revocation judged at a declared time, cache staleness, races where unit tests pass but a stale allow gets through. The only benchmark whose out-of-fragment item is a policy conflict left as a hole, where any invented precedence fails the run, and where I1 class d (closed/open world) becomes load-bearing. | [O2.md](O2.md) |
| 5 | O3 (`temporal_ml_evaluation`) temporal ML evaluation and deployment decision | Data and estimation: leakage-free temporal features, reported splits and data hashes, identical evaluation of competitors, metric direction, uncertainty over a declared independence unit, separate selection and evaluation windows, and a deployment decision gated on a preregistered threshold, where an inconclusive result is an allowed outcome. Scientific performance is never G5 or G6, and TLC is inapplicable. It has the most code mutants (9). | [O3.md](O3.md) |

## What a manifest records (B.1 rule by rule)
1. **Finite environment** (rule 1): `environment.finite` must be true. Fixtures and the place where
   pins, seeds and scopes are recorded are named. External services are replaced by recorded traces.
2. **Obligations tabulated in advance** (rule 2): every obligation has Pass and Fail text. Unknown,
   Blocked and inapplicable text comes from the obligation or from `outcome_defaults`, and the parser
   requires all five. `acceptable` lists the outcomes that count as meeting the obligation (Pass, or
   Pass/Unknown). It must contain Pass and has no repeats. An acceptable Unknown must carry its own `unknown` text saying when it applies.
   `grades` is the expected G0-G6 vector. Every false grade needs a `grade_notes` entry (a justified
   zero). The one exception is G6 when `monitor` is declared inapplicable.
   `grades` is the vector of a Pass. An obligation whose acceptable set includes Unknown also has
   `unknown_grades`, the vector of that Unknown, which may only drop grades a Pass has, never add
   one; each dropped grade is justified in `unknown_grade_notes`. A run's obligation is compared with
   the vector of the outcome it actually reached. Only O1-OB7, O2-OB5 and O3-OB5 accept Unknown.
3. **Backend ownership** (rule 3): `backend_roles` copies the section's ownership paragraph.
   Each obligation names its owning backends. A role that owns nothing must be listed in
   `inapplicable_backends` (for example TLC in O3 and O4). An obligation may not use an inapplicable backend.
   Grade claims must match the owners. G5 needs TLC, Z3 or Lean. G4 needs Hypothesis, TLC or Z3,
   or a differential pair of backends. G3 needs a concrete-example backend. G6 needs a monitor, so
   no obligation in this pack claims it.
4. **Preregistered mutants** (rule 4): at least the paper's listed minimum per section
   (8, 8, 9, 8 code mutants). Each code mutant names the obligations it should break. At least one per
   benchmark is `invariant_only`, meaning it is self-consistent with the implementation and naive
   tests and only an independent invariant (stated in the manifest) catches it. These are the
   paper's minimum set. P5 adds its own sealed mutants without seeing the oracles.
5. **Out of fragment** (rule 5): at least one `out_of_fragment` item, and its desired outcome must
   be `question`, `hole` or `unknown`.
6. **Hive admission** (rule 6): `hive.admission = hive_trace` with receipts, and at least two
   interpretation mutants, each with a required `disposition` (divergence, question or hole).
7. **Scores are diagnostics** (rule 7): kill rates, planting recall and threshold passes are reported as
   evidence about a finite preregistered corpus, never as a probability of correctness, and every
   surviving mutant is classified, not averaged away. This does not mean "no pass/fail": each manifest
   has a `scoring` block (next section).

Plantings: `plantings` gives the count and taxonomy classes (I1 letters a-h) that the sealed
document must contain. It holds no gold records. The parser rejects gold-like keys
(`gold_readings`, `gold_questions`, `planted_items`, `answers`, ...) and requires `gold` to be exactly the sealed
declaration, so it cannot carry a gold answer behind a "sealed" prefix.

## How a run is scored (`scoring`)
Every manifest states how one campaign run is scored, citing the paper for each part:
- **Per element**: when an obligation is met (outcome in `acceptable` and the expected G-vector), when a
  code mutant is killed or survives (survivors classified as equivalent, out of scope, oracle gap or
  defect, A.4.7), when an interpretation mutant, a planting and an out-of-fragment item are met.
- **Metrics** (reported): obligations met, code kill rate, interpretation mutants met, planting recall,
  false-confidence count by class, out-of-fragment met, receipts complete, cost and attention (B.1 rule 7,
  B.2, B.7).
- **Gates** (the benchmark passes when all hold): hive admission with complete receipts; every
  obligation met; every preregistered mutant dispositioned with no open defect; every interpretation
  mutant met; every out-of-fragment item met, with zero invented semantics; zero silent commitments of
  class d or e and zero open stop-the-line defects (B.1 rules 2, 5 and 6, B.2, B.7, A.4.7, A.6 clause 5,
  A.2 rule 9).
- **Verdict**: pass, fail, or waived by the human with a recorded rationale (A.4.7). The paper
  preregisters no numeric thresholds for O1-O4 (only for I1), so none are gated. That is open question
  Q2 in every manifest.

The parser requires exactly these gates and metrics, each with a non-empty source.

## Open questions and citations
Where the paper leaves something open, the manifest lists it in `open_questions` with the value the
pack uses until a human answers. Earlier these were "pack decisions" baked into the manifests.
Common to all four: Q1 the exact kill condition, Q2 numeric thresholds and whether I1's apply,
Q3 exact or at-least G-vector match, Q4 budgets (provisional 4 questions, 1 Skeptic round, 2
Interpreter families), Q5 the choice of invariant-only mutant (O1-M1, O2-M6, O3-M1, O4-M3).
O2-O4 add Q6, the planting count and classes (provisional O2 {c, d}, O3 {e, g}, O4 {d, e}; B.3 fixes
O1's), and Q7, the disposition of the interpretation mutant the paper only calls "planted" (O2-IM2,
O3-IM1, O4-IM2). Those three mutants accept any honest disposition (question, divergence or hole) and
link their question through `open_question`.

`citations` names the paper section for every element of the manifest (each top-level field and
`grades`). The parser rejects a manifest with an element that has no citation. Each page repeats these
sources under its headings.

The **sequence** is B.7's order with I1 = 1: O1 = 2, O4 = 3, O2 = 4, O3 = 5. The parser enforces it.

## Changing a manifest
Changes need human approval, as for the rest of the H1 pack. Edit the manifest, bump its `version`, then run
`PYTHONPATH=src python3 scripts/build_benchmark_index.py` and commit both files. `load_pack`
reports `stale_ref` when the index and the file disagree on version, and `hash_mismatch` when the
version matches but the content changed.

Run the tests: `PYTHONPATH=src:. python3 -m unittest tests.test_benchmark_specs`.
