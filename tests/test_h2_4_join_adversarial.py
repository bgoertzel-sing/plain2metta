"""H2.4: adversarial cases for the trace join. Synthetic data only.

Case numbers (J1..J21), promises (JP1..JP9) and expected results: docs/design/h2/h2-4-adversarial.md.
"""
import copy
import unittest

from specatom_hs import interpretation_trace as it
from specatom_hs import trace_join as tj

SRC = """# Café service

***definitions***
- :Task: is a named unit of work.
- :TaskList: is an ordered set of work items.

***requirements***
- [id:R-1] The service shall store each :Task: at once.
- [id:R-2] The service shall sort the :TaskList: by date.
- [id:R-3] The café shall limit its résumé printer to low power.
- [id:R-4] The service shall reject unknown users.
Plain note: the service runs at night.
Another note: the service rests at noon.
""".encode("utf-8")
PATH = "test/cafe.plain"
R1 = "[id:R-1] The service shall store each :Task: at once."
R2 = "[id:R-2] The service shall sort the :TaskList: by date."
R3 = "[id:R-3] The café shall limit its résumé printer to low power."
R4 = "[id:R-4] The service shall reject unknown users."
NOTE = "Plain note: the service runs at night."
NOTE2 = "Another note: the service rests at noon."
DEF_TASK = ":Task: is a named unit of work."
DEF_LIST = ":TaskList: is an ordered set of work items."


def span(text):
    data = text.encode("utf-8")
    assert SRC.count(data) == 1, text
    start = SRC.index(data)
    return {"start": start, "end": start + len(data)}


def mv(move_id, cls, clause, text, reading, sink="hole", settlement=None, deps=()):
    return {"move_id": move_id, "move_class": cls, "clause_id": clause,
            "span": span(text) if isinstance(text, str) else text, "depends_on": list(deps),
            "families": ["fam-x"], "reading": reading, "sink": sink,
            "settlement": settlement or {"hole_kind": "underdetermined"}}


def ground(move_id="g1"):
    return mv(move_id, "term_grounding", "R-1", R1, {"ledger_term": "Task", "phrase": ":Task:"},
              "source_evidence", {"citation_span": span(DEF_TASK)})


def hole(move_id, question="Which users?", alternatives=("guests", "banned users"), text=R4, clause="R-4", deps=()):
    return mv(move_id, "hole_declaration", clause, text,
              {"question": question, "alternatives": list(alternatives)}, deps=deps)


def scope(move_id, chosen="all of them", phrase="The service", text=R2, clause="R-2", alternatives=("some of them",),
          deps=(), **kw):
    return mv(move_id, "scope_resolution", clause, text,
              {"phrase": phrase, "scope": chosen, "alternatives": list(alternatives)}, deps=deps, **kw)


def answer(text):
    return {"question": "Is that so?", "answer": text, "answered_at": "2026-01-01"}


def side(moves, task="named unit of work", path=PATH):
    ledger = it.build_ledger(version=1, source_bytes=SRC, source_path=path, groundings=[
        {"term": "Task", "grounding": task, "family": "fam-x", "source_span": span(DEF_TASK)},
        {"term": "TaskList", "grounding": "ordered set", "family": "fam-x", "source_span": span(DEF_LIST)}])
    trace = it.build_trace(source_bytes=SRC, source_path=path, ledger=ledger, moves=copy.deepcopy(moves),
                           producer={"role": "interpreter", "version": "test"})
    return trace, ledger


class JoinCase(unittest.TestCase):
    def join(self, first, second):
        self.first = first
        self.doc = tj.join_traces(SRC, first, second)
        return self.doc

    def name(self, which):
        """'a' or 'b' for the first or second input (the join orders sides by content hash)."""
        first_is_a = self.doc["sides"]["a"]["trace_id"] == self.first[0]["trace_id"]
        return "a" if first_is_a == (which == "first") else "b"

    def pair(self, move_id):
        found = [p for p in self.doc["pairs"] if move_id in (p["a"]["move_id"], p["b"]["move_id"])]
        self.assertEqual(len(found), 1, f"{move_id} is not in exactly one pair")
        return found[0]

    def levels(self, move_id):
        return {d["field"]: d["level"] for d in self.pair(move_id)["differences"]}

    def left_over(self):
        return sorted((u["move_id"], u["reason"]) for u in self.doc["unaligned"])


