"""H1.5: O1-O4 benchmark specification manifests (plain2metta v3 B.1, B.3-B.7). Provider-free."""
import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from specatom_hs import benchmark_spec as bs

ROOT = Path(__file__).resolve().parents[1]
SPECS = ROOT / "benchmarks/specs"


def _spec(sid="O1"):
    return json.loads((SPECS / f"{sid}.json").read_text(encoding="utf-8"))


class SpecCase(unittest.TestCase):
    def code(self, fn, code):
        with self.assertRaises(bs.BenchmarkSpecError) as cm:
            fn()
        self.assertEqual(cm.exception.code, code, str(cm.exception))

    def bad(self, mutate, code="rule", sid="O1"):
        d = _spec(sid)
        mutate(d)
        self.code(lambda: bs.validate_spec(d), code)


class TestCommittedPack(SpecCase):
    def test_pack_loads_with_recorded_hashes(self):
        pack = bs.load_pack(SPECS)
        self.assertEqual(sorted(pack), ["O1", "O2", "O3", "O4"])

    def test_b7_order(self):
        pack = bs.load_pack(SPECS)
        self.assertEqual(sorted(pack, key=lambda s: pack[s]["sequence"]), ["O1", "O4", "O2", "O3"])

    def test_paper_minimums(self):
        for sid, (_, _, min_code) in bs.EXPECTED.items():
            d = _spec(sid)
            kinds = [m["kind"] for m in d["mutants"]]
            self.assertGreaterEqual(kinds.count("code"), min_code, sid)
            self.assertGreaterEqual(kinds.count("interpretation"), 2, sid)
            self.assertTrue(d["out_of_fragment"], sid)

    def test_no_gold_in_pack(self):
        for path in SPECS.glob("*.json"):
            text = path.read_text(encoding="utf-8")
            for key in bs.FORBIDDEN_KEYS:
                self.assertNotIn(f'"{key}"', text, path.name)

    def test_g6_never_claimed(self):
        for sid in bs.EXPECTED:
            for ob in _spec(sid)["obligations"]:
                self.assertFalse(ob["grades"]["G6"], ob["id"])

    def test_schema_document_matches_validator(self):
        schema = json.loads((SPECS / "schema.json").read_text(encoding="utf-8"))
        self.assertEqual(set(schema["required"]), bs.SPEC_FIELDS)
        self.assertEqual(set(schema["properties"]), bs.SPEC_FIELDS | bs.SPEC_OPTIONAL)
        ob = schema["$defs"]["obligation"]
        self.assertEqual(set(ob["required"]), bs.OBLIGATION_FIELDS)
        self.assertEqual(set(ob["properties"]), bs.OBLIGATION_FIELDS | bs.OBLIGATION_OPTIONAL)
        mu = schema["$defs"]["mutant"]
        self.assertEqual(set(mu["required"]), bs.MUTANT_FIELDS)
        self.assertEqual(set(mu["properties"]), bs.MUTANT_FIELDS | bs.MUTANT_OPTIONAL)
        sc = schema["properties"]["scoring"]
        self.assertEqual(set(sc["required"]), bs.SCORING_TEXT | {"metrics", "gates"})


class TestMalformedAndDuplicate(SpecCase):
    def test_not_json(self):
        self.code(lambda: bs.parse_json(b"{", "x"), "malformed")

    def test_not_utf8(self):
        self.code(lambda: bs.parse_json(b'{"a": "\xff"}', "x"), "malformed")

    def test_duplicate_json_key(self):
        self.code(lambda: bs.parse_json(b'{"id": "O1", "id": "O2"}', "x"), "duplicate")

    def test_missing_field(self):
        self.bad(lambda d: d.pop("budgets"), "malformed")

    def test_unknown_field(self):
        self.bad(lambda d: d.update(extra=1), "malformed")

    def test_lone_surrogate(self):
        self.bad(lambda d: d.update(title="x\ud800"), "malformed")

    def test_duplicate_obligation_id(self):
        self.bad(lambda d: d["obligations"].append(copy.deepcopy(d["obligations"][0])), "duplicate")

    def test_duplicate_mutant_id(self):
        self.bad(lambda d: d["mutants"].append(copy.deepcopy(d["mutants"][1])), "duplicate")


