"""H1.1 red tests: InterpretationTrace + grounding-ledger schemas (PDF v3 sec 5, 6.1-6.3, A.4.2)."""
import copy
import json
import unittest
from hashlib import sha256
from pathlib import Path

from specatom_hs import interpretation_trace as it

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "interpretation_trace"
SRC = b"***requirements***\n- [id:R-1] The service shall reject a :Task: without a name.\n"


def _ledger():
    return it.build_ledger(version=1, groundings=[
        {"term": "Task", "grounding": "record(name:text, owner:User)", "family": "hand-authored", "source_span": {"start": 0, "end": 18}},
    ])


def _trace(moves=None, source=SRC, ledger=None):
    ledger = ledger or _ledger()
    span = {"start": source.index(b"The"), "end": len(source) - 1}
    moves = moves if moves is not None else [
        {"move_id": "M1", "move_class": "term_grounding", "clause_id": "R-1", "span": span, "depends_on": [],
         "families": ["hand-authored"], "reading": {"ledger_term": "Task"}, "sink": "source_evidence",
         "settlement": {"citation_span": span}},
        {"move_id": "M2", "move_class": "hole_declaration", "clause_id": "R-1", "span": span, "depends_on": ["M1"],
         "families": ["hand-authored"], "reading": {"question": "whitespace-only name: rejected or stored?"}, "sink": "hole",
         "settlement": {"hole_kind": "underdetermined"}},
    ]
    return it.build_trace(source_bytes=source, source_path="mem.plain", ledger=ledger, moves=moves,
                          producer={"role": "hand-fixture", "version": "h1.1"})


class TaxonomyTests(unittest.TestCase):
    def test_six_move_classes_with_pdf_risk_and_policy(self):
        self.assertEqual(set(it.MOVE_CLASSES), {"term_grounding", "scope_resolution", "temporal_reading",
                                                "world_assumption", "policy_default", "hole_declaration"})
        self.assertEqual(it.MOVE_CLASSES["policy_default"]["risk"], "high")
        self.assertFalse(it.MOVE_CLASSES["policy_default"]["auto_commit"])
        self.assertFalse(it.MOVE_CLASSES["world_assumption"]["auto_commit"])
        self.assertEqual(it.MOVE_CLASSES["hole_declaration"]["risk"], "none")
        self.assertEqual(set(it.SINKS), {"source_evidence", "human_answer", "hole"})


class ValidTraceTests(unittest.TestCase):
    def test_valid_trace_and_ledger_validate(self):
        ledger = _ledger()
        it.validate_ledger(ledger)
        it.validate_trace(_trace(ledger=ledger), source_bytes=SRC, ledger=ledger)

    def test_round_trip_hash_is_stable(self):
        doc = _trace()
        text = it.canonical_json(doc)
        again = json.loads(text)
        self.assertEqual(it.canonical_json(again), text)
        self.assertEqual(it.content_hash(again), "sha256:" + sha256(text.encode("utf-8")).hexdigest())
        self.assertEqual(again["trace_id"], it.trace_id(again))
        shuffled = json.loads(json.dumps(doc, sort_keys=False))
        shuffled = dict(reversed(list(shuffled.items())))
        self.assertEqual(it.content_hash(shuffled), it.content_hash(doc))


