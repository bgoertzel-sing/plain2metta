"""H2.1 tests: mechanical join of two interpretation traces (docs/design/h2/h2-1-join.md)."""
import copy
import json
import unittest
from pathlib import Path

from specatom_hs import interpretation_trace as it
from specatom_hs import trace_join as tj

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / "tests" / "fixtures" / "interpretation_trace" / "legacy"
NAMES = ("01_greeting", "02_task_list", "03_forecast")


def load(name):
    source = (ROOT / "examples" / "evaluation" / f"{name}.plain").read_bytes()
    trace = json.loads((LEGACY / f"{name}.trace.json").read_text(encoding="utf-8"))
    ledger = json.loads((LEGACY / f"{name}.ledger.json").read_text(encoding="utf-8"))
    return source, trace, ledger


def resign(trace, ledger=None):
    if ledger is not None:
        trace["ledger_ref"] = {"ledger_id": ledger["ledger_id"], "version": ledger["version"],
                               "content_hash": it.content_hash(ledger)}
    trace["trace_id"] = it.trace_id(trace)
    return trace


def move(trace, move_id):
    return next(m for m in trace["moves"] if m["move_id"] == move_id)


def joined(name, edit):
    """Join a legacy trace with an edited copy of itself."""
    source, trace, ledger = load(name)
    other = copy.deepcopy(trace)
    edit(other)
    return tj.join_traces(source, (trace, ledger), (resign(other), ledger))


def pair_of(join, move_id):
    return next(p for p in join["pairs"] if move_id in (p["a"]["move_id"], p["b"]["move_id"]))


class AgreementTests(unittest.TestCase):
    def test_a_trace_agrees_with_itself(self):
        for name in NAMES:
            with self.subTest(name):
                source, trace, ledger = load(name)
                join = tj.join_traces(source, (trace, ledger), (trace, ledger))
                n = len(trace["moves"])
                self.assertEqual([p["status"] for p in join["pairs"]], ["agreed"] * n)
                self.assertEqual({p["basis"] for p in join["pairs"]}, {"identical"})
                self.assertEqual(join["unaligned"], [])
                self.assertEqual(join["summary"]["agreed_moves"], 2 * n)
                self.assertEqual(join["summary"]["total_moves"], 2 * n)

    def test_move_ids_are_not_compared(self):
        def rename(trace):
            for m in trace["moves"]:
                m["move_id"] = "X-" + m["move_id"]
                m["depends_on"] = ["X-" + d for d in m["depends_on"]]
        join = joined("02_task_list", rename)
        self.assertEqual({p["status"] for p in join["pairs"]}, {"agreed"})

    def test_single_family_agreement_is_marked(self):
        join = joined("01_greeting", lambda t: None)
        self.assertTrue(all(p["single_family"] for p in join["pairs"]))
        self.assertEqual(join["summary"]["agreed_single_family_pairs"], 2)

        def refamily(trace):
            for m in trace["moves"]:
                m["families"] = ["other-family"]
        join = joined("01_greeting", refamily)
        self.assertEqual({p["status"] for p in join["pairs"]}, {"agreed"})
        self.assertFalse(any(p["single_family"] for p in join["pairs"]))


class DeterminismTests(unittest.TestCase):
    def test_same_bytes_again_and_with_sides_swapped(self):
        source, trace, ledger = load("02_task_list")
        other = copy.deepcopy(trace)
        other["moves"].reverse()
        move(other, "R-TASK-2")["reading"]["scope"] = "something else"
        resign(other)
        one = it.canonical_json(tj.join_traces(source, (trace, ledger), (other, ledger)))
        self.assertEqual(one, it.canonical_json(tj.join_traces(source, (trace, ledger), (other, ledger))))
        self.assertEqual(one, it.canonical_json(tj.join_traces(source, (other, ledger), (trace, ledger))))

    def test_inputs_are_not_changed(self):
        source, trace, ledger = load("02_task_list")
        before = it.canonical_json([trace, ledger])
        tj.join_traces(source, (trace, ledger), (trace, ledger))
        self.assertEqual(it.canonical_json([trace, ledger]), before)

    def test_join_id_is_derived_from_the_content(self):
        join = joined("01_greeting", lambda t: None)
        self.assertEqual(join["schema"], "plain2metta-trace-join/v1")
        self.assertEqual(join["join_id"], tj.join_id(join))


