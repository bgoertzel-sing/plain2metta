"""Re-express the three legacy curated evaluation profiles as InterpretationTraces (H1.1, re-judged in H1.2).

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
# H1.2 re-judgement (docs/design/h1/h1-2-policy.md s5). requirement id -> (move class, sink, reading
# without "assertions", question for human_answer sinks or None). term_grounding moves cite the
# definition clause of their ledger term (never their own span); readings follow it.READING_SHAPES.
CLASSIFY = {
    "GREET-1": ("policy_default", "human_answer",
                {"situation": "the document never states the Greeting text", "default": "the curated profile's greeting text"},
                "The document never states the greeting text: what should it be?"),
    "GREET-2": ("term_grounding", "source_evidence", {"ledger_term": "Greeting", "phrase": ":Greeting:"}, None),
    "TASK-1": ("term_grounding", "source_evidence", {"ledger_term": "Task", "phrase": ":Task:"}, None),
    "TASK-2": ("scope_resolution", "human_answer",
               {"phrase": "a :Task: without a name", "scope": "any Task whose name is absent or blank",
                "alternatives": ["only a Task whose name field is absent"]},
               "A task arrives with a blank name: rejected or stored?"),
    "TASK-3": ("term_grounding", "source_evidence", {"ledger_term": "Task", "phrase": ":Task:"}, None),
    "FORECAST-1": ("temporal_reading", "human_answer",
                   {"phrase": "earlier than the evaluation window", "evaluated_at": "strictly before the window start",
                    "alternatives": ["before the window end"]},
                   "Is 'earlier than the evaluation window' measured from the window start?"),
    "FORECAST-2": ("policy_default", "human_answer",
                   {"situation": "the document never states the declared horizon", "default": "the curated profile's horizon"},
                   "The document never states the horizon: which horizon is declared?"),
    "FORECAST-3": ("term_grounding", "source_evidence", {"ledger_term": "Forecast", "phrase": ":Forecast:"}, None),
    "FORECAST-4": ("scope_resolution", "human_answer",
                   {"phrase": "for each result", "scope": "each reported evaluation result",
                    "alternatives": ["once per evaluation run"]},
                   "Are split timestamps reported per result or once per run?"),
}
# Holes the curated profiles never closed: requirement id -> (question, alternatives).
HOLES = {
    "TASK-1": ("Which task list: the owning User's own list or one shared list?",
               ["the owning User's own list", "one shared list"]),
}
DEF = re.compile(rb"^- :([A-Za-z][A-Za-z0-9]*): is .*$", re.M)
REQ = re.compile(rb"^- \[id:([A-Z0-9-]+)\] (.*)$", re.M)


def build(profile):
    stem = SOURCES[profile["name"]]
    rel = f"examples/evaluation/{stem}.plain"
    src = (ROOT / rel).read_bytes()
    defs = {m.group(1).decode(): (m.group(0).decode(), m.start(), m.end()) for m in DEF.finditer(src)}
    ledger = it.build_ledger(version=1, source_bytes=src, source_path=rel, groundings=[
        {"term": t, "grounding": text[2:], "family": FAMILY, "source_span": {"start": s, "end": e}}
        for t, (text, s, e) in defs.items()])
    asserts = {}
    for a in profile["assertions"]:
        asserts.setdefault(a["requirement_id"], []).append(a["assertion"])
    moves = []
    for m in REQ.finditer(src):
        rid = m.group(1).decode()
        cls, sink, reading, question = CLASSIFY[rid]
        span = {"start": m.start(), "end": m.end()}
        reading = dict(reading, assertions=asserts[rid])
        if sink == "source_evidence":
            _text, s, e = defs[reading["ledger_term"]]
            settlement = {"citation_span": {"start": s, "end": e}}
        else:
            settlement = {"question": question, "answer": "; ".join(asserts[rid]), "answered_at": PROFILE_REF}
        moves.append({"move_id": f"R-{rid}", "move_class": cls, "clause_id": rid, "span": span,
                      "depends_on": [], "families": [FAMILY], "reading": reading, "sink": sink,
                      "settlement": settlement})
        if rid in HOLES:
            q, alts = HOLES[rid]
            moves.append({"move_id": f"H-{rid}", "move_class": "hole_declaration", "clause_id": rid, "span": span,
                          "depends_on": [f"R-{rid}"], "families": [FAMILY],
                          "reading": {"question": q, "alternatives": alts}, "sink": "hole",
                          "settlement": {"hole_kind": "underdetermined"}})
    trace = it.build_trace(source_bytes=src, source_path=rel, ledger=ledger, moves=moves,
                           producer={"role": "legacy-profile-reexpression", "version": "h1.2"})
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
