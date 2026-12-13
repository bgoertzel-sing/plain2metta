"""Per-requirement grading of the admitted evaluation examples (H0b).

Each requirement of the reference logical IR gets its own graded chain:

    SemanticContract + ValidationObligation (spans from the logical IR and the
    source index) -> plan fixture with that requirement's cases -> plan review
    -> MeTTa and Python dual-runtime evidence -> compose_validation_verdict.

The grade vector of every verdict is computed by compose_validation_verdict
from the runtime evidence; nothing here writes a grade.  Each requirement is
its own project, so evidence for one requirement cannot be attached to
another's verdict (compose_validation_verdict only accepts artifacts of the
project it composes).

What the evidence is about, stated plainly:
* the plan is a hand-authored fixture (evaluation_requirement_checks.json,
  "plan_fixture"), not an independently authored plan;
* the implementations are the reviewed profile programs from
  evaluation_profiles.json plus the H0b harness ("harness"), which adds
  support definitions where a profile program did not implement a requirement.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Mapping

from .dual_runtime import run_approved_dual_runtime
from . import evaluation_sandbox
from .evaluation import behavior_profile_for_source, reference_logical_ir
from .phase3_review import Phase3Decision, Phase3ReviewLog
from .projects import ApprovalDecision, ArtifactKind, add_artifact, add_semantic_artifact, create_project, submit_phase3_review
from .semantic_artifacts import build_semantic_artifact
from .source_indexer import index_source
from .validation_plan import (
    PlanReview, RESPONSE_SCHEMA, ValidationPlanCoordinator, build_validation_plan_request,
    submit_plan_review, validation_plan_request_hash,
)
from .verdict_composition import compose_validation_verdict

CHECKS_PATH = Path(__file__).with_name("evaluation_requirement_checks.json")
CHECKS_SCHEMA = "plain2metta-evaluation-requirement-checks/v1"
PLAN_BACKEND = "deterministic-plan-fixture"
PLAN_MODEL = "hand-authored-fixture-v1"
PLAN_OPERATION = "fixture-validation-author"
PLAN_REVIEWER = "fixture-plan-reviewer"
GRADING_BASIS = (
    "Each requirement verdict is composed by compose_validation_verdict from MeTTa (Hyperon CLI) and "
    "Python runs of the reference implementations against that requirement's plan cases. The plan is a "
    "hand-authored fixture, not an independent author; the implementations are the reviewed profile "
    "programs plus the H0b requirement harness. G4-G6 stay false because no property, formal or "
    "proof evidence about the requirement exists; the Stage 4-7 backends grade only the admission obligation."
)
_STAMP = "2026-12-14T00:00:00Z"
_OBS = re.compile(r'\[\(Obs ("(?:[^"\\]|\\.)*") (.+)\)\]\Z')
_INT = re.compile(r"-?[0-9]+\Z")

# Resolved at call time so tests can substitute a runtime.
run_metta_reference = evaluation_sandbox.run_metta_reference
run_python_reference = evaluation_sandbox.run_python_reference


@lru_cache(maxsize=1)
def load_requirement_checks() -> dict[str, Any]:
    raw = json.loads(CHECKS_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or set(raw) != {"schema", "description", "profiles"} or raw["schema"] != CHECKS_SCHEMA:
        raise ValueError("unsupported requirement-check artifact")
    for name, profile in raw["profiles"].items():
        if not isinstance(profile, dict) or set(profile) != {"plan_fixture", "harness"}:
            raise ValueError(f"malformed requirement checks for profile {name}")
        harness = profile["harness"]
        if set(harness) != {"metta_support", "python_support", "calls"}:
            raise ValueError(f"malformed requirement harness for profile {name}")
        cases = []
        for requirement, items in profile["plan_fixture"].items():
            for item in items:
                if set(item) != {"case_id", "description", "expected"} or not item["case_id"].startswith(requirement + "/"):
                    raise ValueError(f"malformed plan case for {requirement}")
                if isinstance(item["expected"], float):
                    raise ValueError("binary-float plan oracle is not canonical")
                cases.append(item["case_id"])
        if len(cases) != len(set(cases)) or set(cases) != set(harness["calls"]):
            raise ValueError(f"plan cases and harness calls differ for profile {name}")
        for call in harness["calls"].values():
            if set(call) != {"metta", "python"}:
                raise ValueError(f"malformed harness call for profile {name}")
    return raw


def _metta_value(text: str) -> Any:
    if text == "True":
        return True
    if text == "False":
        return False
    if _INT.fullmatch(text):
        return int(text)
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return json.loads(text)
    return text  # an unreduced or structured atom, compared verbatim


def metta_observation_lines(stdout: str) -> str:
    """Translate Hyperon CLI output lines '[(Obs "case" value)]' to JSON Lines.

    Exactly one result per line is accepted; anything else (no result, several
    results, a bare value) is refused rather than guessed at.
    """
    lines = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        match = _OBS.match(line)
        if match is None or ")," in line.replace('\\"', ""):
            raise ValueError("MeTTa output is not exactly one (Obs case value) result per line: " + line[:80])
        lines.append(json.dumps({"case_id": json.loads(match.group(1)), "actual": _metta_value(match.group(2))},
                                sort_keys=True))
    if not lines:
        raise ValueError("MeTTa output has no (Obs case value) results")
    return "".join(line + "\n" for line in lines)


def _metta_observing(runner: Callable[..., Mapping[str, Any]]) -> Callable[[str], dict[str, Any]]:
    def run(program: str) -> dict[str, Any]:
        result = dict(runner(program))
        if result.get("exit_code") == 0:
            result["stdout"] = metta_observation_lines(result.get("stdout", ""))
        return result
    return run


def requirement_spans(source: str) -> dict[str, dict[str, Any]]:
    """Byte/line span of each logical-IR requirement's clause in the source."""
    document = reference_logical_ir(source)
    index = index_source(source, "evaluation.plain")
    spans = {}
    for obligation in document.obligations:
        markers = ["[id:%s]" % clause for clause in obligation.source_clause_ids]
        items = [item for item in index.items if all(marker in item.raw_text for marker in markers)]
        if len(items) != 1:
            raise ValueError(f"requirement {obligation.requirement_id} does not resolve to one source clause")
        span = items[0].span
        spans[obligation.requirement_id] = {
            "span_id": span.id, "start_byte": span.start_byte, "end_byte": span.end_byte,
            "start_line": span.start_line, "end_line": span.end_line,
        }
    return spans


