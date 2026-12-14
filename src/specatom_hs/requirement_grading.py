"""Per-requirement grading of the admitted evaluation examples (H0b, H0c).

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
  "plan_fixture"), not an independently authored plan; every observation
  carries the plan's role, fixture-validation-author;
* the implementations are the reviewed profile programs from
  evaluation_profiles.json, unchanged.  The harness only adds call expressions
  and MeTTa projection observers; load_requirement_checks refuses a call that
  does not invoke a function the profile program defines, and an observer
  that does more than project a field out of a constructor the program builds.
  Where the program defines no function for a requirement in a runtime, that
  runtime is recorded as inapplicable and the verdict cannot reach G3;
* a MeTTa run that exits 0 but prints an (Error ...) atom, nothing, several
  results for a case, or misses a case is a runtime failure on the evidence
  (runtime_failure), so the verdict is unknown with G2 false.
"""
from __future__ import annotations

import ast
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Mapping

from .dual_runtime import run_approved_dual_runtime
from . import evaluation_sandbox
from .evaluation import _profiles, behavior_profile_for_source, reference_logical_ir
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
CHECKS_SCHEMA = "plain2metta-evaluation-requirement-checks/v2"
PLAN_BACKEND = "deterministic-plan-fixture"
PLAN_MODEL = "hand-authored-fixture-v1"
PLAN_OPERATION = "fixture-validation-author"
PLAN_REVIEWER = "fixture-plan-reviewer"
GRADING_BASIS = (
    "Each requirement verdict is composed by compose_validation_verdict from MeTTa (Hyperon CLI) and "
    "Python runs of the reviewed profile programs against that requirement's plan cases. The plan is a "
    "hand-authored fixture, not an independent author. The harness only calls functions the profile "
    "programs define (plus MeTTa field projections); where a program defines no function for a "
    "requirement, that runtime is inapplicable and the verdict stays below G3. G4-G6 stay false because "
    "no property, formal or proof evidence about the requirement exists; the Stage 4-7 backends grade "
    "only the admission obligation."
)
RUNTIME_NAMES = {"metta": "hyperon-metta", "python": "python-reference"}
PYTHON_BUILTINS = frozenset({"len"})
_STAMP = "2026-12-14T00:00:00Z"
_OBS = re.compile(r'\[\(Obs ("(?:[^"\\]|\\.)*") (.+)\)\]\Z')
_INT = re.compile(r"-?[0-9]+\Z")
_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
_METTA_DEF = re.compile(r"\(=\s*\(([^\s()\"]+)")
_METTA_HEAD = re.compile(r"\(\s*([^\s()\"]+)")
# An observer projects a field out of a constructor the program builds, or tags
# which constructor it is: (= (obs (Ctor $a $b)) $a) or (= (obs (Ctor $a)) "tag").
_OBSERVER = re.compile(r'\(= \(([\w-]+) \(([A-Z][\w-]*)((?: \$[\w-]+)+)\)\) (\$[\w-]+|"[\w-]*")\)\Z')

# Resolved at call time so tests can substitute a runtime.
run_metta_reference = evaluation_sandbox.run_metta_reference
run_python_reference = evaluation_sandbox.run_python_reference


def metta_program_functions(program: str) -> frozenset[str]:
    """Function names the MeTTa program defines with (= (name ...) ...)."""
    return frozenset(_METTA_DEF.findall(_STRING.sub('""', program)))


def python_program_functions(program: str) -> frozenset[str]:
    """Top-level functions of the Python program, except its main() driver."""
    return frozenset(node.name for node in ast.parse(program).body
                     if isinstance(node, ast.FunctionDef) and node.name != "main")


def _observers(text: str, program: str, defined: frozenset[str], label: str) -> frozenset[str]:
    names = set()
    for line in text.splitlines():
        if not line.strip():
            continue
        match = _OBSERVER.fullmatch(line.strip())
        if match is None:
            raise ValueError(f"{label}: MeTTa observer is not a field projection: {line[:80]}")
        name, constructor, variables, result = match.groups()
        variables = variables.split()
        if (result.startswith("$") and result not in variables) or len(set(variables)) != len(variables):
            raise ValueError(f"{label}: MeTTa observer {name} does not project a constructor field")
        if name in defined or constructor in defined:
            raise ValueError(f"{label}: MeTTa observer {name} redefines a program function")
        if "(" + constructor + " " not in _STRING.sub('""', program):
            raise ValueError(f"{label}: MeTTa observer {name} projects {constructor}, which the program never builds")
        names.add(name)
    return frozenset(names)