class DuplicateAndHoleTests(JoinCase):
    @unittest.expectedFailure  # finding F2
    def test_j1_renaming_ids_does_not_change_agreement_of_duplicates(self):
        """JP6: the second trace is the first with ids renamed, so nothing differs."""
        self.join(side([ground(), hole("p", deps=["g1"]), hole("q")]),
                  side([ground(), hole("y", deps=["g1"]), hole("x")]))
        self.assertEqual([p["status"] for p in self.doc["pairs"]], ["agreed"] * 3)

    def test_j2_one_hole_against_two_one_identical(self):
        """JP1, JP5."""
        self.join(side([ground(), hole("h")]),
                  side([ground(), hole("k1", alternatives=("robots", "guests")), hole("k2")]))
        self.assertEqual({self.pair("h")[s]["move_id"] for s in "ab"}, {"h", "k2"})
        self.assertEqual(self.pair("h")["status"], "agreed")
        self.assertEqual(self.left_over(), [("k1", "no_counterpart")])

    def test_j3_one_hole_against_two_none_identical(self):
        """JP1, JP5."""
        self.join(side([ground(), hole("h")]),
                  side([ground(), hole("k1", alternatives=("robots",)), hole("k2", alternatives=("minors",))]))
        self.assertEqual(self.left_over(), [("h", "ambiguous"), ("k1", "ambiguous"), ("k2", "ambiguous")])
        self.assertEqual(self.doc["summary"]["agreed_moves"], 2)
        self.assertEqual(self.doc["summary"]["total_moves"], 5)

    def test_j13_dependents_of_ambiguous_holes_do_not_agree(self):
        """JP6."""
        self.join(side([ground(), hole("h"), scope("s", deps=["h"])]),
                  side([ground(), hole("k1", alternatives=("robots",)), hole("k2", alternatives=("minors",)),
                        scope("s", deps=["k1"])]))
        self.assertEqual(self.pair("s")["status"], "divergent")
        self.assertEqual(self.levels("s"), {"depends_on": "structural"})
        self.assertFalse(self.pair("s")["wording_only"])

    def test_j14_open_question_agreement_on_a_disputed_basis(self):
        """JP6. The note says a dependency matches when its targets are paired; it has no marker for a
        dependency whose own pair is divergent. This records present behaviour."""
        self.join(side([ground(), hole("h"), scope("s", deps=["h"])]),
                  side([ground(), hole("h", alternatives=("robots",)), scope("s", deps=["h"])]))
        self.assertEqual(self.pair("h")["status"], "divergent")
        self.assertEqual(self.pair("s")["status"], "agreed")
        self.assertEqual(self.pair("s")["differences"], [])