def _metta_program(profile_metta: str, harness: Mapping[str, Any], case_ids: list[str]) -> str:
    # Keep the profile's definitions; drop its own '!' queries, whose output is
    # checked by the legacy byte-exact comparison in evaluation.py.
    definitions = "".join(line + "\n" for line in profile_metta.splitlines() if not line.lstrip().startswith("!"))
    queries = "".join("!(Obs %s %s)\n" % (json.dumps(case_id), harness["calls"][case_id]["metta"]) for case_id in case_ids)
    return "; reviewed profile definitions\n" + definitions + "; H0b requirement harness\n" + harness["metta_support"] + queries


def _python_program(profile_python: str, harness: Mapping[str, Any], case_ids: list[str]) -> str:
    calls = "".join("    (%r, lambda: %s),\n" % (case_id, harness["calls"][case_id]["python"]) for case_id in case_ids)
    return ("import json\n# reviewed profile definitions\n" + profile_python
            + "# H0b requirement harness\n" + harness["python_support"]
            + "_CASES = [\n" + calls + "]\n"
            + "for _case_id, _thunk in _CASES:\n"
            + "    print(json.dumps({'case_id': _case_id, 'actual': _thunk()}, sort_keys=True))\n")


def _ref(ref) -> dict[str, str]:
    return {"artifact_id": ref.artifact_id, "content_hash": ref.content_hash}


def _node(stage: int, kind: str, artifact) -> dict[str, Any]:
    return {"stage": stage, "kind": kind, "artifact_id": artifact.artifact_id,
            "content_hash": artifact.content_hash, "state": artifact.state.value,
            "upstream": [_ref(item) for item in artifact.upstream]}


