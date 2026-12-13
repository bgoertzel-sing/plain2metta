"""Re-express the three legacy curated evaluation profiles as InterpretationTraces (H1.1).

Deterministic: rerunning reproduces byte-identical fixtures under
tests/fixtures/interpretation_trace/legacy/. The per-clause move classification is a
hand judgment recorded in CLASSIFY (see docs/design/h1/h1-1-traces.md, section 5).
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from specatom_hs import interpretation_trace as it  # noqa: E402

FAMILY = "legacy-curated-profile"
PROFILE_REF = "src/specatom_hs/evaluation_profiles.json@5ce102c"
OUT = ROOT / "tests" / "fixtures" / "interpretation_trace" / "legacy"
SOURCES = {"greeting-trace-v1": "01_greeting", "task-validation-owner-v1": "02_task_list",
           "forecast-split-horizon-baseline-v1": "03_forecast"}
# requirement id -> (move class, sink, question asked of the curator when the sink is human_answer)
CLASSIFY = {
    "GREET-1": ("policy_default", "human_answer", "The document never states the greeting text: what should it be?"),
    "GREET-2": ("scope_resolution", "source_evidence", None),
    "TASK-1": ("scope_resolution", "source_evidence", None),
    "TASK-2": ("scope_resolution", "human_answer", "A task arrives with a blank name: rejected or stored?"),
    "TASK-3": ("term_grounding", "source_evidence", None),
    "FORECAST-1": ("temporal_reading", "source_evidence", None),
    "FORECAST-2": ("policy_default", "human_answer", "The document never states the horizon: which horizon is declared?"),
    "FORECAST-3": ("scope_resolution", "source_evidence", None),
    "FORECAST-4": ("scope_resolution", "source_evidence", None),
}
DEF = re.compile(rb"^- :([A-Za-z][A-Za-z0-9]*): is .*$", re.M)
REQ = re.compile(rb"^- \[id:([A-Z0-9-]+)\] (.*)$", re.M)


def build(profile):
    stem = SOURCES[profile["name"]]
    rel = f"examples/evaluation/{stem}.plain"
    src = (ROOT / rel).read_bytes()
    defs = [(m.group(1).decode(), m.group(0).decode(), m.start(), m.end()) for m in DEF.finditer(src)]
    ledger = it.build_ledger(version=1, groundings=[
        {"term": t, "grounding": text[2:], "family": FAMILY, "source_span": {"start": s, "end": e}}
        for t, text, s, e in defs])
    moves, gid = [], {}
    for t, _text, s, e in defs:
        gid[t] = f"G-{t}"
        moves.append({"move_id": gid[t], "move_class": "term_grounding", "clause_id": f"DEF-{t}",
                      "span": {"start": s, "end": e}, "depends_on": [], "families": [FAMILY],
                      "reading": {"ledger_term": t}, "sink": "source_evidence",
                      "settlement": {"citation_span": {"start": s, "end": e}}})
    asserts = {}
    for a in profile["assertions"]:
        asserts.setdefault(a["requirement_id"], []).append(a["assertion"])
    for m in REQ.finditer(src):
        rid, body = m.group(1).decode(), m.group(2)
        cls, sink, question = CLASSIFY[rid]
        span = {"start": m.start(), "end": m.end()}
        deps = [gid[t] for t, *_ in defs if f":{t}:".encode() in body]
        reading = {"profile": profile["name"], "assertions": asserts[rid]}
        if cls == "term_grounding":
            reading["ledger_term"] = next(t for t, *_ in defs if f":{t}:".encode() in body) if deps else ""
        settlement = ({"citation_span": span} if sink == "source_evidence" else
                      {"question": question, "answer": "; ".join(asserts[rid]), "answered_at": PROFILE_REF})
        moves.append({"move_id": f"R-{rid}", "move_class": cls, "clause_id": rid, "span": span,
                      "depends_on": deps, "families": [FAMILY], "reading": reading, "sink": sink,
                      "settlement": settlement})
    trace = it.build_trace(source_bytes=src, source_path=rel, ledger=ledger, moves=moves,
                           producer={"role": "legacy-profile-reexpression", "version": "h1.1"})
    it.validate_trace(trace, source_bytes=src, ledger=ledger)
    return stem, trace, ledger


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    data = json.loads((ROOT / "src/specatom_hs/evaluation_profiles.json").read_text())
    for profile in data["profiles"]:
        stem, trace, ledger = build(profile)
        (OUT / f"{stem}.trace.json").write_text(it.canonical_json(trace) + "\n")
        (OUT / f"{stem}.ledger.json").write_text(it.canonical_json(ledger) + "\n")
        print(stem, it.content_hash(trace), len(trace["moves"]), "moves")


if __name__ == "__main__":
    main()