class AlignmentTests(unittest.TestCase):
    def test_two_moves_on_one_clause_are_kept_apart(self):
        """TASK-1: grounding and hole share clause and span, so clause_id alone cannot align them."""
        def drop_hole(trace):
            trace["moves"] = [m for m in trace["moves"] if m["move_id"] != "H-TASK-1"]
        join = joined("02_task_list", drop_hole)
        self.assertEqual(pair_of(join, "R-TASK-1")["status"], "agreed")
        self.assertEqual([(u["move_id"], u["reason"]) for u in join["unaligned"]], [("H-TASK-1", "no_counterpart")])
        self.assertEqual(join["summary"]["total_moves"], 7)
        self.assertEqual(join["summary"]["agreed_moves"], 6)

    def test_reworded_question_pairs_by_elimination(self):
        def reword(trace):
            move(trace, "H-TASK-1")["reading"]["question"] = "Whose list is it?"
        pair = pair_of(joined("02_task_list", reword), "H-TASK-1")
        self.assertEqual((pair["status"], pair["basis"]), ("divergent", "only_one_of_class"))
        self.assertTrue(pair["wording_only"])
        self.assertEqual([(d["field"], d["level"]) for d in pair["differences"]], [("reading.question", "text")])

    def test_different_class_on_one_clause_is_structural(self):
        def reclass(trace):
            m = move(trace, "R-GREET-1")
            m.update(move_class="hole_declaration", sink="hole", settlement={"hole_kind": "underdetermined"},
                     reading={"question": "Which text?", "alternatives": ["hello", "hi"]})
        pair = pair_of(joined("01_greeting", reclass), "R-GREET-1")
        self.assertEqual((pair["status"], pair["basis"]), ("divergent", "only_one_in_clause"))
        self.assertFalse(pair["wording_only"])
        self.assertIn(("move_class", "structural"), [(d["field"], d["level"]) for d in pair["differences"]])

    def test_ambiguous_moves_are_not_guessed(self):
        def two_holes(trace):
            hole = move(trace, "H-TASK-1")
            extra = copy.deepcopy(hole)
            hole["reading"]["question"] = "First new question?"
            extra["reading"]["question"] = "Second new question?"
            extra["move_id"] = "H2-TASK-1"
            trace["moves"].append(extra)
        join = joined("02_task_list", two_holes)
        self.assertEqual(sorted(u["move_id"] for u in join["unaligned"]), ["H-TASK-1", "H-TASK-1", "H2-TASK-1"])
        self.assertEqual({u["reason"] for u in join["unaligned"]}, {"ambiguous"})


class DifferenceTests(unittest.TestCase):
    def levels(self, join, move_id):
        return {d["field"]: d["level"] for d in pair_of(join, move_id)["differences"]}

    def test_changed_text_diverges_as_wording_only(self):
        def edit(trace):
            move(trace, "R-TASK-2")["reading"]["scope"] = "only blank names"
        join = joined("02_task_list", edit)
        self.assertEqual(self.levels(join, "R-TASK-2"), {"reading.scope": "text"})
        self.assertEqual(join["summary"]["divergent_wording_only_pairs"], 1)
        self.assertEqual(join["summary"]["divergent_other_pairs"], 0)

    def test_case_and_spacing_are_surface_but_not_agreement(self):
        def edit(trace):
            r = move(trace, "H-TASK-1")["reading"]
            r["question"] = r["question"].upper().replace(" ", "  ")
        join = joined("02_task_list", edit)
        self.assertEqual(self.levels(join, "H-TASK-1"), {"reading.question": "surface"})
        self.assertEqual(pair_of(join, "H-TASK-1")["status"], "divergent")

    def test_sink_span_and_missing_field_are_structural(self):
        def edit(trace):
            m = move(trace, "R-TASK-2")
            m.update(sink="hole", settlement={"hole_kind": "underdetermined"})
            m["span"]["start"] += 2
            del m["reading"]["assertions"]
        levels = self.levels(joined("02_task_list", edit), "R-TASK-2")
        self.assertEqual(levels, {"sink": "structural", "settlement": "structural", "span": "structural",
                                  "reading.assertions": "structural"})

    def test_dropped_dependency_is_structural(self):
        join = joined("02_task_list", lambda t: move(t, "H-TASK-1").update(depends_on=[]))
        self.assertEqual(self.levels(join, "H-TASK-1"), {"depends_on": "structural"})

    def test_answered_at_is_record_level(self):
        join = joined("01_greeting", lambda t: move(t, "R-GREET-1")["settlement"].update(answered_at="elsewhere"))
        self.assertEqual(self.levels(join, "R-GREET-1"), {"settlement.answered_at": "record"})


