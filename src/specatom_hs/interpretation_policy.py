"""H1.2 policy table v1, receipt schema, and question-dispatch contract (plain2metta v3 s6.3-6.4, A.4.2 c-e).

Plain implementation: the policy table is a versioned JSON data file, the gate is deterministic
rules over it, receipts are canonical-JSON documents hashed like the artifact spine. See
docs/design/h1/h1-2-policy.md. Every failure raises PolicyError (a TraceError) with a stable code.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from . import interpretation_trace as it

POLICY_SCHEMA = "plain2metta-policy-table/v1"
RECEIPT_SCHEMA = "plain2metta-interpretation-receipt/v1"
QRECEIPT_SCHEMA = "plain2metta-question-receipt/v1"
DEFAULT_POLICY_PATH = Path(__file__).with_name("interpretation_policy_v1.json")

POLICY_FIELDS = {"schema", "policy_id", "version", "review", "question_budget", "rows"}
REVIEW_FIELDS = {"procedure", "approved_by", "approved_at"}
ROW_FIELDS = {"risk", "sinks", "auto_commit", "min_families", "min_skeptic_budget"}
RECEIPT_FIELDS = {"schema", "receipt_id", "trace_id", "trace_ref", "move_id", "clause_id", "proposed_by",
                  "families_concurred", "skeptic", "settled_by", "policy_ref", "reading_hash"}
SKEPTIC_FIELDS = {"budget", "attacks"}
QUESTION_FIELDS = {"question_id", "move_id", "clause_id", "text", "alternatives", "rank"}
ANSWER_FIELDS = {"question_id", "move_id", "choice", "answered_by", "answered_at", "trace_ref"}
MAX_QUESTION_CHARS = 240


class PolicyError(it.TraceError):
    """Policy / receipt / dispatch failure with a stable code."""


def _fail(code: str, message: str) -> None:
    raise PolicyError(code, message)


def _exact(value: object, fields: set[str], label: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        _fail("malformed", f"{label} must be an object")
    if set(value) != fields:
        _fail("malformed", f"{label} fields {sorted(set(value) ^ fields)} missing or unexpected")
    return value


def _int(value: object, label: str, low: int = 0) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < low:
        _fail("malformed", f"{label} must be an integer >= {low}")
    return value


def _text(value: object, label: str) -> str:
    try:
        return it._text(value, label)
    except it.TraceError as exc:
        _fail(exc.code, str(exc))


def _hid(document: Mapping[str, Any], field: str, prefix: str) -> str:
    body = {k: v for k, v in document.items() if k != field}
    return prefix + it.content_hash(body)[len("sha256:"):][:24]


def policy_id(document: Mapping[str, Any]) -> str:
    return _hid(document, "policy_id", "policy-")


def receipt_id(document: Mapping[str, Any]) -> str:
    return _hid(document, "receipt_id", "receipt-")


# ---------------------------------------------------------------- policy table
def validate_policy(document: object) -> Mapping[str, Any]:
    doc = _exact(document, POLICY_FIELDS, "policy")
    if doc["schema"] != POLICY_SCHEMA:
        _fail("malformed", f"policy schema must be {POLICY_SCHEMA}")
    _int(doc["version"], "version", 1)
    _int(doc["question_budget"], "question_budget")
    review = _exact(doc["review"], REVIEW_FIELDS, "review")
    for k in REVIEW_FIELDS:
        _text(review[k], f"review.{k}")
    rows = doc["rows"]
    if not isinstance(rows, dict):
        _fail("malformed", "rows must be an object")
    for cls in it.MOVE_CLASSES:
        if cls not in rows:
            _fail("missing_class", f"policy has no row for {cls}")
    for cls, row in rows.items():
        if cls not in it.MOVE_CLASSES:
            _fail("malformed", f"unknown move class {cls!r}")
        _exact(row, ROW_FIELDS, f"rows.{cls}")
        if row["risk"] != it.MOVE_CLASSES[cls]["risk"]:
            _fail("risk_mismatch", f"{cls}: risk {row['risk']!r} != taxonomy {it.MOVE_CLASSES[cls]['risk']!r}")
        sinks = row["sinks"]
        if not isinstance(sinks, list) or not sinks:
            _fail("malformed", f"rows.{cls}.sinks must be a non-empty list")
        if not all(isinstance(x, str) for x in sinks):
            _fail("malformed", f"rows.{cls}.sinks must be strings")
        if len(set(sinks)) != len(sinks):
            _fail("duplicate", f"rows.{cls}.sinks repeats a sink")
        if not isinstance(row["auto_commit"], bool):
            _fail("malformed", f"rows.{cls}.auto_commit must be boolean")
        # Non-negotiable (s6.3): consensus never auto-commits a high-risk class.
        if row["risk"] == "high" and (row["auto_commit"] or "consensus" in sinks):
            _fail("high_risk_auto_commit", f"{cls} is high risk and may not auto-commit")
        for sink in sinks:
            if sink not in it.MOVE_CLASSES[cls]["sinks"]:
                _fail("bad_sink", f"{cls}: sink {sink!r} not admitted by the taxonomy")
        if ("consensus" in sinks) != row["auto_commit"]:
            _fail("malformed", f"{cls}: auto_commit must be true exactly when consensus is a sink")
        _int(row["min_families"], f"rows.{cls}.min_families", 1)
        _int(row["min_skeptic_budget"], f"rows.{cls}.min_skeptic_budget")
        if row["auto_commit"] and row["min_families"] < 2:
            _fail("malformed", f"{cls}: consensus needs min_families >= 2")
    if doc["policy_id"] != policy_id(doc):
        _fail("hash_mismatch", "policy_id does not match content")
    return doc


def load_policy_file(path: str | Path) -> Mapping[str, Any]:
    raw = Path(path).read_bytes()
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        _fail("malformed", f"{path}: {exc}")
    return validate_policy(document)


def gate_move(policy: Mapping[str, Any], move: Mapping[str, Any]) -> None:
    """Deterministic gate: may this move be committed under this policy table?"""
    row = policy["rows"].get(move.get("move_class"))
    if row is None:
        _fail("missing_class", f"no policy row for {move.get('move_class')!r}")
    sink = move.get("sink")
    if sink not in row["sinks"]:
        _fail("bad_sink", f"{move['move_class']}: sink {sink!r} not allowed by policy v{policy['version']}")
    if sink == "consensus":
        if len(set(move.get("families", []))) < row["min_families"]:
            _fail("insufficient_families", f"consensus needs {row['min_families']} model families")
        if move.get("settlement", {}).get("skeptic_budget", -1) < row["min_skeptic_budget"]:
            _fail("skeptic_budget", f"consensus needs skeptic budget >= {row['min_skeptic_budget']}")


# ---------------------------------------------------------------- receipts (s6.4)
def trace_ref(trace: Mapping[str, Any]) -> str:
    """Content hash of the whole trace document: any edit to the trace makes receipts stale."""
    return it.content_hash(trace)


def _move(trace: Mapping[str, Any], move_id: str) -> Mapping[str, Any]:
    for m in trace["moves"]:
        if m["move_id"] == move_id:
            return m
    _fail("stale_ref", f"move {move_id!r} not in trace {trace['trace_id']}")


def build_receipt(*, trace: Mapping[str, Any], policy: Mapping[str, Any], move_id: str,
                  proposed_by: str, skeptic: Mapping[str, Any]) -> dict[str, Any]:
    try:  # H1.2b finding 3: refuse a forged or malformed trace before recording it
        it.validate_trace(trace)
    except PolicyError:
        raise
    except it.TraceError as exc:
        _fail(exc.code, f"build_receipt refuses trace: {exc}")
    move = _move(trace, move_id)
    gate_move(policy, move)
    doc = {"schema": RECEIPT_SCHEMA, "trace_id": trace["trace_id"], "trace_ref": trace_ref(trace),
           "move_id": move_id, "clause_id": move["clause_id"], "proposed_by": proposed_by,
           "families_concurred": list(move["families"]), "skeptic": copy.deepcopy(dict(skeptic)),
           "settled_by": {"sink": move["sink"], "settlement": copy.deepcopy(move["settlement"])},
           "policy_ref": {"policy_id": policy["policy_id"], "version": policy["version"]},
           "reading_hash": it.content_hash(move["reading"])}  # H1.2b finding 2
    doc["receipt_id"] = receipt_id(doc)
    validate_receipt(doc, trace=trace, policy=policy)
    return doc


def validate_receipt(document: object, *, trace: Mapping[str, Any] | None = None,
                     policy: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
    doc = _exact(document, RECEIPT_FIELDS, "receipt")
    if doc["schema"] != RECEIPT_SCHEMA:
        _fail("malformed", f"receipt schema must be {RECEIPT_SCHEMA}")
    try:
        it._json_value(doc, "receipt")
    except it.TraceError as exc:
        _fail(exc.code, str(exc))
    for k in ("trace_id", "move_id", "clause_id", "proposed_by"):
        _text(doc[k], k)
    if not isinstance(doc["trace_ref"], str) or not it._HASH.match(doc["trace_ref"]):
        _fail("malformed", "trace_ref must be sha256:<64 hex>")
    if not isinstance(doc["reading_hash"], str) or not it._HASH.match(doc["reading_hash"]):
        _fail("malformed", "reading_hash must be sha256:<64 hex>")
    fams = doc["families_concurred"]
    if not isinstance(fams, list) or not fams:
        _fail("malformed", "families_concurred must be a non-empty list")
    sk = _exact(doc["skeptic"], SKEPTIC_FIELDS, "skeptic")
    _int(sk["budget"], "skeptic.budget")
    if not isinstance(sk["attacks"], list):
        _fail("malformed", "skeptic.attacks must be a list")
    sb = _exact(doc["settled_by"], {"sink", "settlement"}, "settled_by")
    if not isinstance(sb["sink"], str):
        _fail("malformed", "settled_by.sink must be a string")
    if sb["sink"] not in it.SINKS:
        _fail("bad_sink", f"unknown sink {sb['sink']!r}")
    pr = _exact(doc["policy_ref"], {"policy_id", "version"}, "policy_ref")
    _int(pr["version"], "policy_ref.version", 1)
    if doc["receipt_id"] != receipt_id(doc):
        _fail("hash_mismatch", "receipt_id does not match content")
    if trace is not None:
        if doc["trace_ref"] != trace_ref(trace) or doc["trace_id"] != trace["trace_id"]:
            _fail("stale_ref", "receipt refers to a different trace")
        move = _move(trace, doc["move_id"])
        if (move["clause_id"] != doc["clause_id"] or move["sink"] != sb["sink"]
                or move["settlement"] != sb["settlement"] or list(move["families"]) != fams
                or it.content_hash(move["reading"]) != doc["reading_hash"]):
            _fail("stale_ref", "receipt disagrees with the move it records")
    if policy is not None and (pr["policy_id"], pr["version"]) != (policy["policy_id"], policy["version"]):
        _fail("stale_ref", "receipt refers to a different policy table")
    return doc


# ---------------------------------------------------------------- question dispatch
def question(*, move_id: str, clause_id: str, text: str, alternatives: Iterable[str], rank: int) -> dict[str, Any]:
    """A discriminating question. Phrasing rules (h1-2-policy.md s6): one question ending in '?',
    names its clause id, <= MAX_QUESTION_CHARS, at least two distinct alternatives."""
    _text(text, "question.text")
    alts = list(alternatives)
    if len(text) > MAX_QUESTION_CHARS:
        _fail("bad_phrasing", f"question longer than {MAX_QUESTION_CHARS} characters")
    if not text.rstrip().endswith("?") or text.count("?") != 1:
        _fail("bad_phrasing", "exactly one question, ending in '?'")
    # H1.2b review-1 #5: exact clause match, so "R-10" does not name "R-1"
    if re.search(r"(?<![A-Za-z0-9_.:-])" + re.escape(clause_id) + r"(?![A-Za-z0-9_-])", text) is None:
        _fail("bad_phrasing", f"question must name its clause {clause_id}")
    if len(alts) < 2 or len(set(alts)) != len(alts):
        _fail("bad_phrasing", "need at least two distinct alternatives")
    for a in alts:
        _text(a, "alternative")
    q = {"move_id": move_id, "clause_id": clause_id, "text": text, "alternatives": alts, "rank": _int(rank, "rank")}
    q["question_id"] = "q-" + it.content_hash(q)[len("sha256:"):][:24]
    return q


def dispatch(questions: Iterable[Mapping[str, Any]], *, trace: Mapping[str, Any],
             policy: Mapping[str, Any] | None = None, budget: int | None = None) -> dict[str, Any]:
    """Dispatch the `budget` best-ranked questions; everything below the budget line becomes a hole
    (never a silent commitment). Every question gets a receipt either way.
    H1.2b finding 5: with a policy, the budget defaults to policy.question_budget and may not exceed it."""
    if policy is not None:
        cap = _int(policy["question_budget"], "question_budget")
        if budget is None:
            budget = cap
        elif _int(budget, "budget") > cap:
            _fail("over_budget", f"budget {budget} exceeds policy question_budget {cap}")
    if budget is None:
        _fail("malformed", "dispatch needs a policy or an explicit budget")
    _int(budget, "budget")
    ref = trace_ref(trace)
    qs = sorted((dict(_exact(q, QUESTION_FIELDS, "question")) for q in questions),
                key=lambda q: (q["rank"], q["question_id"]))
    if len({q["question_id"] for q in qs}) != len(qs):
        _fail("duplicate", "question dispatched twice")
    out: dict[str, Any] = {"dispatched": [], "holes": [], "receipts": []}
    for pos, q in enumerate(qs):
        _move(trace, q["move_id"])
        status = "dispatched" if pos < budget else "over_budget"
        entry = {**q, "trace_ref": ref}
        if status == "dispatched":
            out["dispatched"].append(entry)
        else:
            out["holes"].append({**entry, "hole_kind": "over_budget"})
        out["receipts"].append({"schema": QRECEIPT_SCHEMA, "question_id": q["question_id"], "move_id": q["move_id"],
                                "status": status, "position": pos, "budget": budget, "trace_ref": ref})
    return out


def answer(entry: Mapping[str, Any], *, choice: str, answered_by: str, answered_at: str) -> dict[str, Any]:
    return {"question_id": entry["question_id"], "move_id": entry["move_id"], "choice": choice,
            "answered_by": answered_by, "answered_at": answered_at, "trace_ref": entry["trace_ref"]}


def _dependents(trace: Mapping[str, Any], move_id: str) -> list[str]:
    seen, todo = {move_id}, [move_id]
    while todo:
        cur = todo.pop()
        for m in trace["moves"]:
            if cur in m["depends_on"] and m["move_id"] not in seen:
                seen.add(m["move_id"]); todo.append(m["move_id"])
    return sorted(seen)


def intake(ans: Mapping[str, Any], *, dispatched: Iterable[Mapping[str, Any]], trace: Mapping[str, Any],
           holes: Iterable[Mapping[str, Any]] = (), answered: Iterable[str] = ()) -> dict[str, Any]:
    """Answer intake. stale: the trace changed since dispatch, nothing applied (re-ask).
    accepted: answer to an open question. late_reopened: answer to a question that had already
    become an over-budget hole; the hole and every transitive dependent are invalidated."""
    a = _exact(ans, ANSWER_FIELDS, "answer")
    for k in ANSWER_FIELDS:
        _text(a[k], f"answer.{k}")
    if a["trace_ref"] != trace_ref(trace):
        return {"status": "stale", "question_id": a["question_id"], "invalidated": []}
    # H1.2b finding 7: stale, duplicate and unknown answers are all reported as a status and apply nothing
    if a["question_id"] in set(answered):
        return {"status": "duplicate", "question_id": a["question_id"], "invalidated": []}
    pending = {q["question_id"]: ("accepted", q) for q in dispatched}
    pending.update({h["question_id"]: ("late_reopened", h) for h in holes})
    if a["question_id"] not in pending:
        return {"status": "unknown", "question_id": a["question_id"], "invalidated": []}
    status, q = pending[a["question_id"]]
    if q["move_id"] != a["move_id"]:
        _fail("stale_ref", "answer move_id disagrees with its question")
    if a["choice"] not in q["alternatives"]:
        _fail("bad_answer", f"choice {a['choice']!r} is not one of the offered alternatives")
    invalidated = _dependents(trace, q["move_id"]) if status == "late_reopened" else []
    return {"status": status, "question_id": a["question_id"], "move_id": q["move_id"],
            "choice": a["choice"], "invalidated": invalidated}
