"""H2.1: mechanical join of two interpretation traces (docs/design/h2/h2-1-join.md).

A deterministic diff with no model calls: it reports where two traces of the same source
agree, where they differ and what could not be aligned. It never decides who is right.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Callable, Mapping

from . import interpretation_trace as it
from .trace_coverage import uncovered

JOIN_SCHEMA = "plain2metta-trace-join/v1"

ANCHORS = {"term_grounding": "ledger_term", "scope_resolution": "phrase", "temporal_reading": "phrase",
           "world_assumption": "predicate", "policy_default": "situation", "hole_declaration": "question"}
BASES = ("identical", "anchor_and_span", "anchor", "only_one_of_class", "only_one_in_clause")
STRUCTURAL_READING = {"ledger_term", "phrase", "world"}
TEXT_SETTLEMENT = {"question", "answer"}
RECORD_SETTLEMENT = {"answered_at", "skeptic_budget"}

Move = Mapping[str, Any]
Side = tuple[Mapping[str, Any], Mapping[str, Any]]


def join_id(document: Mapping[str, Any]) -> str:
    return it._derived_id(document, "join_id", "join-")


def _clause(move: Move, source: bytes) -> tuple[int, str | None]:
    """(line start, marker id); the id is None on an unmarked line, where clause_id is a free label."""
    span = (move["span"]["start"], move["span"]["end"])
    start, end = it._span_lines(source, span)
    marker = b"[id:" + move["clause_id"].encode("utf-8") + b"]"
    if marker in source[start:end]:
        return it._clause_line(source, move["clause_id"])[0], move["clause_id"]
    return start, None


def _content(move: Move) -> str:
    return it.canonical_json([move[k] for k in ("move_class", "span", "reading", "sink", "settlement")])


def _anchor(move: Move) -> str:
    return it.canonical_json([move["move_class"], move["reading"][ANCHORS[move["move_class"]]]])


_KEYS: tuple[Callable[[Move], str], ...] = (
    _content,
    lambda m: _anchor(m) + it.canonical_json(m["span"]),
    _anchor,
    lambda m: m["move_class"],
    lambda m: "",
)


def _align(left: list[Move], right: list[Move]) -> tuple[list[tuple[Move, Move, str]], list[Move], list[Move]]:
    """Pair the moves of one clause, strongest basis first; return pairs and leftovers."""
    left, right = (sorted(side, key=lambda m: m["move_id"]) for side in (left, right))
    pairs = []
    for basis, key in zip(BASES, _KEYS):
        for value in sorted({key(m) for m in left}):
            ls, rs = ([m for m in side if key(m) == value] for side in (left, right))
            if basis != "identical" and (len(ls), len(rs)) != (1, 1):
                continue
            for l, r in zip(ls, rs):
                pairs.append((l, r, basis))
                left.remove(l)
                right.remove(r)
    return pairs, left, right


def _fold(value: Any) -> Any:
    """Ignore case, whitespace and list order."""
    if isinstance(value, str):
        return " ".join(value.casefold().split())
    if isinstance(value, list):
        return sorted((_fold(v) for v in value), key=it.canonical_json)
    return value


def _text_level(a: Any, b: Any) -> str:
    """A list entry with no counterpart (case and whitespace aside) is structural (H2.5 F1)."""
    if type(a) is not type(b):
        return "structural"
    same = _fold(a) == _fold(b)
    if isinstance(a, list):
        return "surface" if same else "structural"
    return "surface" if same else "text"


def _colors(traces: list[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Id-free colour of each move: its content, refined by the colours of what it depends on (in
    order) and of what depends on it, until the partition stops splitting. Equal colours across the
    two sides mean the same content in the same dependency shape; only ever used to break ties."""
    def h(value: Any) -> str:
        return it.content_hash(value)

    sides = [list(t["moves"]) for t in traces]
    users = [{m["move_id"]: [] for m in moves} for moves in sides]
    for side_users, moves in zip(users, sides):
        for m in moves:
            for d in m["depends_on"]:
                side_users.setdefault(d, []).append(m["move_id"])
    colour = [{m["move_id"]: h(_content(m)) for m in moves} for moves in sides]
    for _ in range(sum(len(moves) for moves in sides)):
        new = [{m["move_id"]: h([c[m["move_id"]], [c.get(d, "") for d in m["depends_on"]],
                                 sorted(c[u] for u in u_of[m["move_id"]])]) for m in moves}
               for c, u_of, moves in zip(colour, users, sides)]
        if len({v for c in new for v in c.values()}) == len({v for c in colour for v in c.values()}):
            break
        colour = new
    return colour


