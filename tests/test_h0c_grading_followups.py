"""H0c: close the H0b review findings.

1. A MeTTa program that fails while exiting 0 (an (Error ...) atom, no output,
   a missing case, several results) gives an unknown verdict with G2 false and
   a residual risk naming the failure -- also through /api/evaluate.
2. Plan-fixture oracles are labelled as fixtures on every observation.
3. When the legacy semantic_validation.passed and the requirement verdicts
   disagree, the response says so and no requirement is reported past G2.
4. Requirement checks call only functions the reviewed profile programs define;
   a requirement with no program function cannot reach G3.
"""
import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from specatom_hs import evaluation, requirement_grading
from specatom_hs.evaluation_sandbox import run_metta_reference, run_python_reference
from specatom_hs.requirement_grading import grade_requirements, load_requirement_checks
from specatom_hs.verdict_composition import normalize_observation
from webapp.app import app

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "evaluation"
G0_TO_G3 = {"G0": True, "G1": True, "G2": True, "G3": True, "G4": False, "G5": False, "G6": False}
G0_G1 = {"G0": True, "G1": True, "G2": False, "G3": False, "G4": False, "G5": False, "G6": False}
MAKE_GREETING = "(= (make-greeting $text $trace) (Greeting $text $trace))"
REVIEWER_PROBE = '[(Error (< 10 "x") (BadType))]\n'


def source(name):
    return (EXAMPLES / f"{name}.plain").read_text(encoding="utf-8")


def stub_metta(stdout):
    def run(program, timeout_seconds=2):
        return {"exit_code": 0, "stdout": stdout, "stderr": "", "duration_ms": 1, "runtime": "hyperon-cli",
                "runtime_version": "0.2.10", "runtime_path": "metta",
                "limits": {"cpu_seconds": 2, "memory_mib": 128, "file_mib": 1, "processes": 1,
                           "timeout_seconds": timeout_seconds}}
    return run


def chains_of(result):
    return {chain["requirement_id"]: chain for chain in result["chains"]}


class MettaFailureWithExitZeroTests(unittest.TestCase):
    def assert_unknown_naming(self, result, needle):
        for chain in result["chains"]:
            with self.subTest(requirement=chain["requirement_id"]):
                verdict = chain["verdict"]
                self.assertEqual("unknown", verdict["status"], verdict["residual_risk"])
                self.assertFalse(verdict["grade_achieved"]["vector"]["G2"])
                self.assertFalse(verdict["grade_achieved"]["vector"]["G3"])
                self.assertIn("hyperon-metta", verdict["residual_risk"])
                self.assertIn(needle, verdict["residual_risk"])
                metta = [item for item in chain["evidence"] if item["runtime"] == "hyperon-metta"]
                self.assertEqual(1, len(metta))
                self.assertEqual(0, metta[0]["exit_status"])
                self.assertIn(needle, metta[0]["runtime_failure"])

    def test_reviewer_probe_error_atom_is_unknown_with_g2_false(self):
        self.assert_unknown_naming(grade_requirements(source("01_greeting"), metta_runner=stub_metta(REVIEWER_PROBE)),
                                   '(Error (< 10 "x") (BadType))')

    def test_real_hyperon_type_error_is_unknown_with_g2_false(self):
        def type_error(program, timeout_seconds=2):
            return run_metta_reference(program.replace(MAKE_GREETING, "(= (make-greeting $text $trace) (Greeting (< $text 1) $trace))"),
                                       timeout_seconds=timeout_seconds)
        self.assert_unknown_naming(grade_requirements(source("01_greeting"), metta_runner=type_error), "(Error (<")

    def test_empty_stdout_is_unknown_with_g2_false(self):
        self.assert_unknown_naming(grade_requirements(source("02_task_list"), metta_runner=stub_metta("")),
                                   "no (Obs case value) results")

    def test_missing_case_is_unknown_with_g2_false(self):
        def drop_last(program, timeout_seconds=2):
            kept = [line for line in program.splitlines(keepends=True) if line.startswith("!(Obs ")][:-1]
            return run_metta_reference(program.split("!(Obs ")[0] + "".join(kept), timeout_seconds=timeout_seconds)
        self.assert_unknown_naming(grade_requirements(source("02_task_list"), metta_runner=drop_last),
                                   "omitted plan case")

    def test_several_results_for_one_case_is_unknown_with_g2_false(self):
        self.assert_unknown_naming(grade_requirements(source("01_greeting"),
                                                      metta_runner=stub_metta('[(Obs "x" 1), (Obs "x" 2)]\n')),
                                   "not exactly one (Obs case value) result")

    def test_api_evaluate_returns_grade_vectors_for_a_metta_error(self):
        with patch.object(requirement_grading, "run_metta_reference", stub_metta(REVIEWER_PROBE)):
            response = app.test_client().post("/api/evaluate", json={"text": source("01_greeting")})
        self.assertEqual(200, response.status_code, response.get_json())
        verdicts = response.get_json()["evidence_projection"]["verdicts"]
        self.assertEqual(["GREET-1", "GREET-2"], [item["requirement_id"] for item in verdicts])
        for verdict in verdicts:
            self.assertEqual("unknown", verdict["status"])
            self.assertEqual(G0_G1, verdict["grade_achieved"]["vector"])
            self.assertIn("(Error (< 10", verdict["residual_risk"])


