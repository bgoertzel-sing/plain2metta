# H0b seam map: where H2–H5 touch the evaluation code

Status: H0b (task t-2026-12-14-plain2metta-h0b-honest-grading), written against
the H0b branch on top of plain2metta main f5ea372; updated in H0c
(t-2026-12-14-plain2metta-h0c-grading-followups). Every reference below has the
form `path:line` (anchor: `text`); `tests/test_seam_map.py` checks that
each anchor still appears on its line, so a stale map fails the provider-free
suite instead of misleading the next stage. Update the line numbers when you
move code.

What H0b changed, in one paragraph: the graded chain used to carry a single
obligation about the exact source bytes, and the MeTTa/Python results never
reached the verdict composer. Now every logical-IR requirement has its own
chain (contract, obligation with source span, plan fixture, review, MeTTa and
Python evidence, verdict), and `compose_validation_verdict` computes each
grade vector from that evidence. The old chain stays as the *admission* chain;
it alone carries the Stage 4–7 (Hypothesis, TLC, Z3, Lean) evidence, which is
about admitting the frozen bytes, not about any requirement.

## 1. Admission: `_supported_sources`

The only gate on which inputs reach the graded chains is byte equality with the
three files in `examples/evaluation/`. H2 (interpreter on new documents)
replaces or widens this gate; both call sites must change together.

- `src/specatom_hs/evaluation_vertical.py:26` (anchor: `def _supported_sources`) — the frozen-example set.
- `src/specatom_hs/evaluation_vertical.py:57` (anchor: `if source not in _supported_sources()`) — admission check for the admission chain.
- `src/specatom_hs/requirement_grading.py:445` (anchor: `if source not in _supported_sources()`) — the same check for the requirement chains.
- `webapp/app.py:70` (anchor: `build_stage_1_through_8(text)`) — the only route into the vertical.

## 2. Behaviour profiles and requirement checks: `evaluation_profiles.json`

A profile is selected by exact requirement-line text, never by reasoning about
the text. The legacy byte-exact check and the new per-requirement harness both
hang off it. H2/H3 replace profile lookup with interpretation output; H5
freezes today's outputs as the regression baseline.

- `src/specatom_hs/evaluation.py:47` (anchor: `evaluation_profiles.json`) — profile loader (`_profiles`).
- `src/specatom_hs/evaluation.py:66` (anchor: `def _behavior_profile`) — exact-text lookup.
- `src/specatom_hs/evaluation.py:95` (anchor: `def behavior_profile_for_source`) — lookup from source (new in H0b, shared by both paths).
- `src/specatom_hs/evaluation.py:100` (anchor: `def reference_logical_ir`) — the reference logical IR: one `RequirementObligation` per `[id:...]`. The requirement chains are built from it, so an interpreter that emits a logical IR plugs in here.
- `src/specatom_hs/evaluation.py:207` (anchor: `behavior_validated = `) — the legacy `semantic_validation.passed` (byte-exact stdout comparison). It is not a verdict input.
- `src/specatom_hs/requirement_grading.py:52` (anchor: `CHECKS_PATH = Path(__file__).with_name("evaluation_requirement_checks.json")`) — per-requirement plan fixture (oracle) and harness (implementation calls), kept in separate sections.
- `src/specatom_hs/requirement_grading.py:450` (anchor: `checks = load_requirement_checks()`) — where a profile's checks are bound to the logical-IR requirements; a mismatch refuses.
- `src/specatom_hs/requirement_grading.py:162` (anchor: `def validate_requirement_checks`) — H0c: every harness call must invoke a function the reviewed profile program defines; MeTTa observers may only project a field out of (or tag) a constructor the program builds. A call is `null` where the program has no function, and that runtime is then inapplicable.
- `src/specatom_hs/requirement_grading.py:243` (anchor: `def metta_output_failure`) — H0c: MeTTa runs that exit 0 but fail are turned into `runtime_failure`, never into a 422.

## 3. Semantic artifact schema: `semantic_artifacts`

Closed payload field sets. Any new field (for example an interpretation-trace
reference on an obligation) is a schema change here first.

