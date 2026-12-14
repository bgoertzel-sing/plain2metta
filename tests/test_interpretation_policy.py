"""H1.2 Part B: policy table v1, receipt schema, question-dispatch contract (red first)."""
import copy
import json
import unittest
from pathlib import Path

from specatom_hs import interpretation_policy as ip
from specatom_hs import interpretation_trace as it

ROOT = Path(__file__).resolve().parents[1]
LEG = ROOT / "tests/fixtures/interpretation_trace/legacy"
SRC = ROOT / "examples/evaluation/02_task_list.plain"


def _trace():
    return json.loads((LEG / "02_task_list.trace.json").read_text())


def _code(test, fn, code):
    with test.assertRaises((ip.PolicyError, it.TraceError)) as cm:
        fn()
    test.assertEqual(cm.exception.code, code)


class PolicyTableTests(unittest.TestCase):
    def test_shipped_table_loads_and_covers_every_move_class(self):
        pol = ip.load_policy_file(ip.DEFAULT_POLICY_PATH)
        self.assertEqual(set(pol["rows"]), set(it.MOVE_CLASSES))
        self.assertEqual(pol["policy_id"], ip.policy_id(pol))

    def test_high_risk_row_allowing_consensus_is_rejected(self):
        pol = copy.deepcopy(ip.load_policy_file(ip.DEFAULT_POLICY_PATH))
        pol["rows"]["policy_default"]["sinks"].append("consensus")
        pol["policy_id"] = ip.policy_id(pol)
        _code(self, lambda: ip.validate_policy(pol), "high_risk_auto_commit")

    def test_missing_class_duplicate_and_hash(self):
        base = ip.load_policy_file(ip.DEFAULT_POLICY_PATH)
        pol = copy.deepcopy(base); del pol["rows"]["temporal_reading"]; pol["policy_id"] = ip.policy_id(pol)
        _code(self, lambda: ip.validate_policy(pol), "missing_class")
        pol = copy.deepcopy(base); pol["rows"]["world_assumption"]["risk"] = "low"; pol["policy_id"] = ip.policy_id(pol)
        _code(self, lambda: ip.validate_policy(pol), "risk_mismatch")
        pol = copy.deepcopy(base); pol["version"] = 7
        _code(self, lambda: ip.validate_policy(pol), "hash_mismatch")
        pol = copy.deepcopy(base); pol["rows"]["hole_declaration"]["sinks"] = ["hole"] * 2; pol["policy_id"] = ip.policy_id(pol)
        _code(self, lambda: ip.validate_policy(pol), "duplicate")
        _code(self, lambda: ip.validate_policy({"schema": "x"}), "malformed")

    def test_gate_admits_legacy_trace_and_refuses_disallowed_sink(self):
        pol = ip.load_policy_file(ip.DEFAULT_POLICY_PATH)
        tr = _trace()
        for m in tr["moves"]:
            ip.gate_move(pol, m)
        m = copy.deepcopy(next(x for x in tr["moves"] if x["move_class"] == "scope_resolution"))
        m["sink"] = "consensus"; m["families"] = ["fam-a"]; m["settlement"] = {"skeptic_budget": 2}
        _code(self, lambda: ip.gate_move(pol, m), "insufficient_families")
        m["families"] = ["fam-a", "fam-b"]; m["settlement"]["skeptic_budget"] = 0
        _code(self, lambda: ip.gate_move(pol, m), "skeptic_budget")
        m["settlement"]["skeptic_budget"] = 2
        ip.gate_move(pol, m)


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.pol = ip.load_policy_file(ip.DEFAULT_POLICY_PATH)
        self.tr = _trace()
        self.move = self.tr["moves"][0]

    def _r(self):
        return ip.build_receipt(trace=self.tr, policy=self.pol, move_id=self.move["move_id"],
                                proposed_by="legacy-profile-reexpression", skeptic={"budget": 0, "attacks": []})

    def test_round_trip_and_fields(self):
        r = self._r()
        self.assertIs(ip.validate_receipt(r, trace=self.tr, policy=self.pol), r)
        self.assertEqual(r["settled_by"]["sink"], self.move["sink"])
        self.assertEqual(r["policy_ref"], {"policy_id": self.pol["policy_id"], "version": self.pol["version"]})
        self.assertEqual(r["families_concurred"], self.move["families"])

    def test_stale_and_mismatched_refs(self):
        r = self._r(); bad = copy.deepcopy(r); bad["trace_ref"] = "sha256:" + "0" * 64; bad["receipt_id"] = ip.receipt_id(bad)
        _code(self, lambda: ip.validate_receipt(bad, trace=self.tr, policy=self.pol), "stale_ref")
        bad = copy.deepcopy(r); bad["move_id"] = "Ghost"; bad["receipt_id"] = ip.receipt_id(bad)
        _code(self, lambda: ip.validate_receipt(bad, trace=self.tr, policy=self.pol), "stale_ref")
        bad = copy.deepcopy(r); bad["proposed_by"] = "x"
        _code(self, lambda: ip.validate_receipt(bad, trace=self.tr, policy=self.pol), "hash_mismatch")
        bad = copy.deepcopy(r); bad.pop("skeptic")
        _code(self, lambda: ip.validate_receipt(bad), "malformed")


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.tr = _trace()
        self.q = [ip.question(move_id=m["move_id"], clause_id=m["clause_id"],
                              text=f"For {m['clause_id']}: which reading applies?", alternatives=["a", "b"], rank=i)
                  for i, m in enumerate(self.tr["moves"])]

    def test_budget_truncates_rest_become_holes(self):
        out = ip.dispatch(self.q, budget=2, trace=self.tr)
        self.assertEqual([d["move_id"] for d in out["dispatched"]], [q["move_id"] for q in self.q[:2]])
        self.assertEqual([h["move_id"] for h in out["holes"]], [q["move_id"] for q in self.q[2:]])
        self.assertTrue(all(h["hole_kind"] == "over_budget" for h in out["holes"]))
        self.assertEqual(len(out["receipts"]), len(self.q))

    def test_phrasing_rules(self):
        _code(self, lambda: ip.question(move_id="M", clause_id="TASK-1", text="Pick one.", alternatives=["a", "b"], rank=0), "bad_phrasing")
        _code(self, lambda: ip.question(move_id="M", clause_id="TASK-1", text="Which one? Or that?", alternatives=["a", "b"], rank=0), "bad_phrasing")
        _code(self, lambda: ip.question(move_id="M", clause_id="TASK-1", text="Which reading applies?", alternatives=["a", "b"], rank=0), "bad_phrasing")
        _code(self, lambda: ip.question(move_id="M", clause_id="TASK-1", text="TASK-1: which?", alternatives=["a"], rank=0), "bad_phrasing")
        _code(self, lambda: ip.question(move_id="M", clause_id="TASK-1", text="TASK-1: " + "x" * 300 + "?", alternatives=["a", "b"], rank=0), "bad_phrasing")

    def test_answer_intake_and_late_answer_invalidation(self):
        out = ip.dispatch(self.q, budget=1, trace=self.tr)
        d = out["dispatched"][0]
        ans = ip.answer(d, choice="b", answered_by="ben", answered_at="2026-12-14T00:00:00Z")
        res = ip.intake(ans, dispatched=out["dispatched"], trace=self.tr)
        self.assertEqual(res["status"], "accepted")
        _code(self, lambda: ip.intake(ip.answer(d, choice="zzz", answered_by="ben", answered_at="2026-12-14T00:00:00Z"),
                                      dispatched=out["dispatched"], trace=self.tr), "bad_answer")
        # source/trace changed since dispatch -> answer is stale, nothing applied
        newer = copy.deepcopy(self.tr); newer["producer"]["version"] = "h9"; newer["trace_id"] = it.trace_id(newer)
        self.assertEqual(ip.intake(ans, dispatched=out["dispatched"], trace=newer)["status"], "stale")
        # answer to an over-budget question that already became a hole -> reopens the hole and invalidates dependents
        hole = out["holes"][0]
        late = ip.answer(hole, choice="a", answered_by="ben", answered_at="2026-12-14T00:00:00Z")
        res = ip.intake(late, dispatched=out["dispatched"], holes=out["holes"], trace=self.tr)
        self.assertEqual(res["status"], "late_reopened")
        deps = {m["move_id"] for m in self.tr["moves"] if hole["move_id"] in m["depends_on"]}
        self.assertTrue({hole["move_id"]} | deps <= set(res["invalidated"]))