def _pair_by_dependencies(by_clause: dict[Any, tuple[list[Move], list[Move]]],
                          traces: list[Mapping[str, Any]]) -> dict[Any, list]:
    """Pass 1a (H2.5 F2): pair content-identical moves whose dependencies are already paired with
    each other, repeating until nothing new pairs; among several such candidates, prefer the one in
    the same dependency shape (same colour), then the lowest move_id. Removes the paired moves."""
    colour_a, colour_b = _colors(traces)
    found: dict[Any, list] = {key: [] for key in by_clause}
    a_to_b: dict[str, str] = {}
    changed = True
    while changed:
        changed = False
        for key in sorted(by_clause):
            left, right = by_clause[key]
            for l in sorted(left, key=lambda m: m["move_id"]):
                mapped = [a_to_b.get(d) for d in l["depends_on"]]
                if None in mapped:
                    continue
                candidates = [r for r in sorted(right, key=lambda m: m["move_id"])
                              if _content(r) == _content(l) and r["depends_on"] == mapped]
                match = next((r for r in candidates if colour_b[r["move_id"]] == colour_a[l["move_id"]]),
                             candidates[0] if candidates else None)
                if match is not None:
                    found[key].append((l, match, "identical"))
                    a_to_b[l["move_id"]] = match["move_id"]
                    left.remove(l)
                    right.remove(match)
                    changed = True
    return found


def _difference(field: str, a: Any, b: Any, level: str) -> dict[str, Any]:
    return {"field": field, "level": level, "a": a, "b": b}


def _fields(prefix: str, a: Mapping[str, Any], b: Mapping[str, Any],
            level: Callable[[str, Any, Any], str]) -> list[dict[str, Any]]:
    out = []
    for key in sorted(set(a) | set(b)):
        if key not in a or key not in b:
            out.append(_difference(f"{prefix}.{key}", a.get(key), b.get(key), "structural"))
        elif a[key] != b[key]:
            out.append(_difference(f"{prefix}.{key}", a[key], b[key], level(key, a[key], b[key])))
    return out


def _reading_level(key: str, a: Any, b: Any) -> str:
    return "structural" if key in STRUCTURAL_READING else _text_level(a, b)


def _settlement_level(key: str, a: Any, b: Any) -> str:
    if key in RECORD_SETTLEMENT:
        return "record"
    return _text_level(a, b) if key in TEXT_SETTLEMENT else "structural"


def _ledger_level(key: str, a: Any, b: Any) -> str:
    return _text_level(a, b) if key == "grounding" else "structural"


def _entry(ledger: Mapping[str, Any], term: str) -> dict[str, Any]:
    entry = next(g for g in ledger["groundings"] if g["term"] == term)
    return {"grounding": entry["grounding"], "source_span": entry["source_span"]}


def _compare(a: Move, b: Move, a_to_b: Mapping[str, str], ledgers: tuple[Mapping[str, Any], ...]) -> list[dict[str, Any]]:
    out = [_difference(k, a[k], b[k], "structural") for k in ("move_class", "span", "sink") if a[k] != b[k]]
    mapped = [a_to_b.get(d) for d in a["depends_on"]]
    if mapped != b["depends_on"]:
        same_set = None not in mapped and sorted(mapped) == sorted(b["depends_on"])
        out.append(_difference("depends_on", a["depends_on"], b["depends_on"], "surface" if same_set else "structural"))
    if a["move_class"] != b["move_class"]:
        out.append(_difference("reading", a["reading"], b["reading"], "structural"))
    else:
        out += _fields("reading", a["reading"], b["reading"], _reading_level)
    if a["move_class"] != b["move_class"] or a["sink"] != b["sink"]:
        if a["settlement"] != b["settlement"]:
            out.append(_difference("settlement", a["settlement"], b["settlement"], "structural"))
    else:
        out += _fields("settlement", a["settlement"], b["settlement"], _settlement_level)
    term = _shared_term(a, b)
    if term is not None:
        out += _fields("ledger", _entry(ledgers[0], term), _entry(ledgers[1], term), _ledger_level)
    return out


def _shared_term(a: Move, b: Move) -> str | None:
    """The term both moves ground, if they ground the same one."""
    if a["move_class"] == b["move_class"] == "term_grounding" \
            and a["reading"]["ledger_term"] == b["reading"]["ledger_term"]:
        return a["reading"]["ledger_term"]
    return None


def _ledger_differences(a: Mapping[str, Any], b: Mapping[str, Any]) -> list[dict[str, Any]]:
    left, right = ({g["term"]: g for g in ledger["groundings"]} for ledger in (a, b))
    out = []
    for term in sorted(set(left) | set(right)):
        x, y = left.get(term), right.get(term)
        if x and y and (x["grounding"], x["source_span"]) == (y["grounding"], y["source_span"]):
            continue
        out.append({"term": term, "kind": "changed" if x and y else "only_a" if x else "only_b", "a": x, "b": y})
    return out


def _uncovered(source: bytes, moves: list[Move]) -> dict[str, Any]:
    return uncovered(source, moves)


