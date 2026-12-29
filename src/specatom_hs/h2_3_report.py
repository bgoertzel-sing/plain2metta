"""H2.3 report: tables from the stored records only (docs/design/h2/h2-3-run-plan.md s6, s7, s10).

Imports no network code and needs no key. A directory holds one kind of record, live or
synthetic; a mixed directory is refused, and the kind heads every table.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path
from typing import Any, Mapping, TextIO

from .h2_3_plan import (CLASSES, DISPUTED, DOCS, GAP_CLAUSES, NARROW_REFUSALS, ORDER, SET_ASIDE, slot_name,
                        source_path)
from .interpreter_harness import run_id
from .spend_guard import Ledger, Prices, SafeWriter, dollars
from .trace_join import join_traces

ROOT = Path(__file__).resolve().parents[2]
LEGACY = ROOT / "tests" / "fixtures" / "interpretation_trace" / "legacy"
REPORT_SCHEMA = "plain2metta-h2.3-report/v1"
LABEL = {"live": "LIVE: real model replies", "synthetic": "SYNTHETIC: fake server, not a model run"}


class ReportError(ValueError):
    """The stored records are inconsistent; no table is built from them."""


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


# -- classes of divergence ------------------------------------------------------------------------
def classify(join: Mapping[str, Any], model_trace: Mapping[str, Any], hand_trace: Mapping[str, Any]) -> list[dict]:
    """One class per divergent pair and per unaligned move, by the first rule that matches."""
    m_side = "a" if join["sides"]["a"]["trace_id"] == model_trace["trace_id"] else "b"
    h_side = "b" if m_side == "a" else "a"
    if join["sides"][h_side]["trace_id"] != hand_trace["trace_id"]:
        raise ReportError("join does not belong to these traces")
    model = {m["move_id"]: m for m in model_trace["moves"]}
    hand = {m["move_id"]: m for m in hand_trace["moves"]}
    lone = [(u["side"], u["move_id"], u["clause"]["clause_id"]) for u in join["unaligned"]]
    lone_holes = {c for s, i, c in lone if s == m_side and model[i]["sink"] == "hole"}
    d1_clauses = {c for s, i, c in lone if s == h_side and DISPUTED.get(i) and c in lone_holes}
    out = []

    def add(clause, m, h, rule, cls):
        out.append({"clause": clause, "model_move": m, "hand_move": h, "rule": rule, "class": cls})

    for p in join["pairs"]:
        if p["status"] == "agreed":
            continue
        m, h, clause = p[m_side]["move_id"], p[h_side]["move_id"], p["clause"]["clause_id"]
        structural = {d["field"] for d in p["differences"] if d["level"] == "structural"} - set(SET_ASIDE)
        to_hole = model[m]["sink"] == "hole"
        if DISPUTED.get(h) and to_hole:
            add(clause, m, h, "D1", "hand trace wrong")
        elif to_hole and hand[h]["sink"] == "human_answer" and structural == {"sink", "settlement"}:
            add(clause, m, h, "D3", "both defensible")
        elif not structural:
            add(clause, m, h, "D4", "both defensible")
        else:
            add(clause, m, h, "D5", "model wrong")
    for side, move, clause in lone:
        m, h = (move, None) if side == m_side else (None, move)
        hole = m is not None and model[m]["sink"] == "hole"
        if clause in d1_clauses and (hole or DISPUTED.get(h)):
            add(clause, m, h, "D1", "hand trace wrong")
        elif hole and clause in GAP_CLAUSES:
            add(clause, m, h, "D2", "hand trace wrong")
        else:
            add(clause, m, h, "D5", "model wrong")
    return out


def item_id(slot: str, item: Mapping[str, Any]) -> str:
    return f"{slot}:{item['model_move'] or '-'}|{item['hand_move'] or '-'}"


# -- reading the directory ------------------------------------------------------------------------
def read_slots(out: Path, kind: str) -> tuple[dict[str, dict], list[str]]:
    """({slot: finished attempt}, [attempts begun and never finished])."""
    done, interrupted = {}, []
    begun = {c["slot"] for c in _ledger(out).calls().values()}
    begun |= {f"{p.parent.name}/{p.name}" for p in (out / "slots").glob("*/a*") if p.is_dir()}
    for key in sorted(begun):
        path = out / "slots" / key / "run.json"
        if not path.exists():
            interrupted.append(key)
            continue
        run = _load(path)
        if {run["kind"], run["record"]["transport_kind"]} != {kind}:
            raise ReportError(f"{key} is not {kind} like its directory; synthetic and live are never mixed")
        if run["record"]["run_id"] != run_id(run["record"]):
            raise ReportError(f"{key}: the run record was changed after it was written")
        if run["record"]["outcome"]["kind"] == "trace":
            run["trace"] = _load(path.with_name(f"trace.{kind}.json"))
            run["ledger"] = _load(path.with_name(f"ledger.{kind}.json"))
            if run["trace"]["trace_id"] != run["record"]["outcome"]["trace_id"]:
                raise ReportError(f"{key}: the stored trace is not the one its run record names")
        done[key.split("/")[0]] = run
    return done, interrupted


def _ledger(out: Path) -> Ledger:
    return Ledger(out, 0, Prices("0", "0"), SafeWriter())  # read only: no lock, nothing written


def apply_notes(notes: list[dict], items: dict[str, dict], done: dict[str, dict]) -> tuple[list, list]:
    """Reader's notes (s6): an item may only move to "model wrong", with a source quote."""
    moved, narrow = [], []
    for n in notes:
        doc = n["slot"].rsplit("-r", 1)[0]
        if doc not in DOCS or n["slot"] not in done:
            raise ReportError(f"note names no finished slot: {n['slot']}")
        if not n.get("source_quote") or n["source_quote"] not in (ROOT / source_path(doc)).read_text(encoding="utf-8"):
            raise ReportError(f"note on {n['slot']}: source_quote is not in the document")
        if n["kind"] == "model_wrong":
            if n["item"] not in items or not n["item"].startswith(n["slot"] + ":"):
                raise ReportError(f"note names no divergence: {n['item']}")
            moved.append(n)
        elif n["kind"] == "schema_too_narrow":
            refusal = done[n["slot"]]["record"]["outcome"]["refusal"] or {}
            if refusal.get("kind") not in NARROW_REFUSALS or not n.get("reply_quote") \
                    or n["reply_quote"] not in done[n["slot"]]["reply"]:
                raise ReportError(f"note on {n['slot']}: not a schema refusal, or reply_quote is not in the reply")
            narrow.append(n)
        else:
            raise ReportError(f"unknown note kind {n['kind']!r}: a class can only move to model_wrong")
    return moved, narrow