def _metta_call_functions(expression: str, defined: frozenset[str], observers: frozenset[str], label: str) -> frozenset[str]:
    heads = _METTA_HEAD.findall(_STRING.sub('""', expression))
    unknown = sorted(set(heads) - defined - observers)
    if unknown:
        raise ValueError(f"{label}: MeTTa call uses {', '.join(unknown)}, not defined by the reviewed profile program")
    called = frozenset(heads) & defined
    if not called:
        raise ValueError(f"{label}: MeTTa call invokes no function defined by the reviewed profile program")
    return called


def _python_call_functions(expression: str, defined: frozenset[str], label: str) -> frozenset[str]:
    tree = ast.parse(expression, mode="eval")
    allowed = (ast.Expression, ast.Call, ast.Name, ast.Constant, ast.Subscript, ast.Load)
    called = set()
    for node in ast.walk(tree):
        if not isinstance(node, allowed) and type(node).__name__ != "Index":
            raise ValueError(f"{label}: Python call uses {type(node).__name__}, which a harness call may not")
        if isinstance(node, ast.Name) and node.id not in defined | PYTHON_BUILTINS:
            raise ValueError(f"{label}: Python call uses {node.id}, not defined by the reviewed profile program")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise ValueError(f"{label}: Python call target is not a plain function name")
            if node.func.id in defined:
                called.add(node.func.id)
    if not called:
        raise ValueError(f"{label}: Python call invokes no function defined by the reviewed profile program")
    return frozenset(called)


def _call_functions(name: str, profile, harness: Mapping[str, Any]) -> dict[str, dict[str, frozenset[str]]]:
    metta_defined = metta_program_functions("".join(
        line + "\n" for line in profile.metta.splitlines() if not line.lstrip().startswith("!")))
    python_defined = python_program_functions(profile.python)
    observers = _observers(harness["metta_observers"], profile.metta, metta_defined, name)
    result = {}
    for case_id, call in harness["calls"].items():
        label = f"{name} {case_id}"
        result[case_id] = {
            "metta": frozenset() if call["metta"] is None
            else _metta_call_functions(call["metta"], metta_defined, observers, label),
            "python": frozenset() if call["python"] is None
            else _python_call_functions(call["python"], python_defined, label),
        }
    return result


def validate_requirement_checks(raw: Any) -> dict[str, Any]:
    """Refuse a check artifact whose harness implements behaviour itself."""
    if not isinstance(raw, dict) or set(raw) != {"schema", "description", "profiles"} or raw["schema"] != CHECKS_SCHEMA:
        raise ValueError("unsupported requirement-check artifact")
    programs = {profile.name: profile for profile in _profiles()}
    for name, profile in raw["profiles"].items():
        if not isinstance(profile, dict) or set(profile) != {"plan_fixture", "harness"}:
            raise ValueError(f"malformed requirement checks for profile {name}")
        if name not in programs:
            raise ValueError(f"requirement checks name an unknown profile {name}")
        harness = profile["harness"]
        if not isinstance(harness, dict) or set(harness) != {"metta_observers", "calls"} or not isinstance(harness["metta_observers"], str):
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
            if not isinstance(call, dict) or set(call) != {"metta", "python"} or any(
                    value is not None and (not isinstance(value, str) or not value.strip()) for value in call.values()):
                raise ValueError(f"malformed harness call for profile {name}")
        for requirement, items in profile["plan_fixture"].items():
            for runtime in ("metta", "python"):
                present = {harness["calls"][item["case_id"]][runtime] is not None for item in items}
                if len(present) != 1:
                    raise ValueError(f"{name} {requirement}: {runtime} calls cover some plan cases but not all")
        _call_functions(name, programs[name], harness)
    return raw


