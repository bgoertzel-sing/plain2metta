"""Generate adversarial InterpretationTrace fixtures from the 02_task_list legacy trace (H1.1).

Each mutation re-derives trace_id where needed so that only the intended defect is present.
Run after scripts/build_legacy_traces.py; output is deterministic.
"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from specatom_hs import interpretation_trace as it  # noqa: E402

LEG = ROOT / "tests/fixtures/interpretation_trace/legacy"
OUT = ROOT / "tests/fixtures/interpretation_trace/adversarial"
SRC = "examples/evaluation/02_task_list.plain"


def resign(doc):
    doc["trace_id"] = it.trace_id(doc)
    return doc


def main():
    base = json.loads((LEG / "02_task_list.trace.json").read_text())
    ledger = json.loads((LEG / "02_task_list.ledger.json").read_text())
    size = len((ROOT / SRC).read_bytes())
    cases = {}

    d = copy.deepcopy(base); d["moves"][1].pop("families"); cases["malformed_missing_field"] = ("malformed", d, ledger)
    d = copy.deepcopy(base); d["moves"] = "not-a-list"; cases["malformed_moves_type"] = ("malformed", resign(d), ledger)
    d = copy.deepcopy(base); d["moves"][2]["move_id"] = d["moves"][1]["move_id"]; cases["duplicate_move_id"] = ("duplicate_move_id", resign(d), ledger)
    d = copy.deepcopy(base); d["moves"][3]["depends_on"] = ["G-Ghost"]; cases["stale_dependency_ref"] = ("stale_ref", resign(d), ledger)
    newer = it.build_ledger(version=2, groundings=ledger["groundings"]); cases["stale_ledger_version"] = ("stale_ref", base, newer)
    d = copy.deepcopy(base); d["moves"][0]["reading"]["ledger_term"] = "User"; cases["stale_ledger_term"] = ("stale_ref", resign(d), ledger)
    d = copy.deepcopy(base); d["source"]["content_hash"] = "sha256:" + "0" * 64; cases["source_hash_mismatch"] = ("hash_mismatch", resign(d), ledger)
    d = copy.deepcopy(base); d["moves"][1]["clause_id"] = "TASK-9"; cases["trace_id_mismatch"] = ("hash_mismatch", d, ledger)
    d = copy.deepcopy(base); d["moves"][0]["depends_on"] = [d["moves"][1]["move_id"]]; d["moves"][1]["depends_on"] = [d["moves"][2]["move_id"]]
    d["moves"][2]["depends_on"] = [d["moves"][0]["move_id"]]; cases["dependency_cycle_3"] = ("cycle", resign(d), ledger)
    d = copy.deepcopy(base); d["moves"][2]["span"] = {"start": size - 3, "end": size + 40}; cases["span_overflow"] = ("span_overflow", resign(d), ledger)
    d = copy.deepcopy(base); d["moves"][1]["families"] = []; cases["missing_family_attribution"] = ("missing_family", resign(d), ledger)
    d = copy.deepcopy(base); d["moves"] = [m for m in d["moves"] if m["move_class"] != "term_grounding"]
    for m in d["moves"]:
        m["depends_on"] = []
    cases["missing_move_family_term_grounding"] = ("missing_move_family", resign(d), ledger)
    d = copy.deepcopy(base); m = d["moves"][2]; m["move_class"] = "policy_default"; m["sink"] = "source_evidence"; m["settlement"] = {"citation_span": m["span"]}
    cases["policy_default_by_consensus"] = ("bad_sink", resign(d), ledger)

    OUT.mkdir(parents=True, exist_ok=True)
    for name, (expect, doc, led) in sorted(cases.items()):
        case = {"expect": expect, "kind": "trace", "source": SRC, "ledger": led, "document": doc}
        (OUT / f"{name}.json").write_text(json.dumps(case, sort_keys=True, indent=1) + "\n")
    led = copy.deepcopy(ledger); led["version"] = 9
    (OUT / "ledger_id_mismatch.json").write_text(json.dumps({"expect": "hash_mismatch", "kind": "ledger", "source": None, "ledger": None, "document": led}, sort_keys=True, indent=1) + "\n")
    led = copy.deepcopy(ledger); led["groundings"] = led["groundings"] * 2; led["ledger_id"] = it.ledger_id(led)
    (OUT / "ledger_duplicate_term.json").write_text(json.dumps({"expect": "duplicate_term", "kind": "ledger", "source": None, "ledger": None, "document": led}, sort_keys=True, indent=1) + "\n")
    print(len(list(OUT.glob("*.json"))), "fixtures")


if __name__ == "__main__":
    main()
