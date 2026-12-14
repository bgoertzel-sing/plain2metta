"""H0a review follow-ups: Lean warm-up limit, structured toolchain errors, missing z3."""
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from specatom_hs import toolchain
from specatom_hs.smt_backend import run_smt_request
from specatom_hs.toolchain import ToolchainError
from webapp.app import app

ROOT = Path(__file__).resolve().parents[1]
COLD_LEAN_BUILD_SECONDS = 17  # measured cold build of the kernel package on pop-os (H0a review)
# What the bound has to catch (H0c): a limit too short to survive a cold build
# (under 3x the measured build), and a limit so long that a hung build stalls
# the gate for minutes (over 6x; the pre-H0a value was 900 s).
MIN_FACTOR, MAX_FACTOR = 3, 6


def warmup_limit_ok(limit):
    return MIN_FACTOR * COLD_LEAN_BUILD_SECONDS <= limit <= MAX_FACTOR * COLD_LEAN_BUILD_SECONDS


class ToolchainFollowupTests(unittest.TestCase):
    def test_lean_warmup_limit_is_a_cold_build_with_margin(self):
        manifest = json.loads((ROOT / "toolchain" / "manifest.json").read_text(encoding="utf-8"))
        limit = manifest["lean_warmup_timeout_seconds"]
        self.assertTrue(warmup_limit_ok(limit), limit)

    def test_lean_warmup_bound_rejects_what_it_should_catch(self):
        # The bound is not the chosen value: it rejects the old 900 s limit, the
        # H0b 180 s limit (over 10x the build), and anything under 3x the build.
        for bad in (900, 180, 3 * COLD_LEAN_BUILD_SECONDS - 1, COLD_LEAN_BUILD_SECONDS):
            self.assertFalse(warmup_limit_ok(bad), bad)
        for good in (3 * COLD_LEAN_BUILD_SECONDS, 90, 6 * COLD_LEAN_BUILD_SECONDS):
            self.assertTrue(warmup_limit_ok(good), good)

    def test_missing_z3_reports_the_missing_tool_not_a_directory_error(self):
        for path in ("", "/nonexistent/z3", str(ROOT)):
            with self.subTest(path=path), self.assertRaises(ToolchainError) as raised:
                run_smt_request({}, path)
            self.assertIn("tool z3", str(raised.exception))
            self.assertNotIn("Is a directory", str(raised.exception))
            self.assertEqual("z3", raised.exception.tool)

    def test_toolchain_tool_error_names_the_tool(self):
        with patch.dict(os.environ, {"PLAIN2METTA_TOOL_Z3": "/nonexistent/z3"}):
            with self.assertRaises(ToolchainError) as raised:
                toolchain.tool("z3")
        self.assertEqual("z3", raised.exception.tool)

    def test_toolchain_error_in_evaluate_is_a_structured_422(self):
        text = (ROOT / "examples" / "evaluation" / "01_greeting.plain").read_text(encoding="utf-8")
        error = ToolchainError("tool z3: configured path does not exist: /nonexistent/z3", tool="z3")
        with patch("webapp.app.build_stage_1_through_8", side_effect=error):
            response = app.test_client().post("/api/evaluate", json={"text": text})
        self.assertEqual(422, response.status_code)
        self.assertEqual({"error": "tool z3: configured path does not exist: /nonexistent/z3",
                          "error_kind": "toolchain", "tool": "z3"}, response.get_json())

    def test_unavailable_metta_runtime_is_a_toolchain_error(self):
        from specatom_hs import evaluation_sandbox
        with patch.object(evaluation_sandbox, "METTA_RUNTIME", "metta-not-installed-h0b"):
            with self.assertRaises(ToolchainError) as raised:
                evaluation_sandbox.run_metta_reference("!(+ 1 1)")
        self.assertEqual("metta", raised.exception.tool)


if __name__ == "__main__":
    unittest.main()