- `src/specatom_hs/semantic_artifacts.py:28` (anchor: `PAYLOAD_FIELDS = {`) — all payload field sets.
- `src/specatom_hs/semantic_artifacts.py:30` (anchor: `"ValidationObligation": {`) — obligation fields; H0b puts the logical-IR record and the source span inside `domain` and the span id in `source_clause_refs`, without a schema change.
- `src/specatom_hs/semantic_artifacts.py:36` (anchor: `"ValidationVerdict": {`) — verdict fields.
- `src/specatom_hs/semantic_artifacts.py:96` (anchor: `def validate_semantic_artifact`) — the validator.
- `src/specatom_hs/projects.py:258` (anchor: `kind is not ArtifactKind.RUNTIME_EVIDENCE`) — a new artifact of a kind supersedes the previous one (except runtime evidence). This is why H0b uses one project per requirement: several obligations in one project would invalidate each other. An H2 design that wants all obligations in one project has to change this rule.

## 4. Verdict composition: `verdict_composition`

- `src/specatom_hs/verdict_composition.py:85` (anchor: `def compose_validation_verdict(`) — the only place grades are set.
- `src/specatom_hs/verdict_composition.py:131` (anchor: `grades["G0"] = grades["G1"] = True`) — G0/G1 are unconditional for any well-formed chain. H3/H4 may want them tied to evidence too.
- `src/specatom_hs/verdict_composition.py:150` (anchor: `failed_runs = `) — H0b: a dual runtime that did not exit 0 makes the verdict `unknown` with G2 false (it used to be reported as a cross-runtime divergence). H0c: so does a run that exited 0 but carries `runtime_failure` (a MeTTa `(Error ...)` atom, no output, several results, a missing case); the residual risk names the failure.
- `src/specatom_hs/verdict_composition.py:20` (anchor: `ORACLE_ROLES = `) — H0c: an observation's `oracle_role` is the authoring role of its plan (`fixture-validation-author` for every fixture), and a wrong output is reported against a "fixture oracle" or an "independent oracle" accordingly.
- `src/specatom_hs/verdict_composition.py:115` (anchor: `if not evidence_refs and not DUAL_RUNTIMES <= declared`) — H0c: a verdict with no runtime evidence is admissible only when both dual runtimes are declared inapplicable (the program defines no function for the requirement); it stays `unknown` at G0/G1.
- `src/specatom_hs/verdict_composition.py:181` (anchor: `grades["G4"] = True`) — G4 comes only from Hypothesis evidence; requirement chains have none, so their G4 is false.
- `src/specatom_hs/verdict_composition.py:196` (anchor: `grades["G5"] = True`) — G5 needs every formal method the obligation lists.
- `src/specatom_hs/requirement_grading.py:416` (anchor: `project = compose_validation_verdict`) — requirement verdicts.
- `src/specatom_hs/evaluation_vertical.py:145` (anchor: `project = compose_validation_verdict(`) — admission verdict.

## 5. Validation plan: `validation_plan`

- `src/specatom_hs/validation_plan.py:95` (anchor: `def build_validation_plan_request`) — the plan request binds every current contract and obligation.
- `src/specatom_hs/validation_plan.py:156` (anchor: `self._operation = operation`) — authoring label: `independent-validation-author` or `fixture-validation-author`. When H3/H4 bring a real independent plan author, they use the first label; fixtures must keep the second.
- `src/specatom_hs/validation_plan.py:202` (anchor: `def submit_plan_review`) and `src/specatom_hs/validation_plan.py:235` (anchor: `def validate_plan_review_chain`) — hash-bound review and approval (unchanged).
- `src/specatom_hs/requirement_grading.py:376` (anchor: `def author(request)`) — requirement plan fixture author.
- `src/specatom_hs/evaluation_vertical.py:119` (anchor: `ValidationPlanCoordinator(author, operation=PLAN_OPERATION)`) — admission plan fixture author.
- `src/specatom_hs/dual_runtime.py:92` (anchor: `def run_approved_dual_runtime(`) — runs the implementations; expected values come only from the approved plan. H0c: a source of `None` means that runtime has no implementation of the requirement and is not run.
- `src/specatom_hs/dual_runtime.py:37` (anchor: `oracle_role = document["provenance"].get("operation")`) — H0c: the oracle role stamped on every observation comes from the plan's authoring operation.