if __name__ == "__main__":
    unittest.main()


class ReceiptReadingAndForgeryTests(unittest.TestCase):
    """H1.2b findings 2 and 3."""

    def setUp(self):
        self.pol = ip.load_policy_file(ip.DEFAULT_POLICY_PATH)
        self.tr = _trace()
        self.move = self.tr["moves"][0]

    def _r(self, tr=None):
        return ip.build_receipt(trace=tr or self.tr, policy=self.pol, move_id=self.move["move_id"],
                                proposed_by="legacy-profile-reexpression", skeptic={"budget": 0, "attacks": []})

    def test_f2_receipt_records_reading_hash(self):
        r = self._r()
        self.assertEqual(r["reading_hash"], it.content_hash(self.move["reading"]))

    def test_f2_reading_hash_mismatch_is_stale(self):
        r = self._r()
        r["reading_hash"] = it.content_hash({"other": "reading"})
        r["receipt_id"] = ip.receipt_id(r)
        _code(self, lambda: ip.validate_receipt(r, trace=self.tr, policy=self.pol), "stale_ref")

    def test_f3_forged_trace_is_refused(self):
        forged = copy.deepcopy(self.tr)
        forged["producer"]["version"] = "forged"  # shape-valid edit; trace_id no longer matches content
        _code(self, lambda: self._r(forged), "hash_mismatch")


