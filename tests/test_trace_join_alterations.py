"""H2.1 acceptance: the join reports exactly the alterations made, and never loses a move."""
import copy
import os
import random
import subprocess
import sys
import unittest
from collections import Counter

from specatom_hs import interpretation_trace as it
from specatom_hs import trace_join as tj
from tests.test_trace_join import NAMES, ROOT, load, move, resign

HOLE = {"sink": "hole", "settlement": {"hole_kind": "underdetermined"}}


def report(source, one, two):
    """Everything the join says differs: (move ids, field, level), and the unaligned move ids."""
    join = tj.join_traces(source, one, two)
    diffs = sorted((p["a"]["move_id"], d["field"], d["level"]) for p in join["pairs"] for d in p["differences"])
    return diffs, sorted(u["move_id"] for u in join["unaligned"]), join


class ExactAlterationTests(unittest.TestCase):
    def check(self, name, edit, diffs=(), unaligned=(), prepare=None):
        source, trace, ledger = load(name)
        if prepare:
            prepare(trace)
            resign(trace)
        other = copy.deepcopy(trace)
        edit(other)
        got = report(source, (trace, ledger), (resign(other), ledger))
        self.assertEqual((got[0], got[1]), (sorted(diffs), sorted(unaligned)))
        return got[2]

    def test_one_reading_change_per_move_class(self):
        def add_world(trace):
            trace["moves"].append({**copy.deepcopy(move(trace, "R-GREET-1")), **copy.deepcopy(HOLE),
                                   "move_id": "W-GREET-1", "move_class": "world_assumption",
                                   "reading": {"predicate": "request", "world": "closed"}})
        cases = [
            # A replaced list entry is structural (H2.5 F1, h2-5-fixes.md s1); H2.1 had "text".
            ("01_greeting", "R-GREET-2", "assertions", ["changed"], "structural", None),
            ("01_greeting", "R-GREET-1", "default", "changed", "text", None),
            ("02_task_list", "R-TASK-2", "scope", "changed", "text", None),
            ("02_task_list", "H-TASK-1", "alternatives", ["changed", "other"], "structural", None),
            ("03_forecast", "R-FORECAST-1", "evaluated_at", "changed", "text", None),
            ("01_greeting", "W-GREET-1", "world", "open", "structural", add_world),
        ]
        classes = set()
        for name, move_id, key, value, level, prepare in cases:
            with self.subTest(move_id):
                join = self.check(name, lambda t: move(t, move_id)["reading"].update({key: value}),
                                  [(move_id, f"reading.{key}", level)], prepare=prepare)
                classes |= {p["a"]["move_class"] for p in join["pairs"] if p["status"] == "divergent"}
        self.assertEqual(classes, set(it.MOVE_CLASSES))

    def test_missing_move(self):
        self.check("01_greeting", lambda t: t["moves"].pop(0), unaligned=["R-GREET-1"])

    def test_extra_move(self):
        def extra(trace):
            trace["moves"].append({**copy.deepcopy(move(trace, "R-GREET-2")), **copy.deepcopy(HOLE),
                                   "move_id": "EXTRA", "move_class": "hole_declaration",
                                   "reading": {"question": "Which id?", "alternatives": ["x", "y"]}})
        self.check("01_greeting", extra, unaligned=["EXTRA"])

    def test_shifted_span(self):
        self.check("03_forecast", lambda t: move(t, "R-FORECAST-4")["span"].update(
            start=move(t, "R-FORECAST-4")["span"]["start"] + 2), [("R-FORECAST-4", "span", "structural")])

    def test_changed_sink(self):
        self.check("03_forecast", lambda t: move(t, "R-FORECAST-2").update(copy.deepcopy(HOLE)),
                   [("R-FORECAST-2", "sink", "structural"), ("R-FORECAST-2", "settlement", "structural")])

    def test_changed_dependency(self):
        self.check("02_task_list", lambda t: move(t, "H-TASK-1").update(depends_on=["R-TASK-3"]),
                   [("H-TASK-1", "depends_on", "structural")])

    def test_changed_ledger_entry(self):
        source, trace, ledger = load("01_greeting")
        groundings = copy.deepcopy(ledger["groundings"])
        text = b":Greeting:"
        start = source.index(text)
        # The same term cited by a narrower span: a changed ledger entry.
        groundings[0]["source_span"] = {"start": start, "end": start + len(text)}
        other = it.build_ledger(version=2, source_bytes=source, source_path=ledger["source"]["path"], groundings=groundings)
        diffs, unaligned, join = report(source, (trace, ledger), (resign(copy.deepcopy(trace), other), other))
        self.assertEqual((diffs, unaligned), ([("R-GREET-2", "ledger.source_span", "structural")], []))
        self.assertEqual([d["term"] for d in join["ledger_differences"]], ["Greeting"])


