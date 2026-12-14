"""Deployment canary checks for /api/evaluate responses (H0b).

The 2026-08-18 VM2 canary only checked that response keys existed, so it passed
responses in which MeTTa had panicked and semantic validation had failed.
check_response() checks what the response claims instead: semantic validation
passed, both runtimes exited 0, every requirement of the example has exactly
one verdict, and every verdict has the expected status, grade vector and
number of runtime evidence references, and the legacy/requirement consistency
block says what it should (H0c: the forecast requirements stay below G3 because
the forecast profile programs define no function for FORECAST-2..4 and no
Python function for FORECAST-1, so legacy and requirement verdicts disagree).

Usage: python -m specatom_hs.canary NAME=RESPONSE.json [NAME=RESPONSE.json ...]
(NAME is the example stem, e.g. 03_forecast).  Exits 1 and lists every problem.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Mapping

RELEASE_ID = "plain2metta-r02-stage10-20260817"
EVIDENCE_SCHEMA = "plain2metta-evaluation-evidence/v1"
GRADES = tuple(f"G{i}" for i in range(7))
REQUIREMENT_VECTOR = {"G0": True, "G1": True, "G2": True, "G3": True, "G4": False, "G5": False, "G6": False}
REQUIREMENT_STATUS = "pass"
# Below G3: no dual-runtime evidence, because the program lacks the function.
UNCOVERED_VECTOR = {"G0": True, "G1": True, "G2": False, "G3": False, "G4": False, "G5": False, "G6": False}
UNCOVERED_STATUS = "unknown"
DUAL = (REQUIREMENT_VECTOR, REQUIREMENT_STATUS, 2)
# The admission obligation (exact source bytes) is graded by Stages 4-7 only.
ADMISSION_VECTOR = {"G0": True, "G1": True, "G2": False, "G3": False, "G4": True, "G5": False, "G6": False}
ADMISSION_STATUS = "unknown"
EXAMPLES: dict[str, dict[str, Any]] = {
    "01_greeting": {"profile": "greeting-trace-v1", "requirements": ["GREET-1", "GREET-2"],
                    "expected": {"GREET-1": DUAL, "GREET-2": DUAL}, "consistent": True},
    "02_task_list": {"profile": "task-validation-owner-v1", "requirements": ["TASK-1", "TASK-2", "TASK-3"],
                     "expected": {"TASK-1": DUAL, "TASK-2": DUAL, "TASK-3": DUAL}, "consistent": True},
    "03_forecast": {"profile": "forecast-split-horizon-baseline-v1",
                    "requirements": ["FORECAST-1", "FORECAST-2", "FORECAST-3", "FORECAST-4"],
                    # FORECAST-1: MeTTa evidence only (eligible-train); the rest: none.
                    "expected": {"FORECAST-1": (UNCOVERED_VECTOR, UNCOVERED_STATUS, 1),
                                 "FORECAST-2": (UNCOVERED_VECTOR, UNCOVERED_STATUS, 0),
                                 "FORECAST-3": (UNCOVERED_VECTOR, UNCOVERED_STATUS, 0),
                                 "FORECAST-4": (UNCOVERED_VECTOR, UNCOVERED_STATUS, 0)},
                    "consistent": False},
}


def _get(payload: Any, path: str) -> Any:
    value = payload
    for key in path.split("."):
        if not isinstance(value, Mapping) or key not in value:
            return _MISSING
        value = value[key]
    return value


_MISSING = object()


def _vector_problems(label: str, verdict: Mapping[str, Any], vector: Mapping[str, bool], status: str,
                     evidence_count: int | None = None) -> list[str]:
    problems = []
    if verdict.get("status") != status:
        problems.append(f"{label}: status is {verdict.get('status')!r}, expected {status!r}")
    actual = _get(verdict, "grade_achieved.vector")
    if not isinstance(actual, Mapping) or set(actual) != set(GRADES):
        return problems + [f"{label}: grade vector is missing or not G0-G6"]
    for grade in GRADES:
        if actual[grade] is not vector[grade]:
            problems.append(f"{label}: {grade} is {actual[grade]}, expected {vector[grade]}")
    refs = verdict.get("runtime_evidence_refs")
    if evidence_count is None:
        if not refs:
            problems.append(f"{label}: no runtime evidence references")
    elif not isinstance(refs, list) or len(refs) != evidence_count:
        problems.append(f"{label}: {len(refs) if isinstance(refs, list) else 'no'} runtime evidence references, "
                        f"expected {evidence_count}")
    return problems


def check_response(name: str, payload: Mapping[str, Any]) -> list[str]:
    """Every problem with one example's /api/evaluate response; [] when it is as expected."""
    if name not in EXAMPLES:
        return [f"{name}: unknown example"]
    expected = EXAMPLES[name]
    problems = []
    checks = {
        "semantic_validation.passed": True,
        "semantic_validation.profile": expected["profile"],
        "sandbox.metta.exit_code": 0,
        "sandbox.python.exit_code": 0,
        "evidence_projection.schema": EVIDENCE_SCHEMA,
        "evidence_projection.release_metadata.stage10.release_id": RELEASE_ID,
    }
    for path, wanted in checks.items():
        value = _get(payload, path)
        if value is _MISSING:
            problems.append(f"{name}: {path} is missing")
        elif value != wanted or type(value) is not type(wanted):
            problems.append(f"{name}: {path} is {value!r}, expected {wanted!r}")
    stages = _get(payload, "ancestry.stages")
    if stages != list(range(1, 9)):
        problems.append(f"{name}: ancestry.stages is {stages!r}, expected 1-8")
    verdicts = _get(payload, "evidence_projection.verdicts")
    verdicts = verdicts if isinstance(verdicts, list) else []
    by_requirement: dict[str, list[Mapping[str, Any]]] = {}
    for verdict in verdicts:
        requirement = verdict.get("requirement_id") if isinstance(verdict, Mapping) else None
        by_requirement.setdefault(str(requirement), []).append(verdict)
    for requirement in expected["requirements"]:
        found = by_requirement.pop(requirement, [])
        if len(found) != 1:
            problems.append(f"{name}: {requirement}: expected one requirement verdict, found {len(found)}")
            continue
        vector, status, count = expected["expected"][requirement]
        problems += _vector_problems(f"{name}: {requirement}", found[0], vector, status, count)
    agree = _get(payload, "consistency.agree")
    if agree is _MISSING or agree is not expected["consistent"]:
        problems.append(f"{name}: consistency.agree is {None if agree is _MISSING else agree!r}, "
                        f"expected {expected['consistent']!r}")
    for requirement in sorted(by_requirement):
        problems.append(f"{name}: unexpected verdict for requirement {requirement}")
    admission = _get(payload, "evidence_projection.admission_verdict")
    if not isinstance(admission, Mapping):
        problems.append(f"{name}: evidence_projection.admission_verdict is missing")
    else:
        problems += _vector_problems(f"{name}: admission", admission, ADMISSION_VECTOR, ADMISSION_STATUS)
    return problems


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or any("=" not in item for item in argv):
        print("usage: python -m specatom_hs.canary NAME=RESPONSE.json [NAME=RESPONSE.json ...]", file=sys.stderr)
        return 2
    problems = []
    for item in argv:
        name, path = item.split("=", 1)
        problems += check_response(name, json.loads(Path(path).read_text(encoding="utf-8")))
        print(f"canary: {name}: checked {path}")
    for problem in problems:
        print(f"canary FAILED: {problem}", file=sys.stderr)
    if not problems:
        print(f"canary: pass ({len(argv)} responses: semantic validation, runtimes, requirement grades)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