class AdversarialTests(unittest.TestCase):
    def assertCode(self, code, fn):
        with self.assertRaises(it.TraceError) as ctx:
            fn()
        self.assertEqual(ctx.exception.code, code, str(ctx.exception))

    def _resign(self, doc):
        doc["trace_id"] = it.trace_id(doc)
        return doc

    def test_malformed_unknown_field(self):
        doc = _trace(); doc["extra"] = 1
        self.assertCode("malformed", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    def test_malformed_float(self):
        doc = _trace(); doc["moves"][0]["reading"]["weight"] = 0.5  # id not recomputable: floats rejected first
        self.assertCode("malformed", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    def test_duplicate_move_id(self):
        doc = _trace(); doc["moves"][1]["move_id"] = "M1"; doc["moves"][1]["depends_on"] = []; self._resign(doc)
        self.assertCode("duplicate_move_id", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    def test_stale_dependency_ref(self):
        doc = _trace(); doc["moves"][1]["depends_on"] = ["M9"]; self._resign(doc)
        self.assertCode("stale_ref", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    def test_stale_ledger_version(self):
        old = _ledger(); doc = _trace(ledger=old)
        newer = it.build_ledger(version=2, groundings=old["groundings"])
        self.assertCode("stale_ref", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=newer))

    def test_unknown_ledger_term(self):
        doc = _trace(); doc["moves"][0]["reading"]["ledger_term"] = "Owner"; self._resign(doc)
        self.assertCode("stale_ref", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    def test_source_hash_mismatch(self):
        doc = _trace()
        self.assertCode("hash_mismatch", lambda: it.validate_trace(doc, source_bytes=SRC + b" ", ledger=_ledger()))

    def test_trace_id_mismatch(self):
        doc = _trace(); doc["moves"][0]["clause_id"] = "R-2"
        self.assertCode("hash_mismatch", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    def test_ledger_id_mismatch(self):
        led = _ledger(); led["version"] = 7
        self.assertCode("hash_mismatch", lambda: it.validate_ledger(led))

    def test_dependency_cycle(self):
        doc = _trace(); doc["moves"][0]["depends_on"] = ["M2"]; self._resign(doc)
        self.assertCode("cycle", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    def test_self_dependency_is_cycle(self):
        doc = _trace(); doc["moves"][0]["depends_on"] = ["M1"]; self._resign(doc)
        self.assertCode("cycle", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    def test_span_overflow(self):
        doc = _trace(); doc["moves"][0]["span"] = {"start": 0, "end": len(SRC) + 1}; self._resign(doc)
        self.assertCode("span_overflow", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    def test_inverted_span(self):
        doc = _trace(); doc["moves"][0]["span"] = {"start": 5, "end": 5}; self._resign(doc)
        self.assertCode("span_overflow", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    def test_missing_family_attribution(self):
        doc = _trace(); doc["moves"][0]["families"] = []; self._resign(doc)
        self.assertCode("missing_family", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    def test_unknown_move_class(self):
        doc = _trace(); doc["moves"][0]["move_class"] = "plausible_reading"; self._resign(doc)
        self.assertCode("unknown_move_class", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    def test_plausibility_is_not_a_sink(self):
        doc = _trace(); doc["moves"][0]["sink"] = "most_plausible"; self._resign(doc)
        self.assertCode("bad_sink", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    def test_high_risk_move_cannot_settle_by_consensus_evidence_alone(self):
        span = {"start": 0, "end": 10}
        moves = [{"move_id": "P1", "move_class": "policy_default", "clause_id": "R-1", "span": span, "depends_on": [],
                  "families": ["fam-a", "fam-b"], "reading": {"default": "assign owner"}, "sink": "source_evidence",
                  "settlement": {"citation_span": span}}]
        doc = _trace(moves=moves)
        self.assertCode("bad_sink", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))


class FixtureFileTests(unittest.TestCase):
    def test_adversarial_fixture_files_are_rejected_with_expected_code(self):
        files = sorted((FIX / "adversarial").glob("*.json"))
        self.assertGreaterEqual(len(files), 7)
        seen = set()
        for path in files:
            case = json.loads(path.read_text())
            with self.subTest(path.name), self.assertRaises(it.TraceError) as ctx:
                it.validate_fixture_case(case, ROOT)
            self.assertEqual(ctx.exception.code, case["expect"])
            seen.add(case["expect"])
        self.assertTrue({"malformed", "duplicate_move_id", "stale_ref", "hash_mismatch", "cycle",
                         "span_overflow", "missing_family"} <= seen)

    def test_legacy_profiles_as_traces_validate_against_exact_bytes(self):
        names = {"01_greeting", "02_task_list", "03_forecast"}
        for name in sorted(names):
            with self.subTest(name):
                trace = json.loads((FIX / "legacy" / f"{name}.trace.json").read_text())
                ledger = json.loads((FIX / "legacy" / f"{name}.ledger.json").read_text())
                src = (ROOT / "examples" / "evaluation" / f"{name}.plain").read_bytes()
                it.validate_trace(trace, source_bytes=src, ledger=ledger)
                clause_ids = {m["clause_id"] for m in trace["moves"]}
                self.assertTrue(clause_ids)
                self.assertEqual((FIX / "legacy" / f"{name}.trace.json").read_text(), it.canonical_json(trace) + "\n")


if __name__ == "__main__":
    unittest.main()