class SpanTests(JoinCase):
    def test_j4_overlapping_spans(self):
        """JP3."""
        self.join(side([ground(), scope("s")]),
                  side([ground(), scope("s", text="[id:R-2] The service shall sort")]))
        self.assertEqual(self.pair("s")["basis"], "anchor")
        self.assertEqual(self.levels("s"), {"span": "structural"})
        self.assertFalse(self.pair("s")["wording_only"])

    def test_j5_touching_spans(self):
        """JP3: [s,m) and [m,e) share no byte."""
        self.join(side([ground(), scope("s", phrase="service", text="[id:R-2] The service")]),
                  side([ground(), scope("s", phrase="sort", text=" shall sort the :TaskList: by date.")]))
        self.assertEqual(self.doc["summary"]["agreed_pairs"], 1)
        for pair in self.doc["pairs"]:
            if pair["a"]["move_id"] == "s":
                self.assertEqual({d["field"]: d["level"] for d in pair["differences"]}["span"], "structural")
                self.assertFalse(pair["wording_only"])

    def test_j6_span_up_to_the_next_line_start_does_not_cover_that_line(self):
        """JP8."""
        whole = span(R1)
        move = ground()
        move["span"] = {"start": whole["start"], "end": SRC.index(b"\n", whole["end"]) + 1}
        self.assertEqual(SRC[move["span"]["end"]:][:10], b"- [id:R-2]")
        self.join(side([move]), side([move]))
        self.assertEqual([c["clause_id"] for c in self.doc["coverage"]["both"]["clauses"]], ["R-2", "R-3", "R-4"])

    def test_j7_multibyte_text_is_counted_in_bytes(self):
        """JP2, JP8."""
        long = scope("s", phrase="résumé", text="[id:R-3] The café shall limit its résumé", clause="R-3")
        short = scope("s", phrase="résum", text="[id:R-3] The café shall limit its résum", clause="R-3")
        self.join(side([ground(), long]), side([ground(), long]))
        self.assertEqual({p["status"] for p in self.doc["pairs"]}, {"agreed"})
        self.join(side([ground(), long]), side([ground(), short]))
        self.assertEqual(self.levels("s"), {"span": "structural", "reading.phrase": "structural"})
        ends = sorted(self.pair("s")[s]["span"]["end"] for s in "ab")
        self.assertEqual(ends[1] - ends[0], 2)  # one character, two bytes
        self.assertEqual([c["clause_id"] for c in self.doc["coverage"]["both"]["clauses"]], ["R-2", "R-4"])

    def test_j15_unmarked_lines_pair_by_line_and_not_by_label(self):
        """JP5."""
        one = hole("h", text=NOTE, clause="left-label")
        same_line = hole("h", text=NOTE, clause="right-label")
        other_line = hole("h", text=NOTE2, clause="left-label")
        self.join(side([ground(), one]), side([ground(), same_line]))
        self.assertEqual(self.pair("h")["status"], "agreed")
        self.join(side([ground(), one]), side([ground(), other_line]))
        self.assertEqual(self.left_over(), [("h", "no_counterpart")] * 2)

    def test_j18_clause_touched_by_one_side_only(self):
        """JP8."""
        self.join(side([ground(), hole("h")]), side([ground()]))
        missing = {k: [c["clause_id"] for c in v["clauses"]] for k, v in self.doc["coverage"].items()}
        self.assertEqual(missing[self.name("first")], ["R-2", "R-3"])
        self.assertEqual(missing[self.name("second")], ["R-2", "R-3", "R-4"])
        self.assertEqual(missing["both"], ["R-2", "R-3"])

    def test_j21_span_over_two_marked_lines_with_different_labels(self):
        """JP1, JP5."""
        both = {"start": span(R2)["start"], "end": span(R3)["end"]}
        self.join(side([ground(), scope("s", text=both, clause="R-2")]),
                  side([ground(), scope("s", text=both, clause="R-3")]))
        self.assertEqual(self.left_over(), [("s", "no_counterpart")] * 2)