def _brief(move: Move) -> dict[str, Any]:
    return {k: move[k] for k in ("move_id", "clause_id", "move_class", "span", "families")}


def join_traces(source_bytes: bytes, first: Side, second: Side) -> dict[str, Any]:
    """Join two (trace, ledger) sides over the same source bytes."""
    hashes = [t["source"].get("content_hash") for t, _ in (first, second)
              if isinstance(t, Mapping) and isinstance(t.get("source"), Mapping)]
    if len(hashes) == 2 and hashes[0] != hashes[1]:
        it._fail("source_mismatch", "the two traces are bound to different source bytes")
    for trace, ledger in (first, second):
        it.validate_trace(trace, source_bytes=source_bytes, ledger=ledger)
    sides = sorted((first, second), key=lambda s: it.content_hash(s[0]))
    traces, ledgers = [s[0] for s in sides], tuple(s[1] for s in sides)

    by_clause: dict[tuple[int, str], tuple[list[Move], list[Move]]] = {}
    for index, trace in enumerate(traces):
        for move in trace["moves"]:
            start, marker = _clause(move, source_bytes)
            by_clause.setdefault((start, marker or ""), ([], []))[index].append(move)

    matched, unaligned = [], []
    first = _pair_by_dependencies(by_clause, traces)
    for (start, marker), (left, right) in sorted(by_clause.items(), key=lambda kv: kv[0]):
        clause = {"clause_id": marker or None, "line_start": start}
        found, rest_a, rest_b = _align(left, right)
        found = first[(start, marker)] + found
        matched += [(clause, a, b, basis) for a, b, basis in sorted(found, key=lambda p: p[0]["move_id"])]
        for side, rest, other in (("a", rest_a, rest_b), ("b", rest_b, rest_a)):
            unaligned += [{"side": side, "clause": clause, "reason": "ambiguous" if other else "no_counterpart",
                           **_brief(m)} for m in rest]

    ledger_diff = _ledger_differences(*ledgers)
    changed = [d["term"] for d in ledger_diff]
    a_to_b = {a["move_id"]: b["move_id"] for _, a, b, _ in matched}
    pairs = []
    for clause, a, b, basis in matched:
        differences = _compare(a, b, a_to_b, ledgers)
        text = b"\n".join(source_bytes[m["span"]["start"]:m["span"]["end"]] for m in (a, b))
        pairs.append({
            "status": "divergent" if differences else "agreed", "basis": basis, "clause": clause,
            "a": _brief(a), "b": _brief(b),
            "single_family": len(set(a["families"]) | set(b["families"])) == 1,
            "wording_only": bool(differences) and all(d["level"] != "structural" for d in differences),
            "differences": differences,
            "changed_terms": [t for t in changed if t != _shared_term(a, b) and f":{t}:".encode("utf-8") in text],
        })

    seen = Counter([(s, p[s]["move_id"]) for p in pairs for s in "ab"]
                   + [(u["side"], u["move_id"]) for u in unaligned])
    expected = Counter((s, m["move_id"]) for s, t in zip("ab", traces) for m in t["moves"])
    if seen != expected:
        raise AssertionError("join lost or repeated a move")

    agreed = [p for p in pairs if p["status"] == "agreed"]
    wording = sum(p["wording_only"] for p in pairs)
    bases = Counter(p["basis"] for p in pairs)
    document: dict[str, Any] = {
        "schema": JOIN_SCHEMA,
        "source": {k: traces[0]["source"][k] for k in ("content_hash", "byte_length")},
        "sides": {s: {"trace_id": t["trace_id"], "trace_hash": it.content_hash(t), "ledger_ref": t["ledger_ref"],
                      "producer": t["producer"]} for s, t in zip("ab", traces)},
        "pairs": pairs,
        "unaligned": unaligned,
        "ledger_differences": ledger_diff,
        "coverage": {"a": _uncovered(source_bytes, traces[0]["moves"]),
                     "b": _uncovered(source_bytes, traces[1]["moves"]),
                     "both": _uncovered(source_bytes, traces[0]["moves"] + traces[1]["moves"])},
        "summary": {
            "moves": {s: len(t["moves"]) for s, t in zip("ab", traces)},
            "total_moves": sum(expected.values()),
            "agreed_moves": 2 * len(agreed),
            "agreed_pairs": len(agreed),
            "agreed_single_family_pairs": sum(p["single_family"] for p in agreed),
            "agreed_pairs_with_changed_terms": sum(bool(p["changed_terms"]) for p in agreed),
            "divergent_wording_only_pairs": wording,
            "divergent_other_pairs": len(pairs) - len(agreed) - wording,
            "unaligned_moves": {s: sum(u["side"] == s for u in unaligned) for s in "ab"},
            "pairs_by_basis": {b: bases[b] for b in BASES},
        },
    }
    document["join_id"] = join_id(document)
    return document
