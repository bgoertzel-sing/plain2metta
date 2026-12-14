"""H1.1/H1.2 tests: InterpretationTrace + grounding-ledger schemas (PDF v3 sec 5, 6.1-6.3, A.4.2)."""
import copy
import json
import unittest
from hashlib import sha256
from pathlib import Path

from specatom_hs import interpretation_trace as it

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "interpretation_trace"
SRC = (b"***definitions***\n- :Task: is a named unit of work owned by a :User:.\n\n"
       b"***requirements***\n- [id:R-1] The service shall reject a :Task: without a name.\n")
DEF_SPAN = {"start": SRC.index(b"- :Task:"), "end": SRC.index(b":User:.") + 7}
REQ_SPAN = {"start": SRC.index(b"- [id:R-1]"), "end": len(SRC) - 1}


def _ledger(version=1, source=SRC):
    return it.build_ledger(version=version, source_bytes=source, source_path="mem.plain", groundings=[
        {"term": "Task", "grounding": "record(name:text, owner:User)", "family": "hand-authored",
         "source_span": dict(DEF_SPAN)},
    ])


def _trace(moves=None, source=SRC, ledger=None):
    ledger = ledger or _ledger(source=source)
    span = dict(REQ_SPAN)
    moves = moves if moves is not None else [
        {"move_id": "M1", "move_class": "term_grounding", "clause_id": "R-1", "span": span, "depends_on": [],
         "families": ["hand-authored"], "reading": {"ledger_term": "Task", "phrase": ":Task:"},
         "sink": "source_evidence", "settlement": {"citation_span": dict(DEF_SPAN)}},
        {"move_id": "M2", "move_class": "hole_declaration", "clause_id": "R-1", "span": span, "depends_on": ["M1"],
         "families": ["hand-authored"],
         "reading": {"question": "whitespace-only name: rejected or stored?", "alternatives": ["rejected", "stored"]},
         "sink": "hole", "settlement": {"hole_kind": "underdetermined"}},
    ]
    return it.build_trace(source_bytes=source, source_path="mem.plain", ledger=ledger, moves=moves,
                          producer={"role": "hand-fixture", "version": "h1.2"})


class TaxonomyTests(unittest.TestCase):
    def test_six_move_classes_with_pdf_risk_and_policy(self):
        self.assertEqual(set(it.MOVE_CLASSES), {"term_grounding", "scope_resolution", "temporal_reading",
                                                "world_assumption", "policy_default", "hole_declaration"})
        self.assertEqual(it.MOVE_CLASSES["policy_default"]["risk"], "high")
        self.assertFalse(it.MOVE_CLASSES["policy_default"]["auto_commit"])
        self.assertFalse(it.MOVE_CLASSES["world_assumption"]["auto_commit"])
        self.assertEqual(it.MOVE_CLASSES["hole_declaration"]["risk"], "none")
        # v2: "consensus" records a s6.3 auto-commit; it is not a fourth way to settle a divergence.
        self.assertEqual(set(it.SINKS), {"source_evidence", "consensus", "human_answer", "hole"})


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
        newer = _ledger(version=2)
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
        moves = [{"move_id": "P1", "move_class": "policy_default", "clause_id": "R-1", "span": dict(REQ_SPAN),
                  "depends_on": [], "families": ["fam-a", "fam-b"],
                  "reading": {"situation": "task arrives without an owner", "default": "assign owner"},
                  "sink": "source_evidence", "settlement": {"citation_span": dict(DEF_SPAN)}}]
        doc = _trace(moves=moves)
        self.assertCode("bad_sink", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))


def _move(**over):
    base = {"move_id": "X1", "move_class": "term_grounding", "clause_id": "R-1", "span": dict(REQ_SPAN),
            "depends_on": [], "families": ["fam-a"], "reading": {"ledger_term": "Task", "phrase": ":Task:"},
            "sink": "source_evidence", "settlement": {"citation_span": dict(DEF_SPAN)}}
    base.update(over)
    return base