def _reviewed_project(project_id: str, source: str):
    project = create_project(project_id, "Evaluation requirement grading", source)
    original = project.current(ArtifactKind.ORIGINAL_SPEC)
    project = add_artifact(project, ArtifactKind.ELABORATED_SPEC, source, (original.ref,))
    elaborated = project.current(ArtifactKind.ELABORATED_SPEC)
    project = add_artifact(project, ArtifactKind.TEST_SPEC, "Per-requirement dual-runtime plan cases.\n", (elaborated.ref,))
    tests = project.current(ArtifactKind.TEST_SPEC)
    return submit_phase3_review(project, Phase3ReviewLog(elaborated.ref, tests.ref, (
        Phase3Decision(elaborated.ref, ApprovalDecision.APPROVED, "source-reviewer", _STAMP, None, "Exact frozen example bytes"),
        Phase3Decision(tests.ref, ApprovalDecision.APPROVED, "source-reviewer", _STAMP, None, "Per-requirement plan cases"),
    )))


def _grade_one(source, logical, span, cases, profile, harness, metta_runner, python_runner):
    requirement = logical.requirement_id
    project = _reviewed_project("evaluation-requirement-" + requirement.lower(), source)
    reviewed = project.current(ArtifactKind.REVIEWED_ELABORATED_SPEC)
    clause_refs = [*logical.source_clause_ids, span["span_id"]]
    contract_doc = build_semantic_artifact("SemanticContract", reviewed.ref, [], {
        "producer": "requirement-contract-author", "version": "1", "operation": "author",
        "timestamp": _STAMP, "input_hashes": [reviewed.content_hash]}, {
        "contract_id": "contract:" + requirement, "source_clause_refs": clause_refs,
        "name": "Requirement_" + requirement.replace("-", "_"), "inputs": [], "output": "Bool",
        "preconditions": [],
        "postconditions": [{"op": "eq", "left": {"op": "var", "name": "result"},
                            "right": {"op": "literal", "type": "Bool", "value": True}}],
        "invariants": [], "effects": ["pure"], "temporal_constraints": [],
        "nondeterminism": {"policy": "deterministic", "ownership_locus": "reference-interpreter"},
        "environment_assumptions": [], "unresolved_holes": [],
    })
    project = add_semantic_artifact(project, contract_doc)
    contract = project.current(ArtifactKind.SEMANTIC_CONTRACT)
    case_ids = [case["case_id"] for case in cases]
    obligation_doc = build_semantic_artifact("ValidationObligation", reviewed.ref, [contract.ref], {
        "producer": "requirement-obligation-author", "version": "1", "operation": "author",
        "timestamp": _STAMP, "input_hashes": [reviewed.content_hash, contract.content_hash]}, {
        "obligation_id": "obligation:" + requirement, "contract_ref": _ref(contract.ref),
        "source_clause_refs": clause_refs,
        "claim": {"op": "dual-runtime-agreement-with-plan", "cases": case_ids},
        "required_grade": "G3", "admissible_methods": ["dual-runtime-example"],
        "domain": {"kind": "requirement-clause", "requirement_id": requirement,
                   "logical_ir": {"requirement_id": requirement,
                                  "planned_test_ids": list(logical.planned_test_ids),
                                  "source_clause_ids": list(logical.source_clause_ids)},
                   "source_span": span},
        "assumptions": [], "severity": "major", "unresolved": False,
    })
    project = add_semantic_artifact(project, obligation_doc)
    obligation = project.current(ArtifactKind.VALIDATION_OBLIGATION)

    def author(request):
        digest = validation_plan_request_hash(build_validation_plan_request(project))
        interaction = "h0b-requirement-plan-" + requirement
        return {"schema": RESPONSE_SCHEMA, "request_hash": digest, "plan_payload": {
            "plan_id": "plan:" + requirement, "reviewed_contract_refs": [_ref(contract.ref)],
            "author_provenance": {"role": "validation-author", "request_hash": digest,
                                  "backend": PLAN_BACKEND, "model": PLAN_MODEL, "interaction_id": interaction},
            "examples": [{"case_id": case["case_id"],
                          "input": {"requirement_id": requirement, "description": case["description"]},
                          "expected": case["expected"]} for case in cases],
            "generators": [], "properties": [], "metamorphic_relations": [], "state_models": [],
            "differential_oracles": [], "formal_tasks": [], "coverage_claims": [requirement]},
            "provenance": {"backend": PLAN_BACKEND, "model": PLAN_MODEL, "interaction_id": interaction,
                           "input_tokens": 0, "output_tokens": 0, "timestamp": _STAMP}}

    project = ValidationPlanCoordinator(author, operation=PLAN_OPERATION).synthesize(project)
    plan = project.current(ArtifactKind.VALIDATION_PLAN)
    project = submit_plan_review(project, PlanReview(plan.ref, ApprovalDecision.APPROVED, PLAN_REVIEWER,
                                                     "Plan fixture cases match the requirement clause", _STAMP))
    review = project.current(ArtifactKind.VALIDATION_PLAN_REVIEW)
    before = {item.artifact_id for item in project.artifacts if item.kind is ArtifactKind.RUNTIME_EVIDENCE}
    project = run_approved_dual_runtime(
        project, python_source=_python_program(profile.python, harness, case_ids),
        metta_source=_metta_program(profile.metta, harness, case_ids), timestamp=_STAMP,
        python_runner=python_runner, metta_runner=_metta_observing(metta_runner))
    evidence = [item for item in project.artifacts
                if item.kind is ArtifactKind.RUNTIME_EVIDENCE and item.artifact_id not in before]
    project = compose_validation_verdict(project, _ref(obligation.ref), _ref(contract.ref),
                                         [_ref(item.ref) for item in evidence], timestamp=_STAMP)
    verdict = project.current(ArtifactKind.VALIDATION_VERDICT)
    verdict_payload = json.loads(verdict.content)["payload"]
    return {
        "requirement_id": requirement,
        "source_span": span,
        "contract": contract_doc,
        "obligation": obligation_doc,
        "plan": json.loads(plan.content),
        "plan_review": json.loads(review.content),
        "evidence": [json.loads(item.content)["payload"] for item in evidence],
        "verdict": {"artifact_id": verdict.artifact_id, "content_hash": verdict.content_hash,
                    **verdict_payload, "requirement_id": requirement,
                    "obligation_id": obligation_doc["payload"]["obligation_id"], "source_span": span},
        "nodes": [
            _node(1, contract.kind.value, contract), _node(1, obligation.kind.value, obligation),
            _node(3, plan.kind.value, plan), _node(3, review.kind.value, review),
            *[_node(8, item.kind.value, item) for item in evidence],
            _node(8, verdict.kind.value, verdict),
        ],
    }


