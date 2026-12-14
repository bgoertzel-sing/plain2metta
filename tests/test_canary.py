"""H0b: the deployment canary checks semantic validation and grades, not keys.

The VM2 canary of 2026-08-18 (experiments/...-vm2-deployment/canary-vm2.sh,
lines 47-56) only checked that keys existed; the saved responses had a MeTTa
panic (exit -6) and semantic_validation.passed=false and still "passed".
"""
import copy
import json
import unittest
from pathlib import Path

from webapp.app import app
from specatom_hs.canary import EXAMPLES, check_response

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "canary"


def saved_vm2(name):
    return json.loads((FIXTURES / f"vm2-20260818-{name}.json").read_text(encoding="utf-8"))


def old_key_only_canary(payload):
    """The jq assertions of canary-vm2.sh lines 48-55, transcribed."""
    projection = payload["evidence_projection"]
    return (sorted(set(payload["ancestry"]["stages"])) == list(range(1, 9))
            and projection["schema"] == "plain2metta-evaluation-evidence/v1"
            and projection["release_metadata"]["stage10"]["release_id"] == "plain2metta-r02-stage10-20260817"
            and sorted(projection["verdicts"][0]["grade_achieved"]["vector"]) == [f"G{i}" for i in range(7)])


class CanaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        client = app.test_client()
        cls.live = {}
        for name in EXAMPLES:
            text = (ROOT / "examples" / "evaluation" / f"{name}.plain").read_text(encoding="utf-8")
            response = client.post("/api/evaluate", json={"text": text})
            assert response.status_code == 200, response.get_json()
            cls.live[name] = response.get_json()

    def test_old_key_only_canary_accepted_the_failing_vm2_responses(self):
        for name in EXAMPLES:
            self.assertTrue(old_key_only_canary(saved_vm2(name)), name)

    def test_canary_rejects_saved_vm2_responses_with_metta_panic(self):
        for name in EXAMPLES:
            with self.subTest(example=name):
                problems = check_response(name, saved_vm2(name))
                text = "\n".join(problems)
                self.assertIn("semantic_validation.passed is False", text)
                self.assertIn("sandbox.metta.exit_code is -6", text)
                for requirement in EXAMPLES[name]["requirements"]:
                    self.assertIn(requirement, text)

    def test_canary_accepts_live_responses_for_all_three_examples(self):
        for name in EXAMPLES:
            with self.subTest(example=name):
                self.assertEqual([], check_response(name, self.live[name]))

    def test_canary_rejects_a_response_whose_keys_are_present_but_grades_differ(self):
        payload = copy.deepcopy(self.live["02_task_list"])
        payload["evidence_projection"]["verdicts"][2]["grade_achieved"]["vector"]["G3"] = False
        payload["evidence_projection"]["verdicts"][2]["status"] = "unknown"
        self.assertTrue(old_key_only_canary(payload))
        problems = check_response("02_task_list", payload)
        self.assertTrue(any("TASK-3" in item and "G3" in item for item in problems), problems)
        self.assertTrue(any("TASK-3" in item and "status" in item for item in problems), problems)

    def test_canary_rejects_forecast_g3_without_program_functions(self):
        # H0c: a forecast requirement claiming G3 (the H0b stub-harness result) is refused.
        payload = copy.deepcopy(self.live["03_forecast"])
        payload["evidence_projection"]["verdicts"][1]["grade_achieved"]["vector"].update(G2=True, G3=True)
        payload["evidence_projection"]["verdicts"][1]["status"] = "pass"
        problems = check_response("03_forecast", payload)
        self.assertTrue(any("FORECAST-2" in item and "G3" in item for item in problems), problems)

    def test_canary_requires_the_consistency_block(self):
        payload = copy.deepcopy(self.live["01_greeting"])
        del payload["consistency"]
        self.assertTrue(any("consistency.agree" in item for item in check_response("01_greeting", payload)))

    def test_canary_rejects_missing_or_extra_requirement_verdicts(self):
        payload = copy.deepcopy(self.live["02_task_list"])
        payload["evidence_projection"]["verdicts"].pop()
        self.assertTrue(any("TASK-3" in item for item in check_response("02_task_list", payload)))

    def test_canary_script_delegates_to_the_checker(self):
        script = (ROOT / "scripts" / "canary.sh").read_text(encoding="utf-8")
        self.assertIn("python3 -m specatom_hs.canary", script)
        self.assertIn("/api/evaluate", script)


if __name__ == "__main__":
    unittest.main()