class PartAFollowUpTests(unittest.TestCase):
    """H1.2 Part A: review follow-ups on the H1.1 contract."""

    def assertCode(self, code, fn):
        with self.assertRaises(it.TraceError) as ctx:
            fn()
        self.assertEqual(ctx.exception.code, code, str(ctx.exception))

    def _check(self, moves, code):
        doc = _trace(moves=moves)
        self.assertCode(code, lambda: it.validate_trace(doc, source_bytes=SRC, ledger=_ledger()))

    # A1: a move may not cite (only) its own span (PDF s5: "another clause in the document decides it")
    def test_a1_self_citation_rejected(self):
        self._check([_move(settlement={"citation_span": dict(REQ_SPAN)})], "self_citation")

    def test_a1_citation_overlapping_own_span_rejected(self):
        inner = {"start": REQ_SPAN["start"] + 2, "end": REQ_SPAN["start"] + 12}
        self._check([_move(settlement={"citation_span": inner})], "self_citation")

    def test_a1_citation_of_other_clause_accepted(self):
        doc = _trace(moves=[_move()])
        it.validate_trace(doc, source_bytes=SRC, ledger=_ledger())

    # A2: per-class reading shapes
    def test_a2_reading_shapes_declared_for_every_class(self):
        self.assertEqual(set(it.READING_SHAPES), set(it.MOVE_CLASSES))

    def test_a2_missing_reading_key_rejected(self):
        self._check([_move(reading={"ledger_term": "Task"})], "bad_reading")

    def test_a2_unknown_reading_key_rejected(self):
        self._check([_move(reading={"ledger_term": "Task", "phrase": ":Task:", "guess": "x"})], "bad_reading")

    def test_a2_reading_phrase_must_occur_in_span(self):
        self._check([_move(reading={"ledger_term": "Task", "phrase": "owner"})], "bad_reading")

    def test_a2_world_assumption_value_is_closed_or_open(self):
        mv = _move(move_class="world_assumption", families=["fam-a"], sink="hole",
                   reading={"predicate": "stored task", "world": "maybe"}, settlement={"hole_kind": "underdetermined"})
        self._check([mv, _move(move_id="X2")], "bad_reading")

    def test_a2_scope_alternatives_must_exclude_chosen_scope(self):
        mv = _move(move_class="scope_resolution", sink="human_answer",
                   reading={"phrase": "a :Task:", "scope": "each", "alternatives": ["each"]},
                   settlement={"question": "q?", "answer": "each", "answered_at": "t"})
        self._check([mv, _move(move_id="X2")], "bad_reading")

    def test_a2_legacy_assertions_are_optional_text_list(self):
        self._check([_move(reading={"ledger_term": "Task", "phrase": ":Task:", "assertions": [1]})], "bad_reading")

    # A3: ledger_ref typed without a ledger; ledger spans bounded; ledger bound to source
    def test_a3_ledger_ref_typed_without_ledger(self):
        for key, bad in (("content_hash", "not-a-hash"), ("version", "1"), ("version", 0), ("ledger_id", "")):
            with self.subTest(key=key, bad=bad):
                doc = _trace(); doc["ledger_ref"][key] = bad; doc["trace_id"] = it.trace_id(doc)
                self.assertCode("malformed", lambda: it.validate_trace(doc, source_bytes=SRC))

    def test_a3_ledger_span_bounded_by_its_source(self):
        led = _ledger(); led["groundings"][0]["source_span"] = {"start": 0, "end": len(SRC) + 5}
        led["ledger_id"] = it.ledger_id(led)
        self.assertCode("span_overflow", lambda: it.validate_ledger(led))

    def test_a3_ledger_bound_to_source_bytes(self):
        led = _ledger()
        self.assertCode("hash_mismatch", lambda: it.validate_ledger(led, source_bytes=SRC + b" "))

    def test_a3_ledger_span_must_contain_its_term(self):
        led = _ledger(); led["groundings"][0]["source_span"] = dict(REQ_SPAN)
        led["groundings"][0]["term"] = "User"; led["ledger_id"] = it.ledger_id(led)
        self.assertCode("bad_grounding_span", lambda: it.validate_ledger(led, source_bytes=SRC))

    def test_a3_trace_and_ledger_must_share_source(self):
        other = SRC.replace(b"reject", b"refuse")
        led = _ledger(source=other)
        doc = _trace(ledger=led)  # bound to SRC bytes, ledger to other bytes
        doc["source"]["content_hash"] = it.bytes_hash(SRC); doc["trace_id"] = it.trace_id(doc)
        self.assertCode("hash_mismatch", lambda: it.validate_trace(doc, source_bytes=SRC, ledger=led))

    # A4: lone surrogates fail closed; hashing agrees with the artifact spine
    def test_a4_lone_surrogate_is_trace_error(self):
        doc = _trace(); doc["producer"]["role"] = "bad\ud800"
        self.assertCode("malformed", lambda: it.validate_trace(doc))
        self.assertCode("malformed", lambda: it.content_hash(doc))
        self.assertCode("malformed", lambda: it.trace_id(doc))

    def test_a4_hash_matches_spine_content_sha256(self):
        from specatom_hs.projects import content_sha256
        doc = _trace(); doc["producer"]["role"] = "r\u00f4le-\U0001f600"; doc["trace_id"] = it.trace_id(doc)
        self.assertEqual(it.content_hash(doc), content_sha256(it.canonical_json(doc)))

    # A5: TASK-3 re-judged: stays term_grounding but must cite the :Task: definition, not itself
    def test_a5_task3_cites_task_definition(self):
        trace = json.loads((FIX / "legacy" / "02_task_list.trace.json").read_text())
        src = (ROOT / "examples" / "evaluation" / "02_task_list.plain").read_bytes()
        move = next(m for m in trace["moves"] if m["clause_id"] == "TASK-3")
        self.assertEqual((move["move_class"], move["sink"]), ("term_grounding", "source_evidence"))
        cite = move["settlement"]["citation_span"]
        self.assertTrue(src[cite["start"]:cite["end"]].startswith(b"- :Task: is"))
        self.assertEqual(move["reading"]["ledger_term"], "Task")

    # consensus sink (needed so a low-risk agreement can auto-commit, PDF s6.3)
    def test_consensus_sink_needs_two_families(self):
        self._check([_move(sink="consensus", settlement={"skeptic_budget": 3})], "bad_sink")

    def test_consensus_sink_accepted_cross_family(self):
        doc = _trace(moves=[_move(sink="consensus", families=["fam-a", "fam-b"], settlement={"skeptic_budget": 3})])
        it.validate_trace(doc, source_bytes=SRC, ledger=_ledger())

    def test_consensus_sink_never_for_high_risk(self):
        mv = _move(move_class="policy_default", sink="consensus", families=["fam-a", "fam-b"],
                   reading={"situation": "missing owner", "default": "assign"}, settlement={"skeptic_budget": 3})
        self._check([mv, _move(move_id="X2")], "bad_sink")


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


