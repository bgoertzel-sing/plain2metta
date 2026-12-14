"""H0b: each requirement of the admitted examples is graded from its own evidence.

The grade vectors asserted here are never written by the code under test: they
are composed by compose_validation_verdict from MeTTa and Python runs of the
reference implementations against a per-requirement plan.  The tests that
change one runtime's program show that a vector follows the evidence.
"""
import unittest
from pathlib import Path

from specatom_hs.evaluation import reference_logical_ir
from specatom_hs.evaluation_sandbox import run_metta_reference, run_python_reference
from specatom_hs.requirement_grading import grade_requirements, metta_observation_lines

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "evaluation"
REQUIREMENTS = {
    "01_greeting": ["GREET-1", "GREET-2"],
    "02_task_list": ["TASK-1", "TASK-2", "TASK-3"],
    "03_forecast": ["FORECAST-1", "FORECAST-2", "FORECAST-3", "FORECAST-4"],
}
G0_TO_G3 = {"G0": True, "G1": True, "G2": True, "G3": True, "G4": False, "G5": False, "G6": False}


def source(name):
    return (EXAMPLES / f"{name}.plain").read_text(encoding="utf-8")


def metta_panic(program, timeout_seconds=2):
    """The VM2 failure: Hyperon aborts before evaluating anything."""
    return {"exit_code": -6, "stdout": "",
            "stderr": "thread '<unnamed>' panicked at lib/src/metta/runner/environment.rs:289:54:\n"
                      "Os { code: 30, kind: ReadOnlyFilesystem }\n",
            "duration_ms": 1, "runtime": "hyperon-cli", "runtime_version": "0.2.10",
            "runtime_path": "metta",
            "limits": {"cpu_seconds": 2, "memory_mib": 128, "file_mib": 1, "processes": 1,
                       "timeout_seconds": timeout_seconds}}


def by_requirement(result):
    return {chain["requirement_id"]: chain for chain in result["chains"]}


class RequirementGradingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.forecast = grade_requirements(source("03_forecast"))

    def test_graded_chain_carries_one_obligation_per_logical_ir_requirement_with_source_span(self):
        text = source("03_forecast")
        logical = reference_logical_ir(text).obligations
        chains = self.forecast["chains"]
        self.assertEqual(REQUIREMENTS["03_forecast"], [chain["requirement_id"] for chain in chains])
        self.assertEqual([item.requirement_id for item in logical], [chain["requirement_id"] for chain in chains])
        obligation_ids = set()
        for chain, item in zip(chains, logical):
            payload = chain["obligation"]["payload"]
            obligation_ids.add(payload["obligation_id"])
            self.assertEqual("obligation:" + item.requirement_id, payload["obligation_id"])
            self.assertEqual({"requirement_id": item.requirement_id,
                              "planned_test_ids": list(item.planned_test_ids),
                              "source_clause_ids": list(item.source_clause_ids)},
                             payload["domain"]["logical_ir"])
            span = payload["domain"]["source_span"]
            clause = text.encode("utf-8")[span["start_byte"]:span["end_byte"]].decode("utf-8")
            self.assertIn("[id:%s]" % item.requirement_id, clause)
            self.assertEqual(1, sum("[id:" in line for line in clause.splitlines()))
            self.assertIn(span["span_id"], payload["source_clause_refs"])
            self.assertIn(item.requirement_id, payload["source_clause_refs"])
            self.assertNotIn("exact-source-bytes", payload["source_clause_refs"])
            self.assertEqual("G3", payload["required_grade"])
        self.assertEqual(4, len(obligation_ids))

    def test_task_list_requirement_verdicts_reach_g3_from_dual_runtime_evidence(self):
        # H0c: the forecast example no longer reaches G3 (its programs define no
        # function for most requirements); the evidence shape is checked on 02.
        chains = grade_requirements(source("02_task_list"))["chains"]
        self.assertEqual(3, len(chains))
        for chain in chains:
            with self.subTest(requirement=chain["requirement_id"]):
                verdict = chain["verdict"]
                self.assertEqual("pass", verdict["status"], verdict["residual_risk"])
                self.assertEqual(G0_TO_G3, verdict["grade_achieved"]["vector"])
                self.assertEqual(chain["obligation"]["payload"]["obligation_id"], verdict["obligation_id"])
                evidence = {item["runtime"]: item for item in chain["evidence"]}
                self.assertEqual({"hyperon-metta", "python-reference"}, set(evidence))
                plan_cases = [case["case_id"] for case in chain["plan"]["payload"]["examples"]]
                self.assertTrue(plan_cases)
                self.assertTrue(all(case.startswith(chain["requirement_id"] + "/") for case in plan_cases))
                for runtime, item in evidence.items():
                    self.assertEqual(0, item["exit_status"], runtime)
                    self.assertEqual(sorted(plan_cases), [obs["case_id"] for obs in item["observations"]])
                    self.assertTrue(all(obs["matched"] for obs in item["observations"]))
                self.assertEqual(len(evidence), len(verdict["runtime_evidence_refs"]))

    def test_metta_runtime_failure_gives_unknown_with_g2_false(self):
        result = grade_requirements(source("02_task_list"), metta_runner=metta_panic)
        for chain in result["chains"]:
            with self.subTest(requirement=chain["requirement_id"]):
                verdict = chain["verdict"]
                self.assertEqual("unknown", verdict["status"])
                self.assertFalse(verdict["grade_achieved"]["vector"]["G2"])
                self.assertFalse(verdict["grade_achieved"]["vector"]["G3"])
                self.assertIn("hyperon-metta exit -6", verdict["residual_risk"])

    def test_one_wrong_metta_definition_fails_only_its_requirement(self):
        def wrong_reason(program, timeout_seconds=2):
            return run_metta_reference(program.replace('(Rejected "missing-name")', '(Rejected "no-name")'),
                                       timeout_seconds=timeout_seconds)
        chains = by_requirement(grade_requirements(source("02_task_list"), metta_runner=wrong_reason))
        self.assertEqual("fail", chains["TASK-2"]["verdict"]["status"])
        self.assertIn("cross-runtime divergence", chains["TASK-2"]["verdict"]["residual_risk"])
        self.assertTrue(chains["TASK-2"]["verdict"]["grade_achieved"]["vector"]["G2"])
        self.assertFalse(chains["TASK-2"]["verdict"]["grade_achieved"]["vector"]["G3"])
        for requirement in ("TASK-1", "TASK-3"):
            self.assertEqual(G0_TO_G3, chains[requirement]["verdict"]["grade_achieved"]["vector"])

    def test_both_runtimes_agreeing_on_a_wrong_answer_fail_against_the_plan(self):
        def fixed_owner_metta(program, timeout_seconds=2):
            return run_metta_reference(program.replace('(StoredTask $name $owner)))', '(StoredTask $name "alice")))'),
                                       timeout_seconds=timeout_seconds)

        def fixed_owner_python(program, timeout_seconds=2):
            return run_python_reference(program.replace("'owner':owner}", "'owner':'alice'}"),
                                        timeout_seconds=timeout_seconds)
        chains = by_requirement(grade_requirements(source("02_task_list"), metta_runner=fixed_owner_metta,
                                                   python_runner=fixed_owner_python))
        verdict = chains["TASK-3"]["verdict"]
        self.assertEqual("fail", verdict["status"])
        self.assertIn("wrong output against fixture oracle", verdict["residual_risk"])
        self.assertFalse(verdict["grade_achieved"]["vector"]["G3"])
        for requirement in ("TASK-1", "TASK-2"):
            self.assertEqual("pass", chains[requirement]["verdict"]["status"])

    def test_greeting_and_task_list_grade_every_requirement_to_g3(self):
        for name in ("01_greeting", "02_task_list"):
            chains = grade_requirements(source(name))["chains"]
            self.assertEqual(REQUIREMENTS[name], [chain["requirement_id"] for chain in chains])
            for chain in chains:
                with self.subTest(example=name, requirement=chain["requirement_id"]):
                    self.assertEqual("pass", chain["verdict"]["status"], chain["verdict"]["residual_risk"])
                    self.assertEqual(G0_TO_G3, chain["verdict"]["grade_achieved"]["vector"])

    def test_requirement_plan_is_labelled_a_fixture_not_independent(self):
        for chain in self.forecast["chains"]:
            plan = chain["plan"]
            author = plan["payload"]["author_provenance"]
            self.assertEqual("deterministic-plan-fixture", author["backend"])
            self.assertIn("fixture", author["model"])
            self.assertNotIn("independent", author["model"])
            self.assertEqual("fixture-validation-author", plan["provenance"]["operation"])
            self.assertNotIn("independent", chain["plan_review"]["reviewer"])

    def test_metta_observation_parser_accepts_only_one_obs_result_per_line(self):
        self.assertEqual('{"actual": false, "case_id": "a"}\n{"actual": "x", "case_id": "b"}\n{"actual": 42, "case_id": "c"}\n',
                         metta_observation_lines('[(Obs "a" False)]\n[(Obs "b" "x")]\n[(Obs "c" 42)]\n'))
        for bad in ('[True]\n', '[(Obs "a" 1), (Obs "a" 2)]\n', '[]\n', '(Obs "a" 1)\n'):
            with self.subTest(output=bad), self.assertRaises(ValueError):
                metta_observation_lines(bad)

    def test_unreviewed_source_is_refused(self):
        with self.assertRaisesRegex(ValueError, "unsupported or reworded"):
            grade_requirements(source("03_forecast") + "\n")


if __name__ == "__main__":
    unittest.main()