class LevelTests(JoinCase):
    def test_j8_composed_and_decomposed_text_is_a_text_difference(self):
        """JP2, JP3."""
        self.join(side([ground(), hole("h", question="Which caf\u00e9?")]),
                  side([ground(), hole("h", question="Which cafe\u0301?")]))
        self.assertEqual(self.levels("h"), {"reading.question": "text"})

    def test_j9_open_question_opposite_answers_are_called_wording_only(self):
        """JP3, JP9. The note's rule gives this result and says why; whether the name is right for an
        opposite answer is the open question."""
        self.join(side([ground(), scope("s", sink="human_answer", settlement=answer("yes"))]),
                  side([ground(), scope("s", sink="human_answer", settlement=answer("no"))]))
        self.assertEqual(self.levels("s"), {"settlement.answer": "text"})
        self.assertEqual(self.pair("s")["status"], "divergent")
        self.assertTrue(self.pair("s")["wording_only"])
        self.assertEqual(self.doc["summary"]["agreed_moves"], 2)
        self.assertEqual(self.doc["summary"]["divergent_wording_only_pairs"], 1)

    def test_x2_open_question_unrelated_predicates_are_called_wording_only(self):
        """JP3, JP9. Paired by elimination. The note's rule gives this result; whether the name suits two
        unrelated subjects is the open question."""
        def world(predicate):
            return mv("w", "world_assumption", "R-4", R4, {"predicate": predicate, "world": "closed"})
        self.join(side([ground(), world("known user")]), side([ground(), world("printer is on")]))
        self.assertEqual(self.pair("w")["basis"], "only_one_of_class")
        self.assertEqual(self.levels("w"), {"reading.predicate": "text"})
        self.assertTrue(self.pair("w")["wording_only"])
        self.assertEqual(self.doc["summary"]["agreed_moves"], 2)

    def test_j10_case_that_carries_meaning_is_surface_but_never_agreement(self):
        """JP3, JP9."""
        self.join(side([ground(), scope("s", chosen="at most 10 mW")]),
                  side([ground(), scope("s", chosen="at most 10 MW")]))
        self.assertEqual(self.levels("s"), {"reading.scope": "surface"})
        self.assertEqual(self.pair("s")["status"], "divergent")
        self.assertTrue(self.pair("s")["wording_only"])
        self.assertEqual(self.doc["summary"]["agreed_moves"], 2)

    def test_j11_closed_against_open_world_is_structural(self):
        """JP3."""
        def world(value):
            return mv("w", "world_assumption", "R-4", R4, {"predicate": "known user", "world": value})
        self.join(side([ground(), world("closed")]), side([ground(), world("open")]))
        self.assertEqual(self.levels("w"), {"reading.world": "structural"})
        self.assertFalse(self.pair("w")["wording_only"])

    def test_j12_repeated_list_entry_is_refused_before_the_join(self):
        """JP3, as corrected in the plan's addendum."""
        with self.assertRaises(it.TraceError) as caught:
            self.join(side([ground(), hole("h", alternatives=("guests",))]),
                      side([ground(), hole("h", alternatives=("guests", "guests"))]))
        self.assertEqual(caught.exception.code, "bad_reading")

    @unittest.expectedFailure  # finding F1
    def test_j20_replaced_list_entry_is_structural(self):
        """JP3: 'a field or list entry only one side has' is structural."""
        self.join(side([ground(), hole("h", alternatives=("guests", "banned users"))]),
                  side([ground(), hole("h", alternatives=("guests", "users without a printer"))]))
        self.assertEqual(self.pair("h")["status"], "divergent")
        self.assertEqual(self.levels("h"), {"reading.alternatives": "structural"})
        self.assertFalse(self.pair("h")["wording_only"])


class LedgerAndSideTests(JoinCase):
    MOVES = [ground(), scope("t", text=R1, clause="R-1"), scope("l")]

    def test_j16_changed_term_does_not_match_a_longer_term(self):
        """JP7."""
        self.join(side(self.MOVES), side(self.MOVES, task="any errand"))
        self.assertEqual(self.pair("t")["changed_terms"], ["Task"])
        self.assertEqual(self.pair("l")["changed_terms"], [])
        self.assertEqual(self.pair("g1")["status"], "divergent")
        self.assertEqual(self.doc["summary"]["agreed_pairs_with_changed_terms"], 1)

    def test_j17_swapped_sides_give_the_same_bytes(self):
        """JP4: ledgers and sinks differ and duplicates are ambiguous, all at once."""
        one = side([ground(), hole("h"), scope("s")])
        two = side([ground(), hole("k1", alternatives=("robots",)), hole("k2", alternatives=("minors",)),
                    scope("s", sink="human_answer", settlement=answer("yes"))], task="any errand")
        forward = it.canonical_json(self.join(one, two))
        self.assertEqual(len(self.doc["unaligned"]), 3)
        self.assertEqual(len(self.doc["ledger_differences"]), 1)
        self.assertEqual(forward, it.canonical_json(self.join(two, one)))

    def test_j19_different_paths_for_the_same_bytes(self):
        """JP2."""
        self.join(side(self.MOVES, path="left/place.plain"), side(self.MOVES, path="right/place.plain"))
        self.assertEqual({p["status"] for p in self.doc["pairs"]}, {"agreed"})
        self.assertNotIn("place.plain", it.canonical_json(self.doc))


if __name__ == "__main__":
    unittest.main()
