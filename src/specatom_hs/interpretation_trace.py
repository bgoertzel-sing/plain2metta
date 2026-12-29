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

TRACE_SCHEMA = "plain2metta-interpretation-trace/v2"
LEDGER_SCHEMA = "plain2metta-grounding-ledger/v2"

_ID = re.compile(r"[A-Za-z][A-Za-z0-9._:-]{0,127}\Z")
_HASH = re.compile(r"sha256:[0-9a-f]{64}\Z")

# Section 5 move kinds; risk/auto_commit/allowed sinks from the Section 6.3 table.
MOVE_CLASSES: dict[str, dict[str, Any]] = {
    "term_grounding": {"risk": "low", "auto_commit": True,
                        "sinks": ("source_evidence", "consensus", "human_answer", "hole")},
    "scope_resolution": {"risk": "medium", "auto_commit": True,
                          "sinks": ("source_evidence", "consensus", "human_answer", "hole")},
    "temporal_reading": {"risk": "medium", "auto_commit": True,
                          "sinks": ("source_evidence", "consensus", "human_answer", "hole")},
    "world_assumption": {"risk": "high", "auto_commit": False, "sinks": ("human_answer", "hole")},
    "policy_default": {"risk": "high", "auto_commit": False, "sinks": ("human_answer", "hole")},
    "hole_declaration": {"risk": "none", "auto_commit": True, "sinks": ("hole",)},
}

# Section 5 "three sinks"; "settled by the most plausible reading" is deliberately absent.
# "consensus" (v2) records a Section 6.3 auto-commit: cross-family agreement that survived
# the Skeptic budget. It is admissible only for low/medium classes and only with >= 2 families.
SINKS: dict[str, frozenset[str]] = {
    "source_evidence": frozenset({"citation_span"}),
    "consensus": frozenset({"skeptic_budget"}),
    "human_answer": frozenset({"question", "answer", "answered_at"}),
    "hole": frozenset({"hole_kind"}),
}

# Per-class reading shapes (H1.2 A2): required keys -> kind. "phrase" must occur inside the
# move's own span bytes when source bytes are supplied. Every class may also carry the optional
# "assertions" (list of text) used by the legacy re-expressions. See h1-2-policy.md s2.
READING_SHAPES: dict[str, dict[str, str]] = {
    "term_grounding": {"ledger_term": "ident", "phrase": "phrase"},
    "scope_resolution": {"phrase": "phrase", "scope": "text", "alternatives": "text_list"},
    "temporal_reading": {"phrase": "phrase", "evaluated_at": "text", "alternatives": "text_list"},
    "world_assumption": {"predicate": "text", "world": "world"},
    "policy_default": {"situation": "text", "default": "text"},
    "hole_declaration": {"question": "text", "alternatives": "text_list"},
}
READING_OPTIONAL = {"assertions": "text_list"}
CHOSEN_KEY = {"scope_resolution": "scope", "temporal_reading": "evaluated_at"}

TRACE_FIELDS = {"schema", "trace_id", "source", "ledger_ref", "producer", "moves"}
LEDGER_FIELDS = {"schema", "ledger_id", "source", "version", "groundings"}
SOURCE_FIELDS = {"path", "content_hash", "byte_length"}
MOVE_FIELDS = {"move_id", "move_class", "clause_id", "span", "depends_on", "families", "reading", "sink", "settlement"}
GROUNDING_FIELDS = {"term", "grounding", "family", "source_span"}


