"""InterpretationTrace and grounding-ledger documents (H1.1, design pack v1).

Typed interpretive moves follow plain2metta-hive v3 Section 5 (six move kinds,
three sinks) and the Section 6.3 policy table. Canonical serialization and
hashing reuse the semantic-artifact rules: UTF-8 JSON, sorted keys, compact
separators, no floats, ``sha256:<hex>`` digests, and ids derived from the
canonical body without the id field. See docs/design/h1/h1-1-traces.md.
"""

from __future__ import annotations

import json
import re
from hashlib import sha256
from pathlib import Path
from typing import Any, Mapping

TRACE_SCHEMA = "plain2metta-interpretation-trace/v1"
LEDGER_SCHEMA = "plain2metta-grounding-ledger/v1"

_ID = re.compile(r"[A-Za-z][A-Za-z0-9._:-]{0,127}\Z")
_HASH = re.compile(r"sha256:[0-9a-f]{64}\Z")

# Section 5 move kinds; risk/auto_commit/allowed sinks from the Section 6.3 table.
MOVE_CLASSES: dict[str, dict[str, Any]] = {
    "term_grounding": {"risk": "low", "auto_commit": True,
                        "sinks": ("source_evidence", "human_answer", "hole")},
    "scope_resolution": {"risk": "medium", "auto_commit": True,
                          "sinks": ("source_evidence", "human_answer", "hole")},
    "temporal_reading": {"risk": "medium", "auto_commit": True,
                          "sinks": ("source_evidence", "human_answer", "hole")},
    "world_assumption": {"risk": "high", "auto_commit": False, "sinks": ("human_answer", "hole")},
    "policy_default": {"risk": "high", "auto_commit": False, "sinks": ("human_answer", "hole")},
    "hole_declaration": {"risk": "none", "auto_commit": True, "sinks": ("hole",)},
}

# Section 5 "three sinks"; "settled by the most plausible reading" is deliberately absent.
SINKS: dict[str, frozenset[str]] = {
    "source_evidence": frozenset({"citation_span"}),
    "human_answer": frozenset({"question", "answer", "answered_at"}),
    "hole": frozenset({"hole_kind"}),
}

TRACE_FIELDS = {"schema", "trace_id", "source", "ledger_ref", "producer", "moves"}
LEDGER_FIELDS = {"schema", "ledger_id", "version", "groundings"}
MOVE_FIELDS = {"move_id", "move_class", "clause_id", "span", "depends_on", "families", "reading", "sink", "settlement"}
GROUNDING_FIELDS = {"term", "grounding", "family", "source_span"}