def grade_requirements(source: str, *, metta_runner: Callable[..., Mapping[str, Any]] | None = None,
                       python_runner: Callable[..., Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """Grade every requirement of an admitted example from dual-runtime evidence."""
    from .evaluation_vertical import _supported_sources
    if source not in _supported_sources():
        raise ValueError("unsupported or reworded evaluation input")
    profile = behavior_profile_for_source(source)
    if profile is None:
        raise ValueError("unsupported or reworded evaluation input: no reviewed behavior profile")
    checks = load_requirement_checks()["profiles"].get(profile.name)
    if checks is None:
        raise ValueError(f"no requirement checks for profile {profile.name}")
    document = reference_logical_ir(source)
    if [item.requirement_id for item in document.obligations] != list(checks["plan_fixture"]):
        raise ValueError("requirement checks do not cover exactly the logical-IR requirements")
    spans = requirement_spans(source)
    metta_runner = metta_runner or run_metta_reference
    python_runner = python_runner or run_python_reference
    chains = [_grade_one(source, logical, spans[logical.requirement_id],
                         checks["plan_fixture"][logical.requirement_id], profile, checks["harness"],
                         metta_runner, python_runner)
              for logical in document.obligations]
    return {"profile": profile.name, "grading_basis": GRADING_BASIS, "chains": chains}