class DispatchContractTests(unittest.TestCase):
    """H1.2b findings 5, 6, 7 and extras (unhashable sink, duplicate answers)."""

    def setUp(self):
        self.pol = ip.load_policy_file(ip.DEFAULT_POLICY_PATH)
        self.tr = _trace()
        self.q = [ip.question(move_id=m["move_id"], clause_id=m["clause_id"],
                              text=f"For {m['clause_id']}: which reading applies?", alternatives=["a", "b"], rank=i)
                  for i, m in enumerate(self.tr["moves"])]

    def _ans(self, entry, choice="a"):
        return ip.answer(entry, choice=choice, answered_by="ben", answered_at="2026-12-14T00:00:00Z")

    def test_f5_budget_comes_from_policy(self):
        out = ip.dispatch(self.q, policy=self.pol, trace=self.tr)
        self.assertEqual(len(out["dispatched"]), min(len(self.q), self.pol["question_budget"]))
        self.assertTrue(all(r["budget"] == self.pol["question_budget"] for r in out["receipts"]))

    def test_f5_budget_above_policy_is_refused(self):
        _code(self, lambda: ip.dispatch(self.q, policy=self.pol, budget=self.pol["question_budget"] + 1,
                                        trace=self.tr), "over_budget")

    def test_f6_transitive_invalidation(self):
        # chain R-TASK-1 <- H-TASK-1 <- R-TASK-3 (M2 depends on M1 depends on M0)
        tr = copy.deepcopy(self.tr)
        mv = {m["move_id"]: m for m in tr["moves"]}
        mv["R-TASK-3"]["depends_on"] = ["H-TASK-1"]
        q = [ip.question(move_id="R-TASK-1", clause_id="TASK-1", text="TASK-1: which reading?",
                         alternatives=["a", "b"], rank=0)]
        out = ip.dispatch(q, budget=0, trace=tr)
        res = ip.intake(self._ans(out["holes"][0]), dispatched=[], holes=out["holes"], trace=tr)
        self.assertEqual(res["status"], "late_reopened")
        self.assertEqual(res["invalidated"], ["H-TASK-1", "R-TASK-1", "R-TASK-3"])

    def test_f7_stale_and_unknown_are_both_status_not_exception(self):
        out = ip.dispatch(self.q, budget=1, trace=self.tr)
        ghost = {**out["dispatched"][0], "question_id": "q-unknown"}
        res = ip.intake(self._ans(ghost), dispatched=out["dispatched"], trace=self.tr)
        self.assertEqual((res["status"], res["invalidated"]), ("unknown", []))

    def test_duplicate_answer_is_not_applied_twice(self):
        out = ip.dispatch(self.q, budget=1, trace=self.tr)
        a = self._ans(out["dispatched"][0])
        res = ip.intake(a, dispatched=out["dispatched"], trace=self.tr,
                        answered=[out["dispatched"][0]["question_id"]])
        self.assertEqual((res["status"], res["invalidated"]), ("duplicate", []))

    def test_unhashable_sink_raises_policy_error(self):
        bad = copy.deepcopy(dict(self.pol)); bad["rows"] = copy.deepcopy(self.pol["rows"])
        cls = next(iter(bad["rows"])); bad["rows"][cls]["sinks"] = [["human_answer"]]
        bad["policy_id"] = ip.policy_id(bad)
        _code(self, lambda: ip.validate_policy(bad), "malformed")
        r = ip.build_receipt(trace=self.tr, policy=self.pol, move_id=self.tr["moves"][0]["move_id"],
                             proposed_by="x", skeptic={"budget": 0, "attacks": []})
        r["settled_by"]["sink"] = ["source_evidence"]; r["receipt_id"] = ip.receipt_id(r)
        _code(self, lambda: ip.validate_receipt(r), "malformed")


class ReviewOneQuestionClauseMatchTests(unittest.TestCase):
    """H1.2b review-1 #5 (probe P7): a question for R-1 that names only R-10 is refused."""

    def test_r10_text_does_not_name_r1(self):
        with self.assertRaises(ip.PolicyError) as cm:
            ip.question(move_id="M1", clause_id="R-1", text="Does R-10 mean all tasks or named ones?",
                        alternatives=["all", "named"], rank=1)
        self.assertEqual(cm.exception.code, "bad_phrasing")

    def test_exact_r1_is_accepted(self):
        q = ip.question(move_id="M1", clause_id="R-1", text="Does R-1 mean all tasks or named ones?",
                        alternatives=["all", "named"], rank=1)
        self.assertEqual(q["clause_id"], "R-1")
