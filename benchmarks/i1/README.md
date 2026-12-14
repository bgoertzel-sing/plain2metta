# I1 starter corpus

I1 is the interpretation benchmark described in Appendix B.2 of the plain2metta
H0/H1 plan (goal 2026-12-13-plain2metta-h0-h1). Each document is a short,
numbered plain-English requirements specification into which an isolated
author deliberately placed ambiguities. An I1 run gives these documents to the
Interpreter (and Skeptic) and scores what they notice, ask and decide against
a sealed answer key held outside this repository.

## Contents

- `corpus/D1.md` … `corpus/D5.md`: the five starter documents, committed
  byte-identical to the reviewed versions.
- `manifest.json`: corpus version `i1-starter-v2`; for each document its id,
  title, path, sha256 and requirement count; and the reference to the sealed
  answer key (`i1-gold-v2`, by sha256 only).

The corpus has 5 documents; B.2 asks for 20-30 eventually. Later documents get
a new manifest version.

## The sealing rule

The answer key for these documents is sealed. It is never committed to this
repository, in any branch, fixture, cache, comment or test, and it must never
be visible to Interpreter or Skeptic prompts, caches or retrieval (B.2).
The repository holds only its id and sha256 (`manifest.json`, `sealed_gold`).

At run time the hive supplies the sealed file directly to the scripted oracle,
outside the repository. The oracle must check the file's sha256 against
`manifest.json` before using it and refuse a mismatch. Nothing derived from
the key (per-item answers, scores keyed to items) is written back into the
repository or into any location an Interpreter or Skeptic can read.

## Authorship rule

Interpreter builders must not author or edit these documents (A.3 rule 6).
They are fixed inputs: do not fix typos or wording in place. Report a defect
to the hive; a corrected document comes from the isolated author and is
committed under a new manifest version with new hashes.

## Check

`tests/test_i1_corpus.py` (provider-free) checks that every manifest hash
matches the committed file, that titles and requirement counts match, that
the sealed reference is well formed, and that no file here contains
vocabulary from the sealed key's format.

    PYTHONPATH=src python3 -m unittest tests.test_i1_corpus -v