class FixtureOracleLabelTests(unittest.TestCase):
    def test_observations_carry_the_fixture_role_of_the_plan(self):
        result = grade_requirements(source("01_greeting"))
        for chain in result["chains"]:
            self.assertEqual("fixture-validation-author", chain["plan"]["provenance"]["operation"])
            for evidence in chain["evidence"]:
                for observation in evidence["observations"]:
                    self.assertEqual("fixture-validation-author", observation["oracle_role"])

    def test_wrong_output_reason_names_the_fixture_oracle_not_an_independent_one(self):
        def wrong_trace(program, timeout_seconds=2):
            return run_python_reference(program.replace("'trace': trace", "'trace': text"), timeout_seconds=timeout_seconds)

        def wrong_trace_metta(program, timeout_seconds=2):
            return run_metta_reference(program.replace(MAKE_GREETING, "(= (make-greeting $text $trace) (Greeting $text $text))"),
                                       timeout_seconds=timeout_seconds)
        verdict = chains_of(grade_requirements(source("01_greeting"), metta_runner=wrong_trace_metta,
                                               python_runner=wrong_trace))["GREET-2"]["verdict"]
        self.assertEqual("fail", verdict["status"])
        self.assertIn("fixture oracle", verdict["residual_risk"])
        self.assertNotIn("independent", verdict["residual_risk"])

    def test_normalize_observation_accepts_both_plan_roles_and_nothing_else(self):
        base = {"case_id": "c", "actual": 1, "expected": 1, "matched": True, "oracle_id": "plan:c"}
        for role in ("fixture-validation-author", "independent-validation-author"):
            self.assertEqual(role, normalize_observation(dict(base, oracle_role=role))["oracle_role"])
        with self.assertRaisesRegex(ValueError, "oracle role"):
            normalize_observation(dict(base, oracle_role="implementation"))


class LegacyRequirementConsistencyTests(unittest.TestCase):
    def test_agreement_is_reported_and_leaves_vectors_alone(self):
        payload = app.test_client().post("/api/evaluate", json={"text": source("01_greeting")}).get_json()
        self.assertEqual(True, payload["semantic_validation"]["passed"])
        self.assertTrue(payload["consistency"]["agree"])
        for verdict in payload["evidence_projection"]["verdicts"]:
            self.assertEqual(G0_TO_G3, verdict["grade_achieved"]["vector"])

    def test_disagreement_is_reported_and_no_requirement_passes_g2(self):
        real = evaluation.run_metta_reference

        def legacy_wrong(program, timeout_seconds=2):
            result = dict(real(program, timeout_seconds=timeout_seconds))
            result["stdout"] = result["stdout"].replace("hello", "HELLO")
            return result
        with patch.object(evaluation, "run_metta_reference", legacy_wrong):
            payload = app.test_client().post("/api/evaluate", json={"text": source("01_greeting")}).get_json()
        self.assertFalse(payload["semantic_validation"]["passed"])
        consistency = payload["consistency"]
        self.assertFalse(consistency["agree"])
        self.assertIn("disagree", consistency["note"])
        for key in ("verdicts",):
            self.assertEqual(payload[key], payload["evidence_projection"][key])
        for verdict in payload["evidence_projection"]["verdicts"]:
            with self.subTest(requirement=verdict["requirement_id"]):
                vector = verdict["grade_achieved"]["vector"]
                self.assertFalse(any(vector[g] for g in ("G3", "G4", "G5", "G6")))
                self.assertNotEqual("pass", verdict["status"])
                self.assertTrue(verdict["composed_grade_achieved"]["vector"]["G3"])
                self.assertIn("legacy", verdict["residual_risk"])
                self.assertIn(verdict["requirement_id"], consistency["capped_requirements"])