class LedgerTests(unittest.TestCase):
    def join_with_changed(self, term):
        source, trace, ledger = load("03_forecast")
        groundings = copy.deepcopy(ledger["groundings"])
        next(g for g in groundings if g["term"] == term)["grounding"] = "a changed definition"
        other_ledger = it.build_ledger(version=2, source_bytes=source, source_path=ledger["source"]["path"],
                                       groundings=groundings)
        other = resign(copy.deepcopy(trace), other_ledger)
        return tj.join_traces(source, (trace, ledger), (other, other_ledger))

    def test_grounding_moves_on_a_changed_term_do_not_agree(self):
        join = self.join_with_changed("Forecast")
        self.assertEqual([(d["term"], d["kind"]) for d in join["ledger_differences"]], [("Forecast", "changed")])
        pair = pair_of(join, "R-FORECAST-3")
        self.assertEqual(pair["status"], "divergent")
        self.assertEqual([(d["field"], d["level"]) for d in pair["differences"]], [("ledger.grounding", "text")])

    def test_other_moves_using_the_term_are_flagged(self):
        join = self.join_with_changed("Observation")
        pair = pair_of(join, "R-FORECAST-1")
        self.assertEqual((pair["status"], pair["changed_terms"]), ("agreed", ["Observation"]))
        self.assertEqual(join["summary"]["agreed_pairs_with_changed_terms"], 1)


class CoverageAndRefusalTests(unittest.TestCase):
    def test_a_clause_neither_side_touches_is_reported(self):
        source, trace, ledger = load("03_forecast")
        short = copy.deepcopy(trace)
        short["moves"] = [m for m in short["moves"] if m["clause_id"] != "FORECAST-4"]
        resign(short)
        join = tj.join_traces(source, (short, ledger), (short, ledger))
        self.assertEqual([c["clause_id"] for c in join["coverage"]["both"]["clauses"]], ["FORECAST-4"])
        full = tj.join_traces(source, (trace, ledger), (short, ledger))
        self.assertEqual(full["coverage"]["both"]["clauses"], [])
        self.assertEqual(sum(len(full["coverage"][s]["clauses"]) for s in "ab"), 1)

    def test_every_move_appears_exactly_once(self):
        source, trace, ledger = load("02_task_list")
        other = copy.deepcopy(trace)
        other["moves"] = other["moves"][2:]
        join = tj.join_traces(source, (trace, ledger), (resign(other), ledger))
        seen = [(s, p[s]["move_id"]) for p in join["pairs"] for s in "ab"]
        seen += [(u["side"], u["move_id"]) for u in join["unaligned"]]
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(len(seen), 6)

    def test_different_sources_are_refused(self):
        s1, t1, l1 = load("01_greeting")
        _, t2, l2 = load("02_task_list")
        with self.assertRaises(it.TraceError) as ctx:
            tj.join_traces(s1, (t1, l1), (t2, l2))
        self.assertEqual(ctx.exception.code, "source_mismatch")

    def test_invalid_traces_keep_their_h1_code(self):
        def cycle(t):
            move(t, "R-TASK-1")["depends_on"] = ["H-TASK-1"]

        def overflow(t):
            move(t, "R-TASK-1")["span"]["end"] = 10 ** 6

        def no_family(t):
            move(t, "R-TASK-1")["families"] = []
        for edit, code in ((cycle, "cycle"), (overflow, "span_overflow"), (no_family, "missing_family")):
            with self.subTest(code), self.assertRaises(it.TraceError) as ctx:
                joined("02_task_list", edit)
            self.assertEqual(ctx.exception.code, code)


class DefinitionChangeTests(unittest.TestCase):
    """H1 leftover: a changed definition must reach moves that only use the term."""
    def test_change_reaches_users_of_the_term_and_their_dependents(self):
        source, trace, _ = load("03_forecast")
        self.assertEqual(it.moves_using_terms(trace, source, {"Observation"}), ["R-FORECAST-1"])
        self.assertEqual(it.moves_using_terms(trace, source, {"Forecast"}), ["R-FORECAST-2", "R-FORECAST-3"])
        source, trace, _ = load("02_task_list")
        self.assertEqual(it.moves_using_terms(trace, source, {"User"}), ["H-TASK-1", "R-TASK-1"])

    def test_dependents_follow_even_without_the_marker(self):
        source, trace, _ = load("02_task_list")
        move(trace, "R-TASK-3")["depends_on"] = ["R-TASK-1"]
        self.assertEqual(it.moves_using_terms(trace, source, {"User"}), ["H-TASK-1", "R-TASK-1", "R-TASK-3"])

    def test_unused_term_reaches_nothing(self):
        source, trace, _ = load("01_greeting")
        self.assertEqual(it.moves_using_terms(trace, source, {"Task"}), [])


if __name__ == "__main__":
    unittest.main()
