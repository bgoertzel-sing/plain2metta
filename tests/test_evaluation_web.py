import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch
from webapp.app import app
from specatom_hs.evaluation import evaluate_plain


class EvaluationWebTests(unittest.TestCase):
    def setUp(self): self.client = app.test_client()
    def test_browser_and_api_smoke(self):
        browser = self.client.get("/")
        self.assertEqual(200, browser.status_code)
        self.assertIn(b'type="file"', browser.data)
        self.assertIn(b'accept=".plain,text/plain"', browser.data)
        self.assertIn(b'id="download"', browser.data)
        self.assertIn(b'id="download-metta"', browser.data)
        self.assertIn(b'id="download-python"', browser.data)
        self.assertIn(b'plain2metta-evaluation-evidence.json', browser.data)
        self.assertIn(b'evaluation.metta', browser.data)
        self.assertIn(b'evaluation.py', browser.data)
        health = self.client.get("/api/health")
        self.assertEqual(200, health.status_code)
        self.assertEqual("ready", health.get_json()["status"])
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()
        response = self.client.post("/api/evaluate", json={"text": source})
        self.assertEqual(200, response.status_code)
        self.assertEqual(0, response.get_json()["sandbox"]["python"]["exit_code"])
        self.assertEqual(0, response.get_json()["sandbox"]["metta"]["exit_code"])
        self.assertTrue(response.get_json()["claim_evidence"]["metta"]["executed"])
        self.assertTrue(response.get_json()["claim_evidence"]["metta"]["runtime_validated"])
        self.assertTrue(response.get_json()["claim_evidence"]["python"]["tested"])
        self.assertTrue(response.get_json()["claim_evidence"]["python"]["runtime_validated"])
        self.assertTrue(response.get_json()["sandbox"]["metta"]["output_matches"])
        self.assertTrue(response.get_json()["sandbox"]["python"]["output_matches"])

    def test_supported_evaluation_returns_stage_1_through_8_ancestry_and_server_grades(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()
        response = self.client.post("/api/evaluate", json={"text": source})
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()

        self.assertEqual(list(range(1, 9)), payload["ancestry"]["stages"])
        nodes = payload["ancestry"]["nodes"]
        self.assertTrue(nodes)
        self.assertEqual(set(range(1, 9)), {node["stage"] for node in nodes})
        for node in nodes:
            self.assertEqual(
                {"stage", "kind", "artifact_id", "content_hash", "state", "upstream"},
                set(node),
            )
            self.assertTrue(node["artifact_id"])
            self.assertTrue(node["content_hash"].startswith("sha256:"))

        self.assertTrue(payload["verdicts"])
        for verdict in payload["verdicts"]:
            self.assertEqual(
                {f"G{index}" for index in range(7)},
                set(verdict["grade_achieved"]["vector"]),
            )
            self.assertTrue(all(isinstance(value, bool) for value in verdict["grade_achieved"]["vector"].values()))
            self.assertTrue(verdict["validation_plan_ref"])
            self.assertTrue(verdict["runtime_evidence_refs"])

        stage10 = payload["release_metadata"]["stage10"]
        self.assertEqual("plain2metta-vertical-acceptance/v1", stage10["schema"])
        self.assertTrue(stage10["content_hash"].startswith("sha256:"))
        self.assertTrue(stage10["release_id"])

    def test_supported_evaluation_builds_exact_approved_stage_1_through_3_slice(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()
        response = self.client.post("/api/evaluate", json={"text": source})
        self.assertEqual(200, response.status_code, response.get_json())
        ancestry = response.get_json()["ancestry"]
        self.assertEqual([1, 2, 3], ancestry["stages"][:3])
        self.assertTrue({1, 2, 3}.issubset({node["stage"] for node in ancestry["nodes"]}))
        self.assertEqual("approved", ancestry["plan_approval"])
        self.assertIn("contract-calculus-interpretation", {node["kind"] for node in ancestry["nodes"]})

    def test_supported_evaluation_runs_approved_stage_4_hypothesis_plan(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()
        response = self.client.post("/api/evaluate", json={"text": source})
        self.assertEqual(200, response.status_code, response.get_json())
        ancestry = response.get_json()["ancestry"]
        self.assertEqual([1, 2, 3, 4], ancestry["stages"][:4])
        stage4 = [node for node in ancestry["nodes"] if node["stage"] == 4]
        self.assertEqual(1, len(stage4))
        self.assertEqual("runtime-evidence", stage4[0]["kind"])
        self.assertEqual("hypothesis-backend", ancestry["stage4_backend"]["name"])
        self.assertEqual("6.138.15", ancestry["stage4_backend"]["version"])
        self.assertTrue(ancestry["stage4_backend"]["observations_passed"])

    def test_supported_evaluation_runs_approved_stage_5_tlc_plan(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()
        response = self.client.post("/api/evaluate", json={"text": source})
        self.assertEqual(200, response.status_code, response.get_json())
        ancestry = response.get_json()["ancestry"]
        self.assertEqual([1, 2, 3, 4, 5], ancestry["stages"][:5])
        stage5 = [node for node in ancestry["nodes"] if node["stage"] == 5]
        self.assertEqual(1, len(stage5))
        self.assertEqual("formal-evidence", stage5[0]["kind"])
        self.assertEqual("tlc-backend", ancestry["stage5_backend"]["name"])
        self.assertEqual("1.7.4", ancestry["stage5_backend"]["version"])
        self.assertTrue(ancestry["stage5_backend"]["invariant_satisfied"])

    def test_supported_evaluation_runs_approved_stage_6_z3_plan(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()
        response = self.client.post("/api/evaluate", json={"text": source})
        self.assertEqual(200, response.status_code, response.get_json())
        ancestry = response.get_json()["ancestry"]
        self.assertEqual([1, 2, 3, 4, 5, 6], ancestry["stages"][:6])
        stage6 = [node for node in ancestry["nodes"] if node["stage"] == 6]
        self.assertEqual(1, len(stage6))
        self.assertEqual("formal-evidence", stage6[0]["kind"])
        self.assertEqual("z3-backend", ancestry["stage6_backend"]["name"])
        self.assertEqual("4.15.3", ancestry["stage6_backend"]["version"])
        self.assertTrue(ancestry["stage6_backend"]["postcondition_proved"])

    def test_supported_evaluation_runs_approved_stage_7_lean_plan(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()
        response = self.client.post("/api/evaluate", json={"text": source})
        self.assertEqual(200, response.status_code, response.get_json())
        ancestry = response.get_json()["ancestry"]
        self.assertEqual([1, 2, 3, 4, 5, 6, 7], ancestry["stages"][:7])
        stage7 = [node for node in ancestry["nodes"] if node["stage"] == 7]
        self.assertEqual(1, len(stage7))
        self.assertEqual("formal-evidence", stage7[0]["kind"])
        self.assertEqual("lean-backend", ancestry["stage7_backend"]["name"])
        self.assertEqual("4.33.0", ancestry["stage7_backend"]["version"])
        self.assertTrue(ancestry["stage7_backend"]["kernel_checked"])

    def test_supported_evaluation_composes_stage_8_verdict(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()
        response = self.client.post("/api/evaluate", json={"text": source})
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        ancestry = payload["ancestry"]
        self.assertEqual(list(range(1, 9)), ancestry["stages"])
        stage8 = [node for node in ancestry["nodes"] if node["stage"] == 8]
        verdict_nodes = {node["artifact_id"]: node for node in stage8 if node["kind"] == "validation-verdict"}
        # One admission verdict (exact source bytes, Stages 4-7) plus one per requirement.
        self.assertEqual(3, len(verdict_nodes))
        admission = payload["admission_verdict"]
        self.assertEqual(verdict_nodes[admission["artifact_id"]]["content_hash"], admission["content_hash"])
        self.assertEqual({f"G{index}" for index in range(7)}, set(admission["grade_achieved"]["vector"]))
        # The admission obligation has no dual-runtime evidence of its own and says so.
        self.assertEqual("unknown", admission["status"])
        self.assertIn("missing dual-runtime evidence", admission["residual_risk"])
        self.assertEqual(["GREET-1", "GREET-2"], [verdict["requirement_id"] for verdict in payload["verdicts"]])
        for verdict in payload["verdicts"]:
            self.assertEqual(verdict_nodes[verdict["artifact_id"]]["content_hash"], verdict["content_hash"])
            self.assertEqual("pass", verdict["status"])
            self.assertEqual({"G0": True, "G1": True, "G2": True, "G3": True, "G4": False, "G5": False, "G6": False},
                             verdict["grade_achieved"]["vector"])

    def test_supported_evaluation_projects_stage_9_server_evidence(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()
        response = self.client.post("/api/evaluate", json={"text": source})
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        projection = payload["evidence_projection"]

        self.assertEqual("plain2metta-evaluation-evidence/v1", projection["schema"])
        self.assertEqual(payload["ancestry"], projection["ancestry"])
        self.assertEqual(payload["verdicts"], projection["verdicts"])
        self.assertEqual("approved", projection["plan_review"]["decision"])
        self.assertEqual(
            {"hypothesis-backend", "tlc-backend", "z3-backend", "lean-backend"},
            {backend["name"] for backend in projection["backends"]},
        )
        self.assertEqual([], projection["counterexamples"])
        self.assertEqual([], projection["assumptions"])
        self.assertEqual([], projection["unresolved_holes"])
        self.assertEqual(payload["admission_verdict"], projection["admission_verdict"])
        self.assertEqual(payload["admission_verdict"]["residual_risk"], projection["residual_risk"])
        self.assertEqual({verdict["requirement_id"]: verdict["residual_risk"] for verdict in payload["verdicts"]},
                         projection["requirement_residual_risk"])

    def test_forecast_returns_four_requirement_verdicts_below_g3_where_programs_lack_functions(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/03_forecast.plain").read_text()
        response = self.client.post("/api/evaluate", json={"text": source})
        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        verdicts = payload["evidence_projection"]["verdicts"]
        self.assertEqual(["FORECAST-1", "FORECAST-2", "FORECAST-3", "FORECAST-4"],
                         [verdict["requirement_id"] for verdict in verdicts])
        self.assertEqual(4, len({verdict["obligation_ref"]["artifact_id"] for verdict in verdicts}))
        # H0c: the forecast programs define eligible-train (MeTTa) and nothing
        # else, so FORECAST-1 has MeTTa evidence only and FORECAST-2..4 none.
        evidence_counts = {"FORECAST-1": 1, "FORECAST-2": 0, "FORECAST-3": 0, "FORECAST-4": 0}
        self.assertFalse(payload["consistency"]["agree"])
        for verdict in verdicts:
            self.assertEqual("unknown", verdict["status"], verdict["residual_risk"])
            self.assertEqual({"G0": True, "G1": True, "G2": False, "G3": False, "G4": False, "G5": False, "G6": False},
                             verdict["grade_achieved"]["vector"])
            self.assertIn("python-reference inapplicable", verdict["residual_risk"])
            self.assertEqual(evidence_counts[verdict["requirement_id"]], len(verdict["runtime_evidence_refs"]))
            span = verdict["source_span"]
            self.assertIn("[id:%s]" % verdict["requirement_id"],
                          source.encode()[span["start_byte"]:span["end_byte"]].decode())

    def test_metta_failure_in_requirement_chain_gives_unknown_with_g2_false(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/02_task_list.plain").read_text()
        panic = {"exit_code": -6, "stdout": "", "stderr": "panicked at lib/src/metta/runner/environment.rs:289:54",
                 "duration_ms": 1, "runtime": "hyperon-cli", "runtime_version": "0.2.10", "runtime_path": "metta",
                 "limits": {"cpu_seconds": 2, "memory_mib": 128, "file_mib": 1, "processes": 1, "timeout_seconds": 2}}
        with patch("specatom_hs.requirement_grading.run_metta_reference", return_value=panic):
            response = self.client.post("/api/evaluate", json={"text": source})
        self.assertEqual(200, response.status_code, response.get_json())
        verdicts = response.get_json()["verdicts"]
        self.assertEqual(3, len(verdicts))
        for verdict in verdicts:
            self.assertEqual("unknown", verdict["status"])
            self.assertIn("hyperon-metta exit -6", verdict["residual_risk"])
            self.assertFalse(verdict["grade_achieved"]["vector"]["G2"])
            self.assertFalse(verdict["grade_achieved"]["vector"]["G3"])

    def test_stage_3_admission_plan_is_labelled_a_fixture_not_independent(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()
        response = self.client.post("/api/evaluate", json={"text": source})
        self.assertEqual(200, response.status_code, response.get_json())
        plan_review = response.get_json()["evidence_projection"]["plan_review"]
        self.assertEqual("approved", plan_review["decision"])
        author = plan_review["author"]
        self.assertEqual("deterministic-plan-fixture", author["backend"])
        self.assertIn("fixture", author["model"])
        self.assertEqual("fixture-validation-author", author["operation"])
        self.assertNotIn("independent", json.dumps(author))
        self.assertNotIn("independent", plan_review["reviewer"])

    def test_source_byte_mutation_is_rejected_before_legacy_or_stage_4_execution(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text() + "\n"
        with patch("webapp.app.evaluate_plain") as legacy, patch(
            "specatom_hs.evaluation_vertical.HypothesisCoordinator.run"
        ) as stage4:
            response = self.client.post("/api/evaluate", json={"text": source})
        self.assertEqual(422, response.status_code)
        self.assertIn("unsupported or reworded", response.get_json()["error"])
        legacy.assert_not_called()
        stage4.assert_not_called()

    def test_missing_plan_approval_fails_atomically_before_backend_execution(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()

        def omit_review(project, review):
            return project

        with patch("specatom_hs.evaluation_vertical.submit_plan_review", side_effect=omit_review), \
             patch("specatom_hs.evaluation_vertical.execute_hypothesis_request") as stage4, \
             patch("specatom_hs.evaluation_vertical.TLCCoordinator.run") as stage5, \
             patch("specatom_hs.evaluation_vertical.SMTCoordinator.run") as stage6, \
             patch("specatom_hs.evaluation_vertical.LeanCoordinator.run") as stage7, \
             patch("webapp.app.evaluate_plain") as legacy:
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(422, response.status_code)
        self.assertEqual({"error"}, set(response.get_json()))
        self.assertIn("approved reviewed plan", response.get_json()["error"].lower())
        stage4.assert_not_called()
        stage5.assert_not_called()
        stage6.assert_not_called()
        stage7.assert_not_called()
        legacy.assert_not_called()

    def test_stage_4_request_hash_mismatch_fails_atomically_before_later_execution(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()

        from specatom_hs.hypothesis_backend import execute_hypothesis_request

        def misattribute_result(request, python_executable):
            result = execute_hypothesis_request(request, python_executable)
            result["request_hash"] = "sha256:" + "0" * 64
            return result

        with patch(
            "specatom_hs.evaluation_vertical.execute_hypothesis_request",
            side_effect=misattribute_result,
        ) as stage4, \
             patch("specatom_hs.evaluation_vertical.TLCCoordinator.run") as stage5, \
             patch("specatom_hs.evaluation_vertical.SMTCoordinator.run") as stage6, \
             patch("specatom_hs.evaluation_vertical.LeanCoordinator.run") as stage7, \
             patch("webapp.app.evaluate_plain") as legacy:
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(422, response.status_code)
        self.assertEqual({"error"}, set(response.get_json()))
        self.assertIn("misattributed", response.get_json()["error"].lower())
        stage4.assert_called_once()
        stage5.assert_not_called()
        stage6.assert_not_called()
        stage7.assert_not_called()
        legacy.assert_not_called()

    def test_stage_4_timeout_fails_atomically_before_later_execution(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()

        with patch(
            "specatom_hs.evaluation_vertical.execute_hypothesis_request",
            side_effect=subprocess.TimeoutExpired(("python", "generated_hypothesis.py"), 3),
        ) as stage4, \
             patch("specatom_hs.evaluation_vertical.TLCCoordinator.run") as stage5, \
             patch("specatom_hs.evaluation_vertical.SMTCoordinator.run") as stage6, \
             patch("specatom_hs.evaluation_vertical.LeanCoordinator.run") as stage7, \
             patch("webapp.app.evaluate_plain") as legacy:
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(422, response.status_code)
        self.assertEqual({"error": "evaluation backend timed out"}, response.get_json())
        stage4.assert_called_once()
        stage5.assert_not_called()
        stage6.assert_not_called()
        stage7.assert_not_called()
        legacy.assert_not_called()

    def test_malformed_stage_4_evidence_fails_atomically_before_later_execution(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()

        from specatom_hs.hypothesis_backend import execute_hypothesis_request

        def add_unknown_field(request, python_executable):
            result = execute_hypothesis_request(request, python_executable)
            result["unreviewed_claim"] = True
            return result

        with patch(
            "specatom_hs.evaluation_vertical.execute_hypothesis_request",
            side_effect=add_unknown_field,
        ) as stage4, \
             patch("specatom_hs.evaluation_vertical.TLCCoordinator.run") as stage5, \
             patch("specatom_hs.evaluation_vertical.SMTCoordinator.run") as stage6, \
             patch("specatom_hs.evaluation_vertical.LeanCoordinator.run") as stage7, \
             patch("webapp.app.evaluate_plain") as legacy:
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(422, response.status_code)
        self.assertEqual({"error"}, set(response.get_json()))
        self.assertIn("unknown or missing fields", response.get_json()["error"].lower())
        stage4.assert_called_once()
        stage5.assert_not_called()
        stage6.assert_not_called()
        stage7.assert_not_called()
        legacy.assert_not_called()

    def test_cross_runtime_disagreement_is_not_promoted_into_vertical_evidence(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()
        mismatched = {
            "exit_code": 0,
            "stdout": '["WRONG"]\n',
            "stderr": "",
            "duration_ms": 1,
            "runtime": "hyperon-cli",
            "runtime_version": "0.2.10",
            "runtime_path": "metta",
            "limits": {},
        }

        with patch("specatom_hs.evaluation.run_metta_reference", return_value=mismatched):
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(200, response.status_code, response.get_json())
        payload = response.get_json()
        self.assertFalse(payload["semantic_validation"]["passed"])
        self.assertFalse(payload["sandbox"]["metta"]["output_matches"])
        admission = payload["admission_verdict"]
        self.assertEqual("unknown", admission["status"])
        self.assertEqual("missing dual-runtime evidence", admission["residual_risk"])
        self.assertFalse(admission["grade_achieved"]["vector"]["G2"])
        self.assertFalse(admission["grade_achieved"]["vector"]["G3"])
        self.assertEqual(payload["verdicts"], payload["evidence_projection"]["verdicts"])
        self.assertEqual(
            4,
            len(admission["runtime_evidence_refs"]),
            "legacy dual-runtime output must not be fabricated into canonical evidence",
        )

    def test_failing_stage_4_property_projects_conservative_counterexample(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()

        from specatom_hs.hypothesis_backend import execute_hypothesis_request

        def fail_property(request, python_executable):
            result = execute_hypothesis_request(request, python_executable)
            counterexample = dict(result["observations"][0])
            counterexample["matched"] = False
            result["observations"] = [counterexample]
            result["minimal_counterexamples"] = [counterexample]
            result["shrinking"] = ["Falsifying example: exact supported bytes"]
            result["exit_status"] = 1
            return result

        with patch(
            "specatom_hs.evaluation_vertical.execute_hypothesis_request",
            side_effect=fail_property,
        ) as stage4:
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(200, response.status_code, response.get_json())
        stage4.assert_called_once()
        payload = response.get_json()
        verdict = payload["admission_verdict"]
        self.assertEqual("fail", verdict["status"])
        self.assertFalse(verdict["grade_achieved"]["vector"]["G4"])
        self.assertIn("property evidence contains a counterexample", verdict["residual_risk"])
        self.assertEqual(1, len(verdict["counterexample_refs"]))
        self.assertEqual(verdict["counterexample_refs"], payload["evidence_projection"]["counterexamples"])

    def test_inapplicable_stage_5_backend_is_explicit_justified_unknown(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()

        with patch(
            "specatom_hs.evaluation_vertical._backend_applicability",
            return_value=(False, "no concurrent or temporal claim in the exact obligation"),
        ), patch("specatom_hs.evaluation_vertical.run_tlc_request") as stage5:
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(200, response.status_code, response.get_json())
        stage5.assert_not_called()
        payload = response.get_json()
        backend = payload["ancestry"]["stage5_backend"]
        self.assertEqual("tlc-backend", backend["name"])
        self.assertFalse(backend["applicable"])
        self.assertEqual("unknown", backend["status"])
        self.assertEqual(
            "no concurrent or temporal claim in the exact obligation",
            backend["justification"],
        )
        self.assertFalse(payload["admission_verdict"]["grade_achieved"]["vector"]["G5"])
        self.assertIn("tla-tlc", payload["admission_verdict"]["residual_risk"])

    def test_failing_stage_5_model_projects_conservative_counterexample(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()

        from specatom_hs.tlc_backend import run_tlc_request

        def fail_model(request, java, jar):
            result = run_tlc_request(request, java, jar)
            observation = dict(result["results"][0])
            observation["exit_status"] = 12
            observation["invariant_satisfied"] = False
            observation["counterexample_trace"] = [
                {"index": 1, "values": {"admitted": "FALSE"}},
            ]
            result["results"] = [observation]
            return result

        with patch(
            "specatom_hs.evaluation_vertical.run_tlc_request",
            side_effect=fail_model,
        ) as stage5:
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(200, response.status_code, response.get_json())
        stage5.assert_called_once()
        payload = response.get_json()
        backend = payload["ancestry"]["stage5_backend"]
        self.assertEqual("fail", backend["status"])
        self.assertFalse(backend["invariant_satisfied"])
        verdict = payload["admission_verdict"]
        self.assertEqual("fail", verdict["status"])
        self.assertFalse(verdict["grade_achieved"]["vector"]["G5"])
        self.assertIn("tla-tlc", verdict["residual_risk"])
        self.assertEqual(1, len(verdict["counterexample_refs"]))
        self.assertEqual(verdict["counterexample_refs"], payload["evidence_projection"]["counterexamples"])

    def test_failing_stage_7_proof_fails_atomically_before_legacy_evaluation(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()

        from specatom_hs.lean_backend import run_lean_request

        def fail_proof(request, package, lean, lake):
            result = run_lean_request(request, package, lean, lake)
            result["exit_status"] = 1
            result["kernel_checked"] = False
            result["stderr"] = "error: exact approved theorem was rejected\n"
            return result

        with patch(
            "specatom_hs.evaluation_vertical.run_lean_request",
            side_effect=fail_proof,
        ) as stage7, patch("webapp.app.evaluate_plain") as legacy:
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(422, response.status_code)
        self.assertEqual({"error"}, set(response.get_json()))
        self.assertIn("lean kernel check failed", response.get_json()["error"].lower())
        stage7.assert_called_once()
        legacy.assert_not_called()

    def test_source_mutation_after_plan_approval_invalidates_downstream_atomically(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()

        from specatom_hs.projects import replace_source
        from specatom_hs.validation_plan import submit_plan_review

        def mutate_after_approval(project, review):
            approved = submit_plan_review(project, review)
            return replace_source(approved, source + "\n")

        with patch(
            "specatom_hs.evaluation_vertical.submit_plan_review",
            side_effect=mutate_after_approval,
        ), patch("specatom_hs.evaluation_vertical.execute_hypothesis_request") as stage4, \
             patch("specatom_hs.evaluation_vertical.TLCCoordinator.run") as stage5, \
             patch("specatom_hs.evaluation_vertical.SMTCoordinator.run") as stage6, \
             patch("specatom_hs.evaluation_vertical.LeanCoordinator.run") as stage7, \
             patch("webapp.app.evaluate_plain") as legacy:
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(422, response.status_code)
        self.assertEqual({"error"}, set(response.get_json()))
        self.assertIn("requires an approved reviewed plan", response.get_json()["error"].lower())
        stage4.assert_not_called()
        stage5.assert_not_called()
        stage6.assert_not_called()
        stage7.assert_not_called()
        legacy.assert_not_called()

    def test_plan_approval_revocation_invalidates_downstream_atomically(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()

        from specatom_hs.projects import ApprovalDecision, ArtifactKind, decide
        from specatom_hs.validation_plan import submit_plan_review

        def revoke_after_approval(project, review):
            approved = submit_plan_review(project, review)
            plan = approved.current(ArtifactKind.VALIDATION_PLAN)
            return decide(
                approved,
                plan.ref,
                ApprovalDecision.CHANGES_REQUESTED,
                reviewer="independent-reviewer",
                rationale="approval revoked for regression test",
            )

        with patch(
            "specatom_hs.evaluation_vertical.submit_plan_review",
            side_effect=revoke_after_approval,
        ), patch("specatom_hs.evaluation_vertical.execute_hypothesis_request") as stage4, \
             patch("specatom_hs.evaluation_vertical.TLCCoordinator.run") as stage5, \
             patch("specatom_hs.evaluation_vertical.SMTCoordinator.run") as stage6, \
             patch("specatom_hs.evaluation_vertical.LeanCoordinator.run") as stage7, \
             patch("webapp.app.evaluate_plain") as legacy:
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(422, response.status_code)
        self.assertEqual({"error"}, set(response.get_json()))
        self.assertIn("requires an approved reviewed plan", response.get_json()["error"].lower())
        stage4.assert_not_called()
        stage5.assert_not_called()
        stage6.assert_not_called()
        stage7.assert_not_called()
        legacy.assert_not_called()

    def test_plan_byte_change_after_review_invalidates_downstream_atomically(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()

        from specatom_hs.projects import ArtifactKind, add_semantic_artifact
        from specatom_hs.semantic_artifacts import build_semantic_artifact
        from specatom_hs.validation_plan import submit_plan_review

        def change_plan_after_review(project, review):
            approved = submit_plan_review(project, review)
            plan = approved.current(ArtifactKind.VALIDATION_PLAN)
            document = json.loads(plan.content)
            payload = document["payload"]
            payload["coverage_claims"] = [*payload["coverage_claims"], "unreviewed-plan-byte-change"]
            reviewed = approved.current(ArtifactKind.REVIEWED_ELABORATED_SPEC)
            contract = approved.current(ArtifactKind.SEMANTIC_CONTRACT)
            obligation = approved.current(ArtifactKind.VALIDATION_OBLIGATION)
            changed = build_semantic_artifact(
                "ValidationPlan",
                reviewed.ref,
                [contract.ref, obligation.ref, plan.ref],
                {
                    "producer": "regression-test",
                    "version": "1",
                    "operation": "unreviewed-plan-byte-change",
                    "timestamp": "2026-08-18T04:53:00Z",
                    "input_hashes": [
                        reviewed.content_hash,
                        contract.content_hash,
                        obligation.content_hash,
                        plan.content_hash,
                    ],
                },
                payload,
            )
            return add_semantic_artifact(approved, changed)

        with patch(
            "specatom_hs.evaluation_vertical.submit_plan_review",
            side_effect=change_plan_after_review,
        ), patch("specatom_hs.evaluation_vertical.execute_hypothesis_request") as stage4, \
             patch("specatom_hs.evaluation_vertical.TLCCoordinator.run") as stage5, \
             patch("specatom_hs.evaluation_vertical.SMTCoordinator.run") as stage6, \
             patch("specatom_hs.evaluation_vertical.LeanCoordinator.run") as stage7, \
             patch("webapp.app.evaluate_plain") as legacy:
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(422, response.status_code)
        self.assertEqual({"error"}, set(response.get_json()))
        self.assertIn("requires an approved reviewed plan", response.get_json()["error"].lower())
        stage4.assert_not_called()
        stage5.assert_not_called()
        stage6.assert_not_called()
        stage7.assert_not_called()
        legacy.assert_not_called()

    def test_contract_byte_change_after_plan_approval_invalidates_downstream_atomically(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()

        from specatom_hs.projects import ArtifactKind, add_semantic_artifact
        from specatom_hs.semantic_artifacts import build_semantic_artifact
        from specatom_hs.validation_plan import submit_plan_review

        def change_contract_after_approval(project, review):
            approved = submit_plan_review(project, review)
            contract = approved.current(ArtifactKind.SEMANTIC_CONTRACT)
            document = json.loads(contract.content)
            payload = document["payload"]
            payload["name"] = "UnreviewedContractByteChange"
            reviewed = approved.current(ArtifactKind.REVIEWED_ELABORATED_SPEC)
            changed = build_semantic_artifact(
                "SemanticContract",
                reviewed.ref,
                [contract.ref],
                {
                    "producer": "regression-test",
                    "version": "1",
                    "operation": "unreviewed-contract-byte-change",
                    "timestamp": "2026-08-18T05:23:00Z",
                    "input_hashes": [reviewed.content_hash, contract.content_hash],
                },
                payload,
            )
            return add_semantic_artifact(approved, changed)

        with patch(
            "specatom_hs.evaluation_vertical.submit_plan_review",
            side_effect=change_contract_after_approval,
        ), patch("specatom_hs.evaluation_vertical.execute_hypothesis_request") as stage4, \
             patch("specatom_hs.evaluation_vertical.TLCCoordinator.run") as stage5, \
             patch("specatom_hs.evaluation_vertical.SMTCoordinator.run") as stage6, \
             patch("specatom_hs.evaluation_vertical.LeanCoordinator.run") as stage7, \
             patch("webapp.app.evaluate_plain") as legacy:
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(422, response.status_code)
        self.assertEqual({"error"}, set(response.get_json()))
        self.assertIn("requires an approved reviewed plan", response.get_json()["error"].lower())
        stage4.assert_not_called()
        stage5.assert_not_called()
        stage6.assert_not_called()
        stage7.assert_not_called()
        legacy.assert_not_called()

    def test_immutable_review_change_after_plan_approval_invalidates_downstream_atomically(self):
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()

        from specatom_hs.projects import ArtifactKind, add_validation_plan_review
        from specatom_hs.validation_plan import submit_plan_review

        def change_review_after_approval(project, review):
            approved = submit_plan_review(project, review)
            plan = approved.current(ArtifactKind.VALIDATION_PLAN)
            current_review = approved.current(ArtifactKind.VALIDATION_PLAN_REVIEW)
            record = json.loads(current_review.content)
            record["rationale"] = "unapproved immutable review replacement"
            content = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            return add_validation_plan_review(approved, content, plan.ref)

        with patch(
            "specatom_hs.evaluation_vertical.submit_plan_review",
            side_effect=change_review_after_approval,
        ), patch("specatom_hs.evaluation_vertical.execute_hypothesis_request") as stage4, \
             patch("specatom_hs.evaluation_vertical.TLCCoordinator.run") as stage5, \
             patch("specatom_hs.evaluation_vertical.SMTCoordinator.run") as stage6, \
             patch("specatom_hs.evaluation_vertical.LeanCoordinator.run") as stage7, \
             patch("webapp.app.evaluate_plain") as legacy:
            response = self.client.post("/api/evaluate", json={"text": source})

        self.assertEqual(422, response.status_code)
        self.assertEqual({"error"}, set(response.get_json()))
        self.assertIn("approval does not match immutable review", response.get_json()["error"].lower())
        stage4.assert_not_called()
        stage5.assert_not_called()
        stage6.assert_not_called()
        stage7.assert_not_called()
        legacy.assert_not_called()

    def test_api_schema_fails_closed(self):
        self.assertEqual(400, self.client.post("/api/evaluate", json={"text":"x", "extra":1}).status_code)
        self.assertEqual(400, self.client.post("/api/evaluate", json={"text": 3}).status_code)

    def test_api_spec_size_fails_closed(self):
        response = self.client.post("/api/evaluate", json={"text": "x" * 128_001})
        self.assertEqual(413, response.status_code)
        self.assertIn("128 KiB", response.get_json()["error"])

    def test_metta_expected_output_mismatch_fails_validation(self):
        mismatched = {"exit_code": 0, "stdout": '["WRONG"]\n', "stderr": "", "duration_ms": 1,
                      "runtime": "hyperon-cli", "runtime_version": "0.2.10",
                      "runtime_path": "metta", "limits": {}}
        with patch("specatom_hs.evaluation.run_metta_reference", return_value=mismatched):
            source = (Path(__file__).resolve().parents[1] / "examples/evaluation/01_greeting.plain").read_text()
            result = evaluate_plain(source)
        self.assertTrue(result["claim_evidence"]["metta"]["executed"])
        self.assertFalse(result["claim_evidence"]["metta"]["tested"])
        self.assertFalse(result["claim_evidence"]["metta"]["runtime_validated"])
        self.assertFalse(result["sandbox"]["metta"]["output_matches"])
        self.assertFalse(result["semantic_validation"]["passed"])

    def test_python_exit_zero_output_mismatch_fails_validation(self):
        mismatched = {"exit_code": 0, "stdout": "plausible-but-wrong\n", "stderr": "", "duration_ms": 1,
                      "limits": {}}
        source = (Path(__file__).resolve().parents[1] / "examples/evaluation/02_task_list.plain").read_text()
        with patch("specatom_hs.evaluation.run_python_reference", return_value=mismatched):
            result = evaluate_plain(source)
        self.assertTrue(result["claim_evidence"]["python"]["executed"])
        self.assertFalse(result["claim_evidence"]["python"]["expected_output_tested"])
        self.assertFalse(result["claim_evidence"]["python"]["semantically_validated"])
        self.assertFalse(result["semantic_validation"]["passed"])

    def test_examples_are_all_accepted_without_invented_requirement_ids(self):
        examples = self.client.get("/api/examples").get_json()
        self.assertGreaterEqual(len(examples), 3)
        for name, source in examples.items():
            with self.subTest(name=name):
                response = self.client.post("/api/evaluate", json={"text": source})
                self.assertEqual(200, response.status_code, response.get_json())
                requirement_ids = [item["requirement_id"] for item in response.get_json()["logical_ir"]["obligations"]]
                self.assertTrue(requirement_ids)
                self.assertTrue(all(f"[id:{item}]" in source for item in requirement_ids))