class ProgramFunctionTests(unittest.TestCase):
    def test_every_harness_call_invokes_a_function_the_profile_program_defines(self):
        checks = load_requirement_checks()
        for name, profile in checks["profiles"].items():
            harness = profile["harness"]
            self.assertEqual({"metta_observers", "calls"}, set(harness), name)
            called = requirement_grading.harness_program_functions(name)
            for case_id, call in harness["calls"].items():
                for runtime in ("metta", "python"):
                    with self.subTest(profile=name, case=case_id, runtime=runtime):
                        if call[runtime] is None:
                            self.assertEqual(set(), called[case_id][runtime])
                        else:
                            self.assertTrue(called[case_id][runtime])

    def test_a_harness_that_defines_behaviour_is_refused(self):
        checks = copy.deepcopy(load_requirement_checks())
        forecast = checks["profiles"]["forecast-split-horizon-baseline-v1"]["harness"]
        forecast["metta_observers"] += "(= (forecasts-for $horizon) (Cons (Forecast 42 $horizon) Nil))\n"
        with self.assertRaisesRegex(ValueError, "observer"):
            requirement_grading.validate_requirement_checks(checks)
        checks = copy.deepcopy(load_requirement_checks())
        calls = checks["profiles"]["forecast-split-horizon-baseline-v1"]["harness"]["calls"]
        for case_id, args in (("earlier-observation-eligible", "10, 20"), ("future-observation-excluded", "30, 20"),
                              ("window-start-excluded", "20, 20")):
            calls["FORECAST-1/" + case_id]["python"] = "eligible_train(%s)" % args
        with self.assertRaisesRegex(ValueError, "not defined by the reviewed profile"):
            requirement_grading.validate_requirement_checks(checks)

    def test_forecast_vectors_are_below_g3_where_the_program_defines_no_function(self):
        chains = chains_of(grade_requirements(source("03_forecast")))
        one = chains["FORECAST-1"]["verdict"]
        self.assertEqual("unknown", one["status"])
        self.assertEqual(G0_G1, one["grade_achieved"]["vector"])
        self.assertIn("python-reference inapplicable", one["residual_risk"])
        metta = [item for item in chains["FORECAST-1"]["evidence"] if item["runtime"] == "hyperon-metta"]
        self.assertEqual(1, len(metta))
        self.assertTrue(all(obs["matched"] for obs in metta[0]["observations"]))
        for requirement in ("FORECAST-2", "FORECAST-3", "FORECAST-4"):
            with self.subTest(requirement=requirement):
                verdict = chains[requirement]["verdict"]
                self.assertEqual("unknown", verdict["status"])
                self.assertEqual(G0_G1, verdict["grade_achieved"]["vector"])
                self.assertEqual([], chains[requirement]["evidence"])
                self.assertIn("hyperon-metta inapplicable", verdict["residual_risk"])
                self.assertIn("python-reference inapplicable", verdict["residual_risk"])

    def test_greeting_and_task_list_reach_g3_through_program_functions_only(self):
        for name in ("01_greeting", "02_task_list"):
            for chain in grade_requirements(source(name))["chains"]:
                with self.subTest(example=name, requirement=chain["requirement_id"]):
                    self.assertEqual(G0_TO_G3, chain["verdict"]["grade_achieved"]["vector"])
                    self.assertNotIn("H0b requirement harness", json.dumps(chain["evidence"]))


if __name__ == "__main__":
    unittest.main()