def _figures(join: Mapping[str, Any]) -> dict[str, Any]:
    s = join["summary"]
    return {"agreed_moves": s["agreed_moves"], "total_moves": s["total_moves"],
            "divergent_wording_only_pairs": s["divergent_wording_only_pairs"],
            "divergent_other_pairs": s["divergent_other_pairs"],
            "single_family_pairs": sum(p["single_family"] for p in join["pairs"]), "pairs": len(join["pairs"])}


def build(out: Path, notes: list[dict] | None = None) -> dict[str, Any]:
    out = Path(out)
    meta = _load(out / "meta.json")
    kind = meta["kind"]
    if kind not in LABEL:
        raise ReportError(f"unknown record kind {kind!r}")
    calls = _ledger(out).calls()
    if any(c["kind"] != kind for c in calls.values()):
        raise ReportError("the spending ledger mixes synthetic and live calls")
    done, interrupted = read_slots(out, kind)
    slots, against, repeats, items = [], [], [], {}
    for doc, rep in ORDER:
        slot = slot_name(doc, rep)
        run = done.get(slot)
        if run is None:
            slots.append({"slot": slot, "outcome": "not run"})
            continue
        rec = run["record"]
        reply = out / "slots" / slot / f"a{run['attempt']}" / f"reply.{kind}.txt"
        run["reply"] = reply.read_bytes().decode("utf-8", "replace") if reply.exists() else ""
        refusal = rec["outcome"]["refusal"]
        slots.append({"slot": slot, "outcome": rec["outcome"]["kind"], "attempt": run["attempt"],
                      "refusal": refusal["kind"] if refusal else None, "model_version": rec["model_version"],
                      "calls": rec["totals"]["calls"], "input_tokens": rec["totals"]["input_tokens"],
                      "output_tokens": rec["totals"]["output_tokens"],
                      "reply_sha256": sha256(reply.read_bytes()).hexdigest() if reply.exists() else None})
        if "trace" not in run:
            continue
        hand = tuple(_load(LEGACY / f"{doc}.{part}.json") for part in ("trace", "ledger"))
        join = join_traces((ROOT / source_path(doc)).read_bytes(), (run["trace"], run["ledger"]), hand)
        m_side = "a" if join["sides"]["a"]["trace_id"] == run["trace"]["trace_id"] else "b"
        un = join["summary"]["unaligned_moves"]
        against.append({"slot": slot, **_figures(join), "unaligned_model": un[m_side],
                        "unaligned_hand": un["b" if m_side == "a" else "a"]})
        for item in classify(join, run["trace"], hand[0]):
            items[item_id(slot, item)] = {"slot": slot, **item}
    for doc in DOCS:
        for x, y in ((1, 2), (1, 3), (2, 3)):
            pair = [done.get(slot_name(doc, r), {}) for r in (x, y)]
            if all("trace" in p for p in pair):
                join = join_traces((ROOT / source_path(doc)).read_bytes(), *((p["trace"], p["ledger"]) for p in pair))
                repeats.append({"document": doc, "repeats": f"r{x}-r{y}", **_figures(join),
                                "unaligned": sum(join["summary"]["unaligned_moves"].values())})
    moved, narrow = apply_notes(notes or [], items, done)
    by_rule = Counter(i["class"] for i in items.values())
    after = dict(items)
    for n in moved:
        after[n["item"]] = {**items[n["item"]], "class": "model wrong"}
    by_reader = Counter(i["class"] for i in after.values())
    ran = [s for s in slots if s["outcome"] != "not run"]
    return {
        "schema": REPORT_SCHEMA, "kind": kind, "label": LABEL[kind], "provider": meta["provider"],
        "model": meta["model"], "limit_micro": meta["limit_micro"], "prices_per_m": meta["prices_per_m"],
        "validity": {"traces": sum(s["outcome"] == "trace" for s in ran), "ran": len(ran),
                     "refusals": dict(sorted(Counter(s["refusal"] for s in ran if s["refusal"]).items()))},
        "slots": slots, "interrupted_attempts": interrupted, "against_hand": against, "repeats": repeats,
        "divergences": [{"item": k, **v} for k, v in items.items()],
        "classes_by_rule": {c: by_rule[c] for c in CLASSES},
        "classes_after_reading": {c: by_reader[c] for c in CLASSES}, "reader_changes": moved,
        "schema_too_narrow": {"candidates": [s["slot"] for s in ran if s["refusal"] in NARROW_REFUSALS],
                              "confirmed": narrow},
        "money": {"counted_micro": sum(Ledger.counted_for(c) for c in calls.values()), "calls": len(calls),
                  "at_worst_case": sum(c["settled"] is None or c["settled"]["billing"] == "unknown"
                                       for c in calls.values()),
                  "over_worst_case": sorted(i for i, c in calls.items() if c["settled"]
                                            and c["settled"]["over_worst_case"])},
    }


