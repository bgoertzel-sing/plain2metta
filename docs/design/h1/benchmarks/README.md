# H1.5: benchmark specifications O1-O4

Source: plain2metta v3, Appendix B.1 (common rules), B.3-B.6 (O1-O4), B.7 (order and portfolio gates),
A.4.2 (g) and its exit gate. Base: `main` 74bf64b. Design only: nothing here runs a backend.

| file | what it is |
|---|---|
| `O1.md` ... `O4.md` | one page per benchmark: obligation table, backend ownership, mutants, plantings, pack decisions |
| `benchmarks/specs/O<n>.json` | the machine-readable manifest (`plain2metta-benchmark-spec/v1`) |
| `benchmarks/specs/schema.json` | descriptive JSON Schema; field sets are kept equal to the parser's by a test |
| `benchmarks/specs/INDEX.json` | pack index: version and canonical content hash of each manifest |
| `src/specatom_hs/benchmark_spec.py` | the validating parser (`validate_spec`, `load_pack`); stdlib only |
| `scripts/build_benchmark_index.py` | rebuilds INDEX.json; refuses if any manifest fails validation |
| `tests/test_benchmark_specs.py` | provider-free tests: the committed pack, plus malformed, duplicate, stale and hash-mismatched fixtures |

I1 (B.2) is not in this pack. Its corpus and gold are P5-authored and sealed from the hive, so they
cannot live in a repository the Interpreter and Skeptic agents read.

## What a manifest records (B.1 rule by rule)
1. **Finite environment** (rule 1): `environment.finite` must be true. Fixtures and the place where
   pins, seeds and scopes are recorded are named. External services are replaced by recorded traces.
2. **Obligations tabulated in advance** (rule 2): every obligation has Pass and Fail text. Unknown,
   Blocked and inapplicable text comes from the obligation or from `outcome_defaults`, and the parser
   requires all five. `acceptable` lists the outcomes that count as meeting the obligation (Pass, or
   Pass/Unknown). An acceptable Unknown must carry its own `unknown` text saying when it applies.
   `grades` is the expected G0-G6 vector. Every false grade needs a `grade_notes` entry (a justified
   zero). The one exception is G6 when `monitor` is declared inapplicable.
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
7. **Scores are diagnostics** (rule 7): the manifests contain no thresholds that turn kill rates
   into probabilities. I1's thresholds belong to I1.

Plantings: `plantings` gives the count and taxonomy classes (I1 letters a-h) that the sealed
document must contain. It holds no gold records. The parser rejects gold-like keys
(`gold_readings`, `gold_questions`, `planted_items`, `answers`, ...) and requires `gold` to say it is sealed.

## Pack decisions (open to review; the order left these to me)
- **Budgets**: 4 questions, 1 Skeptic round and 2 Interpreter families per document, for all four.
  This is a v1 proposal to be tuned with I1's first campaign. The parser only enforces
  questions >= 1, Skeptic >= 1 (marginal recall must be measurable) and families >= 2 (a fork needs two).
- **Plantings for O2-O4**: B.3 fixes O1 (>= 3: grounding a, temporal c, policy-default e). For the
  others the paper names only the interpretation mutants, so I required two classes taken from them:
  O2 {c, d}, O3 {e, g}, O4 {d, e}.
- **Invariant-only mutants**: O1-M1 (key recorded after effect), O2-M6 (current policy version
  logged), O3-M1 (normalization fit on all data), O4-M3 (declared dependence ignored). In each case
  naive tests pass and only a crash, change or lineage invariant tells the mutant apart.
- **Sequence** is B.7's order with I1 = 1: O1 = 2, O4 = 3, O2 = 4, O3 = 5. The parser enforces it.

## Changing a manifest
Changes need human approval, as for the rest of the H1 pack. Edit the manifest, bump its `version`, then run
`PYTHONPATH=src python3 scripts/build_benchmark_index.py` and commit both files. `load_pack`
reports `stale_ref` when the index and the file disagree on version, and `hash_mismatch` when the
version matches but the content changed.

Run the tests: `PYTHONPATH=src:. python3 -m unittest tests.test_benchmark_specs`.