class TraceError(ValueError):
    """Validation failure carrying a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _fail(code: str, message: str) -> None:
    raise TraceError(code, message)


def _no_surrogate(text: str, label: str) -> None:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        _fail("malformed", f"{label}: lone surrogate code point is not encodable text")


def _json_value(value: object, label: str) -> None:
    if isinstance(value, str):
        _no_surrogate(value, label)
        return
    if value is None or isinstance(value, (bool, int)):
        return
    if isinstance(value, float):
        _fail("malformed", f"{label}: floats are forbidden; use canonical decimal text")
    if isinstance(value, list):
        for item in value:
            _json_value(item, label)
        return
    if isinstance(value, Mapping) and all(isinstance(k, str) for k in value):
        for key in value:
            _no_surrogate(key, label)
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


def _source(value: object, label: str) -> Mapping[str, Any]:
    source = _exact(value, SOURCE_FIELDS, label)
    _text(source["path"], f"{label}.path")
    if not isinstance(source["content_hash"], str) or _HASH.fullmatch(source["content_hash"]) is None:
        _fail("malformed", f"{label}.content_hash is not canonical")
    length = source["byte_length"]
    if not isinstance(length, int) or isinstance(length, bool) or length < 1:
        _fail("malformed", f"{label}.byte_length must be a positive integer")
    return source


def _bind(source: Mapping[str, Any], source_bytes: bytes | None, what: str) -> None:
    if source_bytes is not None and (bytes_hash(source_bytes) != source["content_hash"]
                                     or len(source_bytes) != source["byte_length"]):
        _fail("hash_mismatch", f"{what} is not bound to these source bytes")


def validate_ledger(document: object, *, source_bytes: bytes | None = None) -> Mapping[str, Any]:
    item = _exact(document, LEDGER_FIELDS, "grounding ledger")
    _json_value(item, "grounding ledger")
    if item["schema"] != LEDGER_SCHEMA:
        _fail("malformed", "unsupported grounding-ledger schema")
    _ident(item["ledger_id"], "ledger_id")
    source = _source(item["source"], "ledger.source")
    _bind(source, source_bytes, "grounding ledger")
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
        start, end = _span(g["source_span"], source["byte_length"], f"grounding[{index}].source_span")
        if source_bytes is not None and f":{term}:".encode("utf-8") not in source_bytes[start:end]:
            _fail("bad_grounding_span", f"grounding[{index}].source_span does not contain :{term}:")
    if item["ledger_id"] != ledger_id(item):
        _fail("hash_mismatch", "ledger_id does not match canonical bytes")
    return item


def _reading(move_id: str, cls: str, reading: object, span: tuple[int, int],
             source_bytes: bytes | None) -> Mapping[str, Any]:
    shape = READING_SHAPES[cls]
    if not isinstance(reading, Mapping):
        _fail("bad_reading", f"move {move_id}.reading must be an object")
    keys = set(reading)
    if not set(shape) <= keys or not keys <= set(shape) | set(READING_OPTIONAL):
        _fail("bad_reading", f"move {move_id}: {cls} reading needs exactly {sorted(shape)} (+ optional {sorted(READING_OPTIONAL)})")
    for key, kind in {**shape, **READING_OPTIONAL}.items():
        if key not in reading:
            continue
        value = reading[key]
        if kind == "text_list":
            if not isinstance(value, list) or not value or not all(isinstance(v, str) and v.strip() for v in value) \
                    or len(set(value)) != len(value):
                _fail("bad_reading", f"move {move_id}.reading.{key} must be a non-empty list of distinct text")
        elif kind == "world":
            if value not in ("closed", "open"):
                _fail("bad_reading", f"move {move_id}.reading.world must be 'closed' or 'open'")
        elif kind == "ident":
            if not isinstance(value, str) or _ID.fullmatch(value) is None:
                _fail("bad_reading", f"move {move_id}.reading.{key} is not an identifier")
        else:
            if not isinstance(value, str) or not value.strip():
                _fail("bad_reading", f"move {move_id}.reading.{key} must be non-blank text")
            if kind == "phrase" and source_bytes is not None \
                    and value.encode("utf-8") not in source_bytes[span[0]:span[1]]:
                _fail("bad_reading", f"move {move_id}.reading.phrase does not occur in the move's span")
    chosen = CHOSEN_KEY.get(cls)
    if chosen and reading[chosen] in reading["alternatives"]:
        _fail("bad_reading", f"move {move_id}: alternatives must exclude the chosen {chosen}")
    return reading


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


def _clause_line(source_bytes: bytes, clause_id: str) -> tuple[int, int] | None:
    """Byte range of the line carrying the exact marker [id:<clause_id>] (']' makes R-1 != R-10)."""
    marker = b"[id:" + clause_id.encode("utf-8") + b"]"
    i = source_bytes.find(marker)
    if i < 0:
        return None
    start = source_bytes.rfind(b"\n", 0, i) + 1
    end = source_bytes.find(b"\n", i)
    return start, (len(source_bytes) if end < 0 else end)


_MARKER = re.compile(rb"\[id:([^\]\s]+)\]")


def _span_lines(source_bytes: bytes, span: tuple[int, int]) -> tuple[int, int]:
    """Byte range of the whole line(s) that the span [start, end) lies on."""
    start = source_bytes.rfind(b"\n", 0, span[0]) + 1
    end = source_bytes.find(b"\n", max(span[1] - 1, span[0]))
    return start, (len(source_bytes) if end < 0 else end)


def validate_trace(document: object, *, source_bytes: bytes | None = None,
                   ledger: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
    item = _exact(document, TRACE_FIELDS, "interpretation trace")
    _json_value(item, "interpretation trace")
    if item["schema"] != TRACE_SCHEMA:
        _fail("malformed", "unsupported interpretation-trace schema")
    _ident(item["trace_id"], "trace_id")
    source = _source(item["source"], "source")
    length = source["byte_length"]
    ref = _exact(item["ledger_ref"], {"ledger_id", "version", "content_hash"}, "ledger_ref")
    _ident(ref["ledger_id"], "ledger_ref.ledger_id")
    if not isinstance(ref["version"], int) or isinstance(ref["version"], bool) or ref["version"] < 1:
        _fail("malformed", "ledger_ref.version must be a positive integer")
    if not isinstance(ref["content_hash"], str) or _HASH.fullmatch(ref["content_hash"]) is None:
        _fail("malformed", "ledger_ref.content_hash is not canonical")
    producer = _exact(item["producer"], {"role", "version"}, "producer")
    _text(producer["role"], "producer.role")
    _text(producer["version"], "producer.version")
    _bind(source, source_bytes, "trace")
    terms: set[str] | None = None
    if ledger is not None:
        validate_ledger(ledger, source_bytes=source_bytes)
        if (ledger["source"]["content_hash"], ledger["source"]["byte_length"]) != (source["content_hash"], length):
            _fail("hash_mismatch", "trace and grounding ledger are bound to different source bytes")
        if (ref["ledger_id"], ref["version"], ref["content_hash"]) != (ledger["ledger_id"], ledger["version"], content_hash(ledger)):
            _fail("stale_ref", "trace binds a different grounding-ledger version")
        terms = {g["term"] for g in ledger["groundings"]}
    moves = item["moves"]
    if not isinstance(moves, list) or not moves:
        _fail("malformed", "moves must be a non-empty list")
    graph: dict[str, list[str]] = {}
    mislabels: list[str] = []
    for index, raw in enumerate(moves):
        move = _exact(raw, MOVE_FIELDS, f"move[{index}]")
        move_id = _ident(move["move_id"], f"move[{index}].move_id")
        if move_id in graph:
            _fail("duplicate_move_id", f"move id {move_id!r} appears twice")
        cls = move["move_class"]
        if not isinstance(cls, str) or cls not in MOVE_CLASSES:
            _fail("unknown_move_class", f"move {move_id}: {cls!r}")
        _ident(move["clause_id"], f"move {move_id}.clause_id")
        own = _span(move["span"], length, f"move {move_id}.span")
        deps = move["depends_on"]
        if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps) or len(set(deps)) != len(deps):
            _fail("malformed", f"move {move_id}.depends_on must be a list of distinct ids")
        families = move["families"]
        if not isinstance(families, list) or not families or not all(isinstance(f, str) and f.strip() for f in families):
            _fail("missing_family", f"move {move_id} lacks model-family attribution")
        if len(set(families)) != len(families):
            _fail("malformed", f"move {move_id} lists a family twice")
        _reading(move_id, cls, move["reading"], own, source_bytes)
        own_line = None
        if source_bytes is not None:  # H1.2b review-1 #1: the clause comes from the span, not the label
            own_line = _span_lines(source_bytes, own)
            markers = {m.decode("utf-8", "replace") for m in _MARKER.findall(source_bytes[own_line[0]:own_line[1]])}
            if markers and move["clause_id"] not in markers:  # raised after the trace_id check, so tamper stays hash_mismatch
                mislabels.append(f"move {move_id}.clause_id {move['clause_id']!r} does not match the clause marker on its span line")
        sink = move["sink"]
        if not isinstance(sink, str) or sink not in SINKS:
            _fail("bad_sink", f"move {move_id}: {sink!r} is not one of the three sinks")
        if sink not in MOVE_CLASSES[cls]["sinks"]:
            _fail("bad_sink", f"move {move_id}: class {cls} may not settle via {sink}")
        settlement = _exact(move["settlement"], set(SINKS[sink]), f"move {move_id}.settlement")
        if sink == "source_evidence":
            cs, ce = _span(settlement["citation_span"], length, f"move {move_id}.citation_span")
            if cs < own[1] and own[0] < ce:  # PDF s5: "another clause in the document decides it"
                _fail("self_citation", f"move {move_id} cites its own span as evidence")
            lines = [l for l in (own_line, _clause_line(source_bytes, move["clause_id"]) if source_bytes is not None else None) if l]
            if any(cs < l[1] and l[0] < ce for l in lines):  # H1.2b finding 1: same clause
                _fail("self_citation", f"move {move_id} cites its own clause {move['clause_id']} as evidence")
        elif sink == "consensus":
            budget = settlement["skeptic_budget"]
            if not isinstance(budget, int) or isinstance(budget, bool) or budget < 1:
                _fail("malformed", f"move {move_id}.settlement.skeptic_budget must be a positive integer")
            if len(families) < 2:
                _fail("bad_sink", f"move {move_id}: consensus needs at least two model families")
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
    if mislabels:
        _fail("malformed", mislabels[0])
    return item


def build_ledger(*, version: int, source_bytes: bytes, source_path: str,
                 groundings: list[Mapping[str, Any]]) -> dict[str, Any]:
    doc: dict[str, Any] = {"schema": LEDGER_SCHEMA, "version": version,
                           "source": {"path": source_path, "content_hash": bytes_hash(source_bytes),
                                      "byte_length": len(source_bytes)},
                           "groundings": json.loads(json.dumps(list(groundings)))}
    doc["ledger_id"] = ledger_id(doc)
    validate_ledger(doc, source_bytes=source_bytes)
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
        validate_ledger(case["document"], source_bytes=source)
    else:
        validate_trace(case["document"], source_bytes=source, ledger=case.get("ledger"))


def moves_using_terms(trace: Mapping[str, Any], source_bytes: bytes, terms: set[str]) -> list[str]:
    """Moves reached by a change to these terms' definitions (H2.1), sorted by move id.

    A move uses a term when its span contains the `:Term:` marker or it grounds that term;
    everything that depends on such a move, directly or not, is reached too.
    """
    markers = [f":{term}:".encode("utf-8") for term in terms]
    reached = set()
    for move in trace["moves"]:
        text = source_bytes[move["span"]["start"]:move["span"]["end"]]
        if any(m in text for m in markers) or move["reading"].get("ledger_term") in terms:
            reached.add(move["move_id"])
    while True:
        more = {m["move_id"] for m in trace["moves"] if reached & set(m["depends_on"])} - reached
        if not more:
            return sorted(reached)
        reached |= more