class TestCommonRules(SpecCase):
    def test_wrong_section(self):
        self.bad(lambda d: d["source"].update(section="B.4"))

    def test_wrong_sequence(self):
        self.bad(lambda d: d.update(sequence=1))

    def test_unbounded_environment(self):
        self.bad(lambda d: d["environment"].update(finite=False))

    def test_missing_outcome_criterion(self):
        self.bad(lambda d: d["outcome_defaults"].pop("blocked"), "malformed")

    def test_unknown_backend(self):
        self.bad(lambda d: d["obligations"][0]["backends"].append("coq"))

    def test_inapplicable_backend_used(self):
        self.bad(lambda d: d["obligations"][0]["backends"].append("monitor"))

    def test_unjustified_zero(self):
        self.bad(lambda d: d["obligations"][2]["grade_notes"].pop("G3"))

    def test_g5_without_owner(self):
        def m(d):
            ob = d["obligations"][7]  # metta + python only
            ob["grades"]["G5"] = True
            ob["grade_notes"].pop("G5")
        self.bad(m)

    def test_g6_claim_without_monitor(self):
        self.bad(lambda d: d["obligations"][0]["grades"].update(G6=True))

    def test_acceptable_unknown_needs_reason(self):
        self.bad(lambda d: d["obligations"][0]["acceptable"].append("unknown"))

    def test_acceptable_fail_rejected(self):
        self.bad(lambda d: d["obligations"][0]["acceptable"].append("fail"))

    def test_no_out_of_fragment(self):
        self.bad(lambda d: d.update(out_of_fragment=[]), "malformed")

    def test_out_of_fragment_must_not_pass(self):
        self.bad(lambda d: d["out_of_fragment"][0].update(desired="pass"))

    def test_too_few_code_mutants(self):
        self.bad(lambda d: d.update(mutants=[m for m in d["mutants"] if m["id"] != "O1-M8"]))

    def test_one_interpretation_mutant(self):
        self.bad(lambda d: d.update(mutants=[m for m in d["mutants"] if m["id"] != "O1-IM2"]))

    def test_no_invariant_only_mutant(self):
        def m(d):
            d["mutants"][0].pop("invariant_only")
            d["mutants"][0].pop("invariant")
        self.bad(m)

    def test_mutant_target_unknown(self):
        self.bad(lambda d: d["mutants"][1].update(targets=["O1-OB99"]))

    def test_interpretation_mutant_inherits_evidence(self):
        self.bad(lambda d: d["mutants"][8].update(disposition="admit"))

    def test_o1_planting_classes(self):
        self.bad(lambda d: d["plantings"].update(required_classes=["a", "c"]))

    def test_gold_must_stay_sealed(self):
        self.bad(lambda d: d["plantings"].update(gold="inline"))

    def test_gold_material_rejected(self):
        # Strict field sets keep gold records out of every object; the scan is a second line.
        self.bad(lambda d: d["envelope"].update(gold_questions=["q"]), "malformed")
        self.bad(lambda d: d["plantings"].update(planted_items=[]), "malformed")
        self.code(lambda: bs._scan_forbidden({"a": [{"answers": 1}]}, "x"), "rule")

    def test_byte_matched_admission(self):
        self.bad(lambda d: d["hive"].update(admission="profile"))

    def test_single_family(self):
        self.bad(lambda d: d["budgets"].update(interpreter_families=1), "malformed")

    def test_every_spec_is_checked(self):
        for sid in ("O2", "O3", "O4"):
            self.bad(lambda d: d["environment"].update(finite=False), sid=sid)