# -- Markdown -------------------------------------------------------------------------------------
def _table(title: str, kind: str, head: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["", f"## {title} [{kind.upper()}]", ""]
    if not rows:
        return lines + ["(none)"]
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return lines + ["| " + " | ".join("-" if c is None else str(c).replace("|", "\\|") for c in r) + " |" for r in rows]


def markdown(r: Mapping[str, Any]) -> str:
    k, v, m = r["kind"], r["validity"], r["money"]
    lines = [f"# H2.3 report: {r['label']}", "",
             f"Provider {r['provider']}, model {r['model']}. Validity rate {v['traces']}/{v['ran']}. "
             f"Counted {dollars(m['counted_micro'])} of {dollars(r['limit_micro'])} dollars in {m['calls']} calls, "
             f"{m['at_worst_case']} of them at the worst case. Prices per 1M tokens: input {r['prices_per_m']['input']}, "
             f"output {r['prices_per_m']['output']}."]
    if m["over_worst_case"]:
        lines.append(f"\n**Billed above the worst case: {', '.join(m['over_worst_case'])}.**")
    lines += _table("Slots", k, ["slot", "outcome", "refusal", "attempt", "calls", "tokens in", "tokens out", "model version"],
                    [[s["slot"], s["outcome"]] + [s.get(f) for f in ("refusal", "attempt", "calls", "input_tokens",
                                                                   "output_tokens", "model_version")] for s in r["slots"]])
    lines += _table("Interrupted attempts", k, ["attempt"], [[a] for a in r["interrupted_attempts"]])
    fig = ["agreed_moves", "total_moves", "divergent_wording_only_pairs", "divergent_other_pairs"]
    names = ["agreed moves", "total moves", "divergent, wording only", "divergent, other"]

    def rows(data, first, last):
        body = [[d[f] for f in first] + [d[f] for f in fig + last] for d in data]
        if body:
            n = len(first)
            body.append(["total"] + [""] * (n - 1) + [sum(b[i] for b in body) for i in range(n, len(body[0]))])
        return body
    lines += _table("Against the hand traces", k, ["slot"] + names + ["unaligned, model", "unaligned, hand"],
                    rows(r["against_hand"], ["slot"], ["unaligned_model", "unaligned_hand"]))
    lines += _table("Repeat to repeat (one family)", k, ["document", "repeats"] + names + ["unaligned"],
                    rows(r["repeats"], ["document", "repeats"], ["unaligned"]))
    lines += _table("Classes of divergence", k, ["class", "by rule", "after reading"],
                    [[c, r["classes_by_rule"][c], r["classes_after_reading"][c]] for c in CLASSES])
    lines += _table("Each divergence", k, ["slot", "clause", "model move", "hand move", "rule", "class by rule"],
                    [[d["slot"], d["clause"], d["model_move"], d["hand_move"], d["rule"], d["class"]]
                     for d in r["divergences"]])
    lines += _table("Changed by the reader, to model wrong", k, ["item", "source quote", "reason"],
                    [[n["item"], n["source_quote"], n.get("reason")] for n in r["reader_changes"]])
    ok = {n["slot"]: n for n in r["schema_too_narrow"]["confirmed"]}
    lines += _table("Schema too narrow?", k, ["slot", "confirmed", "reply quote", "source quote"],
                    [[s, "yes" if s in ok else "no", ok.get(s, {}).get("reply_quote"), ok.get(s, {}).get("source_quote")]
                     for s in r["schema_too_narrow"]["candidates"]])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None, out: TextIO = sys.stdout) -> int:
    p = argparse.ArgumentParser(prog="h2-3-report", description="H2.3 tables from stored records; makes no call")
    p.add_argument("--out", required=True, help="the run's out directory")
    p.add_argument("--notes", default=None, help="reader's notes, a JSON list (run plan s6)")
    args = p.parse_args(argv)
    try:
        report = build(Path(args.out), _load(Path(args.notes)) if args.notes else None)
    except (ReportError, FileNotFoundError) as exc:
        out.write(f"no report: {exc}\n")
        return 1
    writer = SafeWriter()
    writer.write_json(Path(args.out) / f"report.{report['kind']}.json", report)
    text = markdown(report)
    writer.write(Path(args.out) / f"report.{report['kind']}.md", text.encode("utf-8"))
    out.write(text)
    return 0
