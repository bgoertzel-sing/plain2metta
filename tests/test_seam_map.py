"""H0b: the seam map's file:line references must point at their anchors."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEAM_MAP = ROOT / "docs" / "design" / "h0" / "seam-map.md"
REFERENCE = re.compile(r"`([\w./-]+):(\d+)` \(anchor: `([^`]+)`\)")
SEAMS = ("_supported_sources", "evaluation_profiles.json", "semantic_artifacts", "verdict_composition",
         "validation_plan", "Stage 9 projection", "interpretation_trace")


class SeamMapTests(unittest.TestCase):
    def test_every_seam_is_present_with_file_line_references(self):
        text = SEAM_MAP.read_text(encoding="utf-8")
        sections = re.split(r"^## ", text, flags=re.M)
        for seam in SEAMS:
            matching = [section for section in sections if section.splitlines()[0].find(seam) >= 0]
            self.assertEqual(1, len(matching), seam)
            self.assertTrue(REFERENCE.search(matching[0]), seam)

    def test_every_reference_points_at_its_anchor(self):
        references = REFERENCE.findall(SEAM_MAP.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(references), 30)
        for path, line, anchor in references:
            with self.subTest(reference=f"{path}:{line}"):
                lines = (ROOT / path).read_text(encoding="utf-8").splitlines()
                self.assertLessEqual(int(line), len(lines))
                self.assertIn(anchor, lines[int(line) - 1])


if __name__ == "__main__":
    unittest.main()
