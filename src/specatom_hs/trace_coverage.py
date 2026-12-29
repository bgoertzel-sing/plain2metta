"""Which source lines and marked clauses no move touches (shared by the join and the harness).

docs/design/h2/h2-1-join.md s4 (the join's `uncovered`) and h2-5-fixes.md s4 (run-record coverage).
A line counts when it is not blank; a clause is a marker on such a line; a line is touched when some
move's span overlaps it.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from . import interpretation_trace as it


def _lines(source: bytes, moves: list[Mapping[str, Any]]):
    start = 0
    for raw in source.split(b"\n"):
        end = start + len(raw)
        if raw.strip():
            touched = any(m["span"]["start"] < end and start < m["span"]["end"] for m in moves)
            markers = [x.decode("utf-8", "replace") for x in it._MARKER.findall(raw)]
            yield start, end, touched, markers
        start = end + 1


def uncovered(source: bytes, moves: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Untouched marked clauses and untouched unmarked lines, as the join reports them."""
    clauses, lines = [], []
    for start, end, touched, markers in _lines(source, list(moves)):
        if not touched:
            clauses += [{"clause_id": m, "start": start, "end": end} for m in markers]
            if not markers:
                lines.append({"start": start, "end": end})
    return {"clauses": clauses, "other_lines": lines}


def coverage(source: bytes, moves: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Run-record coverage of one trace; `share` is decimal text (canonical JSON has no floats)."""
    rows = list(_lines(source, list(moves)))
    touched = sum(r[2] for r in rows)
    total = len(rows)
    if total:
        q = (2000 * touched + total) // (2 * total)  # thousandths, rounded half up
        share = f"{q // 1000}.{q % 1000:03d}"
    else:
        share = None
    return {
        "clauses_total": sum(len(r[3]) for r in rows),
        "clauses_untouched": [m for r in rows if not r[2] for m in r[3]],
        "lines_total": total,
        "lines_untouched": total - touched,
        "share": share,
    }