@lru_cache(maxsize=1)
def load_requirement_checks() -> dict[str, Any]:
    return validate_requirement_checks(json.loads(CHECKS_PATH.read_text(encoding="utf-8")))


def harness_program_functions(profile_name: str) -> dict[str, dict[str, frozenset[str]]]:
    """For each plan case, the program-defined functions each runtime's call invokes."""
    programs = {profile.name: profile for profile in _profiles()}
    return _call_functions(profile_name, programs[profile_name],
                           load_requirement_checks()["profiles"][profile_name]["harness"])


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


def metta_output_failure(stdout: str, case_ids: list[str]) -> str | None:
    """Why a MeTTa run that exited 0 still gave no usable observations, or None.

    Hyperon reports type and reduction errors as (Error ...) atoms with exit
    status 0; no output, several results for one query, and a missing case also
    exit 0.  Each is a runtime failure, never an observation to compare.
    """
    for line in stdout.splitlines():
        if "(Error " in line:
            return "MeTTa reported an error atom with exit 0: " + line.strip()[:200]
    try:
        lines = metta_observation_lines(stdout)
    except ValueError as error:
        return str(error) + " (exit 0)"
    seen = [json.loads(line)["case_id"] for line in lines.splitlines()]
    missing = [case for case in case_ids if case not in seen]
    if missing:
        return "MeTTa omitted plan case(s) with exit 0: " + ", ".join(missing)
    extra = sorted({case for case in seen if case not in case_ids or seen.count(case) > 1})
    if extra:
        return "MeTTa printed unplanned or repeated case(s) with exit 0: " + ", ".join(extra)
    return None


def _metta_observing(runner: Callable[..., Mapping[str, Any]], case_ids: list[str]) -> Callable[[str], dict[str, Any]]:
    def run(program: str) -> dict[str, Any]:
        result = dict(runner(program))
        if result.get("exit_code") == 0:
            failure = metta_output_failure(result.get("stdout", ""), case_ids)
            if failure is None:
                result["stdout"] = metta_observation_lines(result.get("stdout", ""))
            else:
                result["runtime_failure"] = failure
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
    return ("; reviewed profile definitions\n" + definitions
            + "; requirement call harness: field observers and calls only\n" + harness["metta_observers"] + queries)


def _python_program(profile_python: str, harness: Mapping[str, Any], case_ids: list[str]) -> str:
    calls = "".join("    (%r, lambda: %s),\n" % (case_id, harness["calls"][case_id]["python"]) for case_id in case_ids)
    return ("import json\n# reviewed profile definitions\n" + profile_python
            + "# requirement call harness: calls only\n"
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
    # A runtime runs only where its profile program defines a function for this
    # requirement (validate_requirement_checks makes coverage all-or-nothing).
    applicable = {runtime: all(harness["calls"][case_id][runtime] is not None for case_id in case_ids)
                  for runtime in RUNTIME_NAMES}
    inapplicable = [{"runtime": RUNTIME_NAMES[runtime],
                     "justification": "the reviewed profile program defines no %s function for %s, so no %s "
                                      "evidence about the requirement exists" % (
                                          "MeTTa" if runtime == "metta" else "Python", requirement,
                                          "MeTTa" if runtime == "metta" else "Python")}
                    for runtime in RUNTIME_NAMES if not applicable[runtime]]
    if any(applicable.values()):
        project = run_approved_dual_runtime(
            project,
            python_source=_python_program(profile.python, harness, case_ids) if applicable["python"] else None,
            metta_source=_metta_program(profile.metta, harness, case_ids) if applicable["metta"] else None,
            timestamp=_STAMP, python_runner=python_runner,
            metta_runner=_metta_observing(metta_runner, case_ids))
    evidence = [item for item in project.artifacts
                if item.kind is ArtifactKind.RUNTIME_EVIDENCE and item.artifact_id not in before]
    project = compose_validation_verdict(project, _ref(obligation.ref), _ref(contract.ref),
                                         [_ref(item.ref) for item in evidence], timestamp=_STAMP,
                                         inapplicable_backends=inapplicable)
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