def alter(trace, rng):
    """Apply one to six random alterations that keep the trace valid."""
    for step in range(rng.randint(1, 6)):
        m = rng.choice(trace["moves"])
        kind = rng.choice(("drop", "copy", "hole", "span", "text", "deps", "family", "order"))
        # H1 refuses a trace without any term_grounding move, so the last one stays.
        last = [x["move_class"] for x in trace["moves"]].count("term_grounding") == 1 \
            and m["move_class"] == "term_grounding"
        if kind in ("drop", "hole") and last:
            continue
        if kind == "drop":
            trace["moves"].remove(m)
            for other in trace["moves"]:
                other["depends_on"] = [d for d in other["depends_on"] if d != m["move_id"]]
        elif kind == "copy":
            trace["moves"].append({**copy.deepcopy(m), "move_id": f"N{step}-{rng.randrange(10 ** 9)}"})
        elif kind == "hole":
            m.update(copy.deepcopy(HOLE), move_class="hole_declaration",
                     reading={"question": f"q{rng.randrange(3)}", "alternatives": ["x", "y"]})
        elif kind == "span" and trace["source"]["byte_length"] > m["span"]["end"]:
            m["span"]["start"] += m["span"]["start"] in STARTS
        elif kind == "text":
            m["reading"]["assertions"] = [f"t{rng.randrange(3)}"]
        elif kind == "deps":
            m["depends_on"] = []
        elif kind == "family":
            m["families"] = [f"f{rng.randrange(2)}"]
        elif kind == "order":
            rng.shuffle(trace["moves"])


STARTS = {m["span"]["start"] for n in NAMES for m in load(n)[1]["moves"]}


class PropertyTests(unittest.TestCase):
    def test_random_alterations(self):
        reached = Counter()
        for seed in range(600):
            rng = random.Random(seed)
            source, trace, ledger = load(NAMES[seed % 3])
            one, two = copy.deepcopy(trace), copy.deepcopy(trace)
            alter(one, rng)
            alter(two, rng)
            resign(one), resign(two)
            join = tj.join_traces(source, (one, ledger), (two, ledger))
            swapped = tj.join_traces(source, (two, ledger), (one, ledger))
            self.assertEqual(it.canonical_json(join), it.canonical_json(swapped), seed)
            by_id = {t["trace_id"]: t for t in (one, two)}
            n = join["summary"]
            for side in "ab":
                got = [p[side]["move_id"] for p in join["pairs"]]
                got += [u["move_id"] for u in join["unaligned"] if u["side"] == side]
                want = [m["move_id"] for m in by_id[join["sides"][side]["trace_id"]]["moves"]]
                self.assertEqual(sorted(got), sorted(want), seed)
            self.assertEqual(n["total_moves"], len(one["moves"]) + len(two["moves"]))
            self.assertEqual(n["total_moves"], n["agreed_moves"] + sum(n["unaligned_moves"].values())
                             + 2 * (n["divergent_wording_only_pairs"] + n["divergent_other_pairs"]))
            reached.update(p["basis"] for p in join["pairs"])
            reached.update(p["status"] for p in join["pairs"])
            reached.update(u["reason"] for u in join["unaligned"])
        for outcome in (*tj.BASES, "agreed", "divergent", "ambiguous", "no_counterpart"):
            self.assertGreater(reached[outcome], 0, outcome)


class ProcessTests(unittest.TestCase):
    def test_same_bytes_under_different_hash_seeds(self):
        code = ("from tests.test_trace_join import joined, move, it\n"
                "print(it.canonical_json(joined('02_task_list',"
                " lambda t: move(t, 'R-TASK-2')['reading'].update(scope='x'))))")
        path = os.pathsep.join([str(ROOT / "src"), str(ROOT)])
        out = {subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True, capture_output=True,
                              env={**os.environ, "PYTHONPATH": path, "PYTHONHASHSEED": seed}).stdout
               for seed in ("0", "1", "2")}
        self.assertEqual(len(out), 1)


if __name__ == "__main__":
    unittest.main()