## 6. Stage 9 projection

The response shape that H5's regression would freeze.

- `src/specatom_hs/evaluation_vertical.py:157` (anchor: `ancestry = {"stages"`) — ancestry nodes (admission chain, then every requirement chain at line 168).
- `src/specatom_hs/evaluation_vertical.py:194` (anchor: `evidence_projection = {`) — the projection: `verdicts` (one per requirement, with `requirement_id` and `source_span`), `admission_verdict`, `grading_basis`, `plan_review.author`, `requirement_residual_risk`.
- `src/specatom_hs/evaluation_vertical.py:215` (anchor: `"admission_verdict": admission_verdict,`) — admission verdict kept apart from requirement verdicts.
- `src/specatom_hs/evaluation_vertical.py:222` (anchor: `"release_metadata": {"stage10"`) — Stage 10 metadata; its mutation result is now reported as *declared*.
- `src/specatom_hs/vertical_acceptance.py:70` (anchor: `def mutation_report`) — declared, not executed.
- `webapp/templates/index.html:8` (anchor: `const names=`) — the browser renders only server fields (`evidenceView` on the same line).
- `src/specatom_hs/canary.py:84` (anchor: `def check_response`) — the deployment canary's expectations of this projection.
- `src/specatom_hs/evaluation_vertical.py:232` (anchor: `def reconcile_legacy_and_requirements`) and `webapp/app.py:75` (anchor: `reconcile_legacy_and_requirements(payload)`) — H0c projection rule: the legacy `semantic_validation.passed` and the requirement verdicts come from separate runs; when they disagree the response says so in `consistency` and every requirement is reported at most G2 (the composed vector stays in `composed_grade_achieved`).

### Subprocesses per `/api/evaluate` request

Before H0b a request ran the legacy MeTTa and Python programs (2 subprocesses) plus the Stage 4-7 backends of the admission chain (Hypothesis, TLC, Z3, Lean). H0b added one MeTTa and one Python subprocess per requirement; after H0c a runtime runs only where the profile program defines a function for the requirement. Counted through the real grading path by `tests/test_seam_map.py`, requirement-chain subprocesses per request: 01_greeting 4 (2 MeTTa, 2 Python), 02_task_list 6 (3 MeTTa, 3 Python), 03_forecast 1 (1 MeTTa, 0 Python).

## 7. The new `interpretation_trace` module (H1.1)

Not yet wired into the vertical. The natural joins: a trace move's `clause_id`/`span`
corresponds to the obligation's `domain.source_span` (byte offsets into the same
source bytes), and a trace can be validated against the exact source bytes the
chain admitted.

- `src/specatom_hs/interpretation_trace.py:46` (anchor: `MOVE_FIELDS = {`) — move fields, including `span`.
- `src/specatom_hs/interpretation_trace.py:177` (anchor: `def validate_trace`) — validation against source bytes and ledger.
- `src/specatom_hs/interpretation_trace.py:266` (anchor: `def build_trace`) — trace construction.
- `src/specatom_hs/requirement_grading.py:283` (anchor: `index = index_source`) — where H0b takes requirement spans from the source index; an interpreter's trace spans would replace this.
- `src/specatom_hs/requirement_grading.py:359` (anchor: `obligation_doc = build_semantic_artifact`) — where a trace reference would enter the obligation.

## Known gaps left for later stages

- The plan fixture and the harness were written by the same author as the reference implementations; the verdicts show internal consistency of two runtimes against a fixture, not independent validation.
- For the forecast example the MeTTa program defines only `eligible-train` (FORECAST-1) and the Python program defines only `main()`, which prints constants. H0b's harness stubs (`forecasts-for`, `split-report`, `compare-with-baseline`, Python `eligible_train`) were removed in H0c: FORECAST-1 has MeTTa evidence only and FORECAST-2..4 have none, so all four stay `unknown` at G0/G1 until the profile programs implement them.
- The legacy `semantic_validation.passed` for the forecast example is `true` (byte-exact output of the programs' own queries) while its requirement verdicts are `unknown`; the response reports this disagreement in `consistency`.
- The admission chain still reports `unknown` (G0, G1, G4): its obligation requires G3 but has no dual-runtime evidence of its own.