class SameClauseCitationTests(unittest.TestCase):
    """H1.2b finding 1: a source_evidence citation must come from ANOTHER clause (PDF s5),
    not merely a non-overlapping span inside the move's own [id:X] clause line."""

    def test_citation_inside_own_clause_line_is_refused(self):
        start = SRC.index(b"- [id:R-1]")
        own = {"start": start, "end": SRC.index(b" without")}
        cite = {"start": SRC.index(b"without"), "end": len(SRC) - 1}
        moves = [{"move_id": "M1", "move_class": "term_grounding", "clause_id": "R-1", "span": own,
                  "depends_on": [], "families": ["hand-authored"],
                  "reading": {"ledger_term": "Task", "phrase": ":Task:"},
                  "sink": "source_evidence", "settlement": {"citation_span": cite}}]
        tr = _trace(moves=moves)  # build_trace does not validate; the validator must refuse it
        with self.assertRaises(it.TraceError) as cm:
            it.validate_trace(tr, source_bytes=SRC, ledger=_ledger())
        self.assertEqual(cm.exception.code, "self_citation")

    def _mislabelled(self, label):
        start = SRC.index(b"- [id:R-1]")
        own = {"start": start, "end": SRC.index(b" without")}
        cite = {"start": SRC.index(b"without"), "end": len(SRC) - 1}
        return [{"move_id": "M1", "move_class": "term_grounding", "clause_id": label, "span": own,
                 "depends_on": [], "families": ["hand-authored"],
                 "reading": {"ledger_term": "Task", "phrase": ":Task:"},
                 "sink": "source_evidence", "settlement": {"citation_span": cite}}]

    def test_review1_mislabelled_clause_id_cannot_evade_same_clause_rule(self):
        # review-1 probes P2 (label names another existing clause) and P3 (label names no clause)
        for label in ("R-2", "NOPE-9"):
            with self.subTest(label=label):
                tr = _trace(moves=self._mislabelled(label))
                with self.assertRaises(it.TraceError) as cm:
                    it.validate_trace(tr, source_bytes=SRC, ledger=_ledger())
                self.assertIn(cm.exception.code, {"self_citation", "malformed"})

    def test_review1_unhashable_sink_or_class_is_trace_error(self):
        # review-1 probes P5/P5b: list-valued sink / move_class must be TraceError, not TypeError
        for field in ("sink", "move_class"):
            with self.subTest(field=field):
                moves = self._mislabelled("R-1")
                moves[0][field] = ["source_evidence"]
                with self.assertRaises(it.TraceError):
                    it.validate_trace(_trace(moves=moves))

    def test_clause_match_is_exact_r1_vs_r10(self):
        src = SRC + b"- [id:R-10] The service shall log every :Task:.\n"
        cite = {"start": src.index(b"- [id:R-10]"), "end": len(src) - 1}
        moves = [{"move_id": "M1", "move_class": "term_grounding", "clause_id": "R-1", "span": dict(REQ_SPAN),
                  "depends_on": [], "families": ["hand-authored"],
                  "reading": {"ledger_term": "Task", "phrase": ":Task:"},
                  "sink": "source_evidence", "settlement": {"citation_span": cite}}]
        tr = _trace(moves=moves, source=src)  # R-10 is another clause: admitted
        self.assertIs(it.validate_trace(tr, source_bytes=src, ledger=_ledger(source=src)), tr)