class TraceError(ValueError):
    """Validation failure carrying a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _fail(code: str, message: str) -> None:
    raise TraceError(code, message)


def _json_value(value: object, label: str) -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        _fail("malformed", f"{label}: floats are forbidden; use canonical decimal text")
    if isinstance(value, list):
        for item in value:
            _json_value(item, label)
        return
    if isinstance(value, Mapping) and all(isinstance(k, str) for k in value):
        for item in value.values():
            _json_value(item, label)
        return
    _fail("malformed", f"{label}: not canonical JSON data")


def canonical_json(document: object) -> str:
    _json_value(document, "document")
    return json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_hash(document: object) -> str:
    return "sha256:" + sha256(canonical_json(document).encode("utf-8")).hexdigest()


def bytes_hash(data: bytes) -> str:
    return "sha256:" + sha256(data).hexdigest()


def _derived_id(document: Mapping[str, Any], field: str, prefix: str) -> str:
    body = {k: v for k, v in document.items() if k != field}
    return prefix + sha256(canonical_json(body).encode("utf-8")).hexdigest()[:24]


def trace_id(document: Mapping[str, Any]) -> str:
    return _derived_id(document, "trace_id", "trace-")


def ledger_id(document: Mapping[str, Any]) -> str:
    return _derived_id(document, "ledger_id", "ledger-")


def _exact(value: object, fields: set[str], label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        _fail("malformed", f"{label} has unknown or missing fields")
    return value


def _text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail("malformed", f"{label} must be non-blank text")
    return value


def _ident(value: object, label: str) -> str:
    if not isinstance(value, str) or _ID.fullmatch(value) is None:
        _fail("malformed", f"{label} is not a canonical identifier")
    return value


def _span(value: object, limit: int | None, label: str) -> tuple[int, int]:
    item = _exact(value, {"start", "end"}, label)
    start, end = item["start"], item["end"]
    if not all(isinstance(x, int) and not isinstance(x, bool) for x in (start, end)):
        _fail("malformed", f"{label} offsets must be integers")
    if start < 0 or end <= start or (limit is not None and end > limit):
        _fail("span_overflow", f"{label} [{start},{end}) outside source of {limit} bytes")
    return start, end


def validate_ledger(document: object) -> Mapping[str, Any]:
    item = _exact(document, LEDGER_FIELDS, "grounding ledger")
    _json_value(item, "grounding ledger")
    if item["schema"] != LEDGER_SCHEMA:
        _fail("malformed", "unsupported grounding-ledger schema")
    version = item["version"]
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        _fail("malformed", "ledger version must be a positive integer")
    if not isinstance(item["groundings"], list) or not item["groundings"]:
        _fail("malformed", "ledger groundings must be a non-empty list")
    terms: set[str] = set()
    for index, raw in enumerate(item["groundings"]):
        g = _exact(raw, GROUNDING_FIELDS, f"grounding[{index}]")
        term = _ident(g["term"], f"grounding[{index}].term")
        if term in terms:
            _fail("duplicate_term", f"ledger term {term!r} grounded twice")
        terms.add(term)
        _text(g["grounding"], f"grounding[{index}].grounding")
        _text(g["family"], f"grounding[{index}].family")
        _span(g["source_span"], None, f"grounding[{index}].source_span")
    if item["ledger_id"] != ledger_id(item):
        _fail("hash_mismatch", "ledger_id does not match canonical bytes")
    return item


def _check_acyclic(graph: Mapping[str, list[str]]) -> None:
    state: dict[str, int] = {}
    for root in graph:
        if state.get(root):
            continue
        stack = [(root, iter(graph[root]))]
        state[root] = 1
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                state[node] = 2
                stack.pop()
            elif state.get(child) == 1:
                _fail("cycle", f"dependency cycle through {child!r}")
            elif not state.get(child):
                state[child] = 1
                stack.append((child, iter(graph[child])))


def validate_trace(document: object, *, source_bytes: bytes | None = None,
                   ledger: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
    item = _exact(document, TRACE_FIELDS, "interpretation trace")
    _json_value(item, "interpretation trace")
    if item["schema"] != TRACE_SCHEMA:
        _fail("malformed", "unsupported interpretation-trace schema")
    source = _exact(item["source"], {"path", "content_hash", "byte_length"}, "source")
    _text(source["path"], "source.path")
    if not isinstance(source["content_hash"], str) or _HASH.fullmatch(source["content_hash"]) is None:
        _fail("malformed", "source.content_hash is not canonical")
    length = source["byte_length"]
    if not isinstance(length, int) or isinstance(length, bool) or length < 1:
        _fail("malformed", "source.byte_length must be a positive integer")
    ref = _exact(item["ledger_ref"], {"ledger_id", "version", "content_hash"}, "ledger_ref")
    producer = _exact(item["producer"], {"role", "version"}, "producer")
    _text(producer["role"], "producer.role")
    _text(producer["version"], "producer.version")
    if source_bytes is not None and (bytes_hash(source_bytes) != source["content_hash"] or len(source_bytes) != length):
        _fail("hash_mismatch", "trace is not bound to these source bytes")
    terms: set[str] | None = None
    if ledger is not None:
        validate_ledger(ledger)
        if (ref["ledger_id"], ref["version"], ref["content_hash"]) != (ledger["ledger_id"], ledger["version"], content_hash(ledger)):
            _fail("stale_ref", "trace binds a different grounding-ledger version")
        terms = {g["term"] for g in ledger["groundings"]}
    moves = item["moves"]
    if not isinstance(moves, list) or not moves:
        _fail("malformed", "moves must be a non-empty list")
    graph: dict[str, list[str]] = {}
    for index, raw in enumerate(moves):
        move = _exact(raw, MOVE_FIELDS, f"move[{index}]")
        move_id = _ident(move["move_id"], f"move[{index}].move_id")
        if move_id in graph:
            _fail("duplicate_move_id", f"move id {move_id!r} appears twice")
        cls = move["move_class"]
        if cls not in MOVE_CLASSES:
            _fail("unknown_move_class", f"move {move_id}: {cls!r}")
        _ident(move["clause_id"], f"move {move_id}.clause_id")
        _span(move["span"], length, f"move {move_id}.span")
        deps = move["depends_on"]
        if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps) or len(set(deps)) != len(deps):
            _fail("malformed", f"move {move_id}.depends_on must be a list of distinct ids")
        families = move["families"]
        if not isinstance(families, list) or not families or not all(isinstance(f, str) and f.strip() for f in families):
            _fail("missing_family", f"move {move_id} lacks model-family attribution")
        if len(set(families)) != len(families):
            _fail("malformed", f"move {move_id} lists a family twice")
        if not isinstance(move["reading"], Mapping) or not move["reading"]:
            _fail("malformed", f"move {move_id}.reading must be a non-empty object")
        sink = move["sink"]
        if sink not in SINKS:
            _fail("bad_sink", f"move {move_id}: {sink!r} is not one of the three sinks")
        if sink not in MOVE_CLASSES[cls]["sinks"]:
            _fail("bad_sink", f"move {move_id}: class {cls} may not settle via {sink}")
        settlement = _exact(move["settlement"], set(SINKS[sink]), f"move {move_id}.settlement")
        if sink == "source_evidence":
            _span(settlement["citation_span"], length, f"move {move_id}.citation_span")
        elif sink == "human_answer":
            for key in ("question", "answer", "answered_at"):
                _text(settlement[key], f"move {move_id}.settlement.{key}")
        else:
            _text(settlement["hole_kind"], f"move {move_id}.settlement.hole_kind")
        if terms is not None and cls == "term_grounding":
            term = move["reading"].get("ledger_term")
            if term not in terms:
                _fail("stale_ref", f"move {move_id} grounds {term!r}, absent from ledger")
        graph[move_id] = list(deps)
    for move_id, deps in graph.items():
        for dep in deps:
            if dep not in graph:
                _fail("stale_ref", f"move {move_id} depends on unknown move {dep!r}")
    _check_acyclic(graph)
    present = {m["move_class"] for m in moves}
    if "term_grounding" not in present and terms:
        _fail("missing_move_family", "ledger terms exist but trace has no term_grounding move")
    # Identity is checked last so structural defects report their own code.
    if item["trace_id"] != trace_id(item):
        _fail("hash_mismatch", "trace_id does not match canonical bytes")
    return item


def build_ledger(*, version: int, groundings: list[Mapping[str, Any]]) -> dict[str, Any]:
    doc: dict[str, Any] = {"schema": LEDGER_SCHEMA, "version": version,
                           "groundings": json.loads(json.dumps(list(groundings)))}
    doc["ledger_id"] = ledger_id(doc)
    validate_ledger(doc)
    return doc


def build_trace(*, source_bytes: bytes, source_path: str, ledger: Mapping[str, Any],
                moves: list[Mapping[str, Any]], producer: Mapping[str, str]) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schema": TRACE_SCHEMA,
        "source": {"path": source_path, "content_hash": bytes_hash(source_bytes), "byte_length": len(source_bytes)},
        "ledger_ref": {"ledger_id": ledger["ledger_id"], "version": ledger["version"], "content_hash": content_hash(ledger)},
        "producer": dict(producer),
        "moves": json.loads(json.dumps(list(moves))),
    }
    doc["trace_id"] = trace_id(doc)
    return doc


def validate_fixture_case(case: Mapping[str, Any], root: Path) -> None:
    """Run one adversarial fixture: {"expect", "kind", "document", "source", "ledger"}."""
    source = (root / case["source"]).read_bytes() if case.get("source") else None
    if case["kind"] == "ledger":
        validate_ledger(case["document"])
    else:
        validate_trace(case["document"], source_bytes=source, ledger=case.get("ledger"))
