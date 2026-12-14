"""Provider-free integrity checks for the I1 starter corpus (benchmarks/i1).

Checks that the committed documents are byte-identical to the hashes pinned in
benchmarks/i1/manifest.json and that nothing under benchmarks/i1/ uses the
vocabulary of the sealed answer key.
"""

import hashlib
import json
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
I1_DIR = REPO_ROOT / "benchmarks" / "i1"
MANIFEST_PATH = I1_DIR / "manifest.json"

FORBIDDEN_TERMS = ("planted", "planting", "gold reading", "disposition")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
REQUIREMENT_RE = re.compile(r"^[0-9]+\. ", re.MULTILINE)


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_manifest():
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


class I1CorpusManifestTest(unittest.TestCase):
    def setUp(self):
        self.manifest = _load_manifest()

    def test_manifest_shape(self):
        self.assertEqual(self.manifest["version"], "i1-starter-v2")
        ids = [d["id"] for d in self.manifest["documents"]]
        self.assertEqual(ids, ["D1", "D2", "D3", "D4", "D5"])
        for doc in self.manifest["documents"]:
            self.assertEqual(
                set(doc), {"id", "title", "path", "sha256", "requirement_count"}
            )
            self.assertRegex(doc["sha256"], SHA256_RE)

    def test_sealed_gold_reference(self):
        gold = self.manifest["sealed_gold"]
        self.assertEqual(gold["id"], "i1-gold-v2")
        self.assertEqual(
            gold["sha256"],
            "55e66debe4b37420f51495c68f4eb385a24d5d17647cae9f2917738ba8b32258",
        )
        self.assertEqual(gold["location"], "sealed, outside the repository")

    def test_document_hashes_match_committed_files(self):
        for doc in self.manifest["documents"]:
            path = REPO_ROOT / doc["path"]
            with self.subTest(doc=doc["id"]):
                self.assertTrue(path.is_file(), path)
                self.assertEqual(_sha256(path), doc["sha256"])

    def test_titles_and_requirement_counts(self):
        for doc in self.manifest["documents"]:
            text = (REPO_ROOT / doc["path"]).read_text(encoding="utf-8")
            with self.subTest(doc=doc["id"]):
                self.assertEqual(text.splitlines()[0], "**%s**" % doc["title"])
                self.assertEqual(
                    len(REQUIREMENT_RE.findall(text)), doc["requirement_count"]
                )

    def test_corpus_has_no_unlisted_files(self):
        listed = {(REPO_ROOT / d["path"]).resolve() for d in self.manifest["documents"]}
        present = {p.resolve() for p in (I1_DIR / "corpus").iterdir()}
        self.assertEqual(present, listed)

    def test_no_sealed_key_vocabulary_under_benchmarks_i1(self):
        files = [p for p in I1_DIR.rglob("*") if p.is_file()]
        self.assertTrue(files)
        for path in files:
            text = path.read_bytes().decode("utf-8", errors="replace").lower()
            for term in FORBIDDEN_TERMS:
                with self.subTest(file=str(path.relative_to(REPO_ROOT)), term=term):
                    self.assertNotIn(term, text)


if __name__ == "__main__":
    unittest.main()