class TestScoringOpenQuestionsCitations(SpecCase):
    """Review 1 findings F1-F4: scoring rule, open questions, per-element citations, parser gaps."""

    def test_every_spec_has_gates_metrics_and_verdict(self):
        for sid in bs.EXPECTED:
            s = _spec(sid)["scoring"]
            self.assertEqual({g["id"] for g in s["gates"]}, bs.REQUIRED_GATES)
            self.assertEqual({m["id"] for m in s["metrics"]}, bs.REQUIRED_METRICS)
            self.assertIn("waived", s["verdict"])

    def test_missing_gate_rejected(self):
        self.bad(lambda d: d["scoring"]["gates"].pop())

    def test_extra_metric_rejected(self):
        self.bad(lambda d: d["scoring"]["metrics"].append({"id": "accuracy", "definition": "x", "source": "y"}))

    def test_unsourced_gate_rejected(self):
        self.bad(lambda d: d["scoring"]["gates"][0].pop("source"), "malformed")

    def test_scoring_without_verdict_rejected(self):
        self.bad(lambda d: d["scoring"].pop("verdict"), "malformed")

    def test_open_questions_present_and_linked(self):
        for sid in bs.EXPECTED:
            d = _spec(sid)
            ids = {q["id"] for q in d["open_questions"]}
            self.assertTrue({f"{sid}-Q1", f"{sid}-Q2", f"{sid}-Q4"} <= ids)
            for m in d["mutants"]:
                if "open_question" in m:
                    self.assertIn(m["open_question"], ids)
                    self.assertTrue(m["also_acceptable"])

    def test_paper_open_dispositions_accept_any_honest_outcome(self):
        # B.4, B.5 and B.6 say only "planted" for these; B.2 counts any of the three as honest.
        for sid, mid in (("O2", "O2-IM2"), ("O3", "O3-IM1"), ("O4", "O4-IM2")):
            m = next(m for m in _spec(sid)["mutants"] if m["id"] == mid)
            self.assertEqual({m["disposition"], *m["also_acceptable"]}, bs.DISPOSITIONS)

    def test_dangling_open_question_rejected(self):
        self.bad(lambda d: d["mutants"][-1].update(also_acceptable=["hole"], open_question="O1-Q99"))

    def test_open_question_without_alternatives_rejected(self):
        self.bad(lambda d: d["mutants"][-1].update(open_question="O1-Q1"))

    def test_bad_open_question_id_rejected(self):
        self.bad(lambda d: d["open_questions"][0].update(id="Q1"))

    def test_duplicate_open_question_rejected(self):
        self.bad(lambda d: d["open_questions"].append(dict(d["open_questions"][0])))

    def test_no_open_questions_rejected(self):
        self.bad(lambda d: d.update(open_questions=[]), "malformed")

    def test_citations_cover_every_element(self):
        for sid in bs.EXPECTED:
            d = _spec(sid)
            self.assertEqual(set(d["citations"]), (set(d) - bs.UNCITED) | {"grades"})

    def test_uncited_element_rejected(self):
        self.bad(lambda d: d["citations"].pop("plantings"), "malformed")

    def test_fixture_items_must_be_text(self):
        self.bad(lambda d: d["environment"].update(fixtures=[1]), "malformed")

    def test_gold_prefix_trick_rejected(self):
        self.bad(lambda d: d["plantings"].update(gold="sealed? no: the answer is capture"))

    def test_acceptable_without_pass_rejected(self):
        def m(d):
            ob = d["obligations"][0]
            ob["acceptable"] = ["unknown"]
            ob["unknown"] = "justified"
        self.bad(m)

    def test_json_schema_validates_pack_and_rejects_probes(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema not installed; the parser above is authoritative")
        schema = json.loads((SPECS / "schema.json").read_text(encoding="utf-8"))
        self.assertTrue(schema["$id"].startswith("https://"))
        for cls in (jsonschema.Draft7Validator, jsonschema.validators.validator_for(schema)):
            cls.check_schema(schema)
            v = cls(schema)
            for sid in bs.EXPECTED:
                self.assertEqual([e.message for e in v.iter_errors(_spec(sid))], [], sid)
            probes = [lambda d: d["environment"].update(fixtures=[1]),
                      lambda d: d["plantings"].update(gold="sealed? no"),
                      lambda d: d["obligations"][0].update(acceptable=["unknown"]),
                      lambda d: d["scoring"].pop("gates"),
                      lambda d: d.pop("open_questions"),
                      lambda d: d["obligations"][6].pop("unknown_grades"),
                      lambda d: d["obligations"][0].update(unknown_grades=d["obligations"][0]["grades"],
                                                           unknown_grade_notes={"G6": "x"})]
            for i, probe in enumerate(probes):
                d = _spec("O1")
                probe(d)
                self.assertFalse(v.is_valid(d), f"{cls.__name__} probe {i}")


class TestUnknownOutcomeVectors(SpecCase):
    """Review 2 finding 1: a Pass-or-Unknown obligation has an expected vector for each outcome."""

    CASES = {("O1", "O1-OB7"): ("1110010", "1110000"), ("O2", "O2-OB5"): ("1111110", "1111100"),
             ("O3", "O3-OB5"): ("1111000", "1110000")}

    @staticmethod
    def _vec(g):
        return "".join("1" if g[f"G{i}"] else "0" for i in range(7))

    @staticmethod
    def _ob(d, oid):
        return next(o for o in d["obligations"] if o["id"] == oid)

    def test_every_unknown_acceptable_obligation_has_both_vectors(self):
        seen = {}
        for sid in bs.EXPECTED:
            for ob in _spec(sid)["obligations"]:
                if "unknown" in ob["acceptable"]:
                    seen[(sid, ob["id"])] = (self._vec(ob["grades"]), self._vec(ob["unknown_grades"]))
                else:
                    self.assertNotIn("unknown_grades", ob)
        self.assertEqual(seen, self.CASES)

    def test_obligation_rule_names_the_vector_per_outcome(self):
        for sid in bs.EXPECTED:
            rule = _spec(sid)["scoring"]["obligation_rule"]
            self.assertIn("`grades` for Pass, `unknown_grades` for Unknown", rule)

    def test_missing_unknown_vector_rejected(self):
        self.bad(lambda d: [self._ob(d, "O1-OB7").pop(k) for k in ("unknown_grades", "unknown_grade_notes")])

    def test_unknown_vector_on_pass_only_obligation_rejected(self):
        def m(d):
            ob = self._ob(d, "O1-OB8")
            ob["unknown_grades"] = dict(ob["grades"], G4=False)
            ob["unknown_grade_notes"] = {"G4": "x"}
        self.bad(m)

    def test_unknown_claiming_more_than_pass_rejected(self):
        self.bad(lambda d: self._ob(d, "O1-OB7")["unknown_grades"].update(G3=True))

    def test_unjustified_unknown_zero_rejected(self):
        self.bad(lambda d: self._ob(d, "O1-OB7")["unknown_grade_notes"].clear())

    def test_unknown_identical_to_pass_rejected(self):
        def m(d):
            ob = self._ob(d, "O1-OB7")
            ob["unknown_grades"]["G5"] = True
            ob["unknown_grade_notes"].clear()
        self.bad(m)

    def test_unknown_without_provenance_rejected(self):
        def m(d):
            ob = self._ob(d, "O1-OB7")
            ob["unknown_grades"]["G0"] = False
            ob["unknown_grade_notes"]["G0"] = "x"
        self.bad(m)

    def test_unknown_grades_shape_checked(self):
        self.bad(lambda d: self._ob(d, "O1-OB7")["unknown_grades"].pop("G6"), "malformed")


class TestIndexPage(unittest.TestCase):
    """Review 2 finding 2: the README says what each benchmark tests that the others don't, and the order."""

    def test_readme_has_one_row_per_benchmark_in_build_order(self):
        text = (SPECS.parent.parent / "docs/design/h1/benchmarks/README.md").read_text(encoding="utf-8")
        section = text.split("## What each benchmark tests", 1)[1].split("\n## ", 1)[0]
        rows = [l for l in section.splitlines() if l.startswith("| ") and not l.startswith("| build")]
        order = sorted(bs.EXPECTED, key=lambda s: bs.EXPECTED[s][1])
        self.assertEqual([r.split("|")[2].strip().split()[0] for r in rows], order)
        for r, sid in zip(rows, order):
            self.assertEqual(r.split("|")[1].strip(), str(bs.EXPECTED[sid][1]))
            self.assertIn(f"`{_spec(sid)['shape']}`", r)


class TestIndex(SpecCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        for p in SPECS.glob("*.json"):
            shutil.copy(p, self.dir / p.name)

    def tearDown(self):
        shutil.rmtree(self.dir)

    def edit(self, name, fn):
        path = self.dir / name
        d = json.loads(path.read_text(encoding="utf-8"))
        fn(d)
        path.write_text(json.dumps(d), encoding="utf-8")

    def test_copy_loads(self):
        self.assertEqual(len(bs.load_pack(self.dir)), 4)

    def test_hash_mismatch(self):
        self.edit("O2.json", lambda d: d.update(title=d["title"] + "!"))
        self.code(lambda: bs.load_pack(self.dir), "hash_mismatch")

    def test_stale_version(self):
        self.edit("O3.json", lambda d: d.update(version=2))
        self.code(lambda: bs.load_pack(self.dir), "stale_ref")

    def test_missing_spec_in_index(self):
        self.edit("INDEX.json", lambda d: d["specs"].pop("O4"))
        self.code(lambda: bs.load_pack(self.dir), "malformed")

    def test_swapped_file(self):
        shutil.copy(self.dir / "O1.json", self.dir / "O2.json")
        self.code(lambda: bs.load_pack(self.dir), "rule")


if __name__ == "__main__":
    unittest.main()
