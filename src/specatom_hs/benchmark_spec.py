"""H1.5 benchmark specification manifests for O1-O4 (plain2metta v3 Appendix B.1, B.3-B.7).

Design-only: a manifest says what a benchmark must measure (obligations with Pass/Fail/Unknown/
Blocked/inapplicable criteria and expected G0-G6 vectors, backend ownership, out-of-fragment
requirements, preregistered mutants, planting requirements). It holds no gold records; those are
P5-authored and sealed. See docs/design/h1/benchmarks/README.md. Every failure raises
BenchmarkSpecError (a TraceError) with a stable code: malformed, duplicate, rule, stale_ref,
hash_mismatch. Provider-free: stdlib only.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping

from . import interpretation_trace as it

SPEC_SCHEMA = "plain2metta-benchmark-spec/v1"
INDEX_SCHEMA = "plain2metta-benchmark-index/v1"
DEFAULT_DIR = Path(__file__).resolve().parents[2] / "benchmarks" / "specs"

SPEC_FIELDS = {"schema", "id", "version", "title", "source", "shape", "sequence", "purpose", "envelope",
               "environment", "budgets", "outcome_defaults", "obligations", "backend_roles",
               "inapplicable_backends", "out_of_fragment", "mutants", "plantings", "hive",
               "citations", "scoring", "open_questions"}
SPEC_OPTIONAL = {"follow_on"}
OBLIGATION_FIELDS = {"id", "text", "kind", "backends", "acceptable", "pass", "fail", "grades"}
OBLIGATION_OPTIONAL = {"unknown", "blocked", "inapplicable", "grade_notes", "unknown_grades", "unknown_grade_notes"}
MUTANT_FIELDS = {"id", "kind", "text"}
MUTANT_OPTIONAL = {"targets", "invariant_only", "invariant", "disposition", "requires", "also_acceptable", "open_question"}

BACKENDS = {"tlc", "hypothesis", "z3", "lean", "metta", "python", "reference", "monitor"}
OUTCOMES = ("pass", "fail", "unknown", "blocked", "inapplicable")
GRADES = tuple(f"G{i}" for i in range(7))
DISPOSITIONS = {"divergence", "question", "hole"}
OOF_DESIRED = {"question", "hole", "unknown"}
TAXONOMY = set("abcdefgh")
KINDS = {"safety", "liveness", "query", "provenance", "method", "decision"}
# B.3-B.6 section, B.7 order (I1 = 1), and the minimum preregistered code mutants listed in the paper.
EXPECTED = {"O1": ("B.3", 2, 8), "O4": ("B.6", 3, 8), "O2": ("B.4", 4, 8), "O3": ("B.5", 5, 9)}
REQUIRED_PLANTING_CLASSES = {"O1": {"a", "c", "e"}}  # B.3: one grounding, one temporal, one policy-default
GRADE_BACKENDS = {"G3": {"python", "metta", "hypothesis", "reference"}, "G4": {"hypothesis", "tlc", "z3"},
                  "G5": {"tlc", "z3", "lean"}, "G6": {"monitor"}}
GOLD_SEALED = "sealed: P5-authored gold records, fixed before implementation, not in this pack"
UNCITED = {"schema", "id", "version", "title", "source", "citations"}  # source is the section itself
SCORING_TEXT = {"unit", "obligation_rule", "code_mutant_rule", "interpretation_mutant_rule", "planting_rule",
                "out_of_fragment_rule", "numeric_thresholds", "verdict"}
REQUIRED_GATES = {"admission", "obligations", "mutants_dispositioned", "interpretation", "out_of_fragment", "stop_the_line"}
REQUIRED_METRICS = {"obligations_met", "code_kill_rate", "interpretation_mutants_met", "planting_recall",
                    "false_confidence_count", "out_of_fragment_met", "receipts_complete", "cost_and_attention"}
FORBIDDEN_KEYS = {"gold_readings", "gold_questions", "gold_record", "gold_records", "planted_items", "answers"}


class BenchmarkSpecError(it.TraceError):
    """Benchmark manifest failure with a stable code."""


def _fail(code: str, message: str) -> None:
    raise BenchmarkSpecError(code, message)


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            _fail("duplicate", f"duplicate JSON key {key!r}")
        out[key] = value
    return out


def parse_json(raw: bytes, label: str) -> Any:
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
    except BenchmarkSpecError:
        raise
    except (UnicodeDecodeError, ValueError) as exc:
        _fail("malformed", f"{label}: {exc}")


def _fields(value: object, required: set[str], optional: set[str], label: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        _fail("malformed", f"{label} must be an object")
    missing, extra = required - set(value), set(value) - required - optional
    if missing or extra:
        _fail("malformed", f"{label}: missing {sorted(missing)} unexpected {sorted(extra)}")
    return value


def _text(value: object, label: str) -> str:
    try:
        return it._text(value, label)
    except it.TraceError as exc:
        _fail(exc.code, str(exc))


def _list(value: object, label: str, min_len: int = 1) -> list:
    if not isinstance(value, list) or len(value) < min_len:
        _fail("malformed", f"{label} must be a list of at least {min_len}")
    return value


def _int(value: object, label: str, low: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < low:
        _fail("malformed", f"{label} must be an integer >= {low}")
    return value


def _rule(ok: bool, message: str) -> None:
    if not ok:
        _fail("rule", message)


def _scan_forbidden(value: object, label: str) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            _rule(key not in FORBIDDEN_KEYS, f"{label}: gold material {key!r} must stay sealed (P5), not in the pack")
            _scan_forbidden(item, f"{label}.{key}")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            _scan_forbidden(item, f"{label}[{i}]")


def _obligation(spec_id: str, ob: object, defaults: Mapping[str, str], roles: Mapping[str, Any],
                inapplicable: set[str]) -> Mapping[str, Any]:
    ob = _fields(ob, OBLIGATION_FIELDS, OBLIGATION_OPTIONAL, f"{spec_id} obligation")
    oid = _text(ob["id"], "obligation id")
    _rule(re.fullmatch(rf"{spec_id}-OB\d+", oid) is not None, f"{oid}: obligation id must be {spec_id}-OB<n>")
    _text(ob["text"], f"{oid}.text")
    _rule(ob["kind"] in KINDS, f"{oid}: unknown kind {ob['kind']!r}")
    backends = _list(ob["backends"], f"{oid}.backends")
    _rule(len(set(backends)) == len(backends), f"{oid}: repeated backend")
    for b in backends:
        _rule(b in BACKENDS, f"{oid}: unknown backend {b!r}")
        _rule(b not in inapplicable, f"{oid}: backend {b!r} is declared inapplicable")
        _rule(b in roles, f"{oid}: backend {b!r} has no declared role")
    acceptable = _list(ob["acceptable"], f"{oid}.acceptable")
    for o in acceptable:
        _rule(o in ("pass", "unknown"), f"{oid}: acceptable outcome {o!r} must be pass or unknown")
    _rule("pass" in acceptable and len(set(acceptable)) == len(acceptable), f"{oid}: acceptable must contain pass, without repeats")
    for o in OUTCOMES:  # B.1 rule 2: every outcome tabulated in advance
        _text(ob.get(o, defaults.get(o)), f"{oid}.{o}")
    _rule(("unknown" not in acceptable) or ("unknown" in ob), f"{oid}: an acceptable Unknown needs its own justification")
    grades = _fields(ob["grades"], set(GRADES), set(), f"{oid}.grades")
    notes = ob.get("grade_notes", {})
    _fields(notes, set(), set(GRADES), f"{oid}.grade_notes")
    for g in GRADES:
        _rule(isinstance(grades[g], bool), f"{oid}.{g} must be a boolean")
        if g in notes:
            _rule(not grades[g], f"{oid}: grade note on {g}, which is expected true")
            _text(notes[g], f"{oid}.grade_notes.{g}")
        if grades[g]:
            if g == "G4":  # bounded properties, models, or differential checks
                _rule(bool(GRADE_BACKENDS[g] & set(backends)) or len(backends) >= 2,
                      f"{oid}: G4 needs a bounded-property backend or a differential pair")
            elif g in GRADE_BACKENDS:
                _rule(bool(GRADE_BACKENDS[g] & set(backends)), f"{oid}: {g} expected true but no owning backend")
        else:  # justified zeros
            _rule(g in notes or (g == "G6" and "monitor" in inapplicable), f"{oid}: {g} false without justification")
    _rule(grades["G0"], f"{oid}: G0 (exact provenance) is required for every obligation")
    # `grades` is the vector of a Pass. An obligation that may end Unknown states the vector of that
    # outcome too, so the obligation rule compares against the vector of the observed outcome.
    _rule(("unknown" in acceptable) == ("unknown_grades" in ob),
          f"{oid}: unknown_grades is required exactly when Unknown is acceptable")
    if "unknown_grades" in ob:
        ugrades = _fields(ob["unknown_grades"], set(GRADES), set(), f"{oid}.unknown_grades")
        unotes = ob.get("unknown_grade_notes", {})
        _fields(unotes, set(), set(GRADES), f"{oid}.unknown_grade_notes")
        for g in GRADES:
            _rule(isinstance(ugrades[g], bool), f"{oid}.unknown_grades.{g} must be a boolean")
            _rule(grades[g] or not ugrades[g], f"{oid}: Unknown cannot claim {g}, which a Pass does not")
            dropped = grades[g] and not ugrades[g]
            _rule((g in unotes) == dropped, f"{oid}: unknown_grade_notes must justify exactly the grades an Unknown loses ({g})")
            if g in unotes:
                _text(unotes[g], f"{oid}.unknown_grade_notes.{g}")
        _rule(ugrades["G0"], f"{oid}: G0 (exact provenance) is required for an Unknown too")
        _rule(ugrades != grades, f"{oid}: an Unknown must lose at least one grade of a Pass")
    else:
        _rule("unknown_grade_notes" not in ob, f"{oid}: unknown_grade_notes without unknown_grades")
    return ob


def _mutant(spec_id: str, m: object, obligations: set[str]) -> Mapping[str, Any]:
    m = _fields(m, MUTANT_FIELDS, MUTANT_OPTIONAL, f"{spec_id} mutant")
    mid = _text(m["id"], "mutant id")
    _text(m["text"], f"{mid}.text")
    if m["kind"] == "code":
        _rule(re.fullmatch(rf"{spec_id}-M\d+", mid) is not None, f"{mid}: code mutant id must be {spec_id}-M<n>")
        targets = _list(m.get("targets"), f"{mid}.targets")
        for t in targets:
            _rule(t in obligations, f"{mid}: target {t!r} is not an obligation of {spec_id}")
        _rule(not {"disposition", "also_acceptable", "open_question"} & set(m), f"{mid}: code mutants have no disposition")
        if m.get("invariant_only", False) is not False:
            _rule(m["invariant_only"] is True, f"{mid}.invariant_only must be a boolean")
            _text(m.get("invariant"), f"{mid}.invariant")
        else:
            _rule("invariant" not in m, f"{mid}: invariant given but invariant_only is not true")
    elif m["kind"] == "interpretation":
        _rule(re.fullmatch(rf"{spec_id}-IM\d+", mid) is not None, f"{mid}: interpretation mutant id must be {spec_id}-IM<n>")
        _rule(m.get("disposition") in DISPOSITIONS, f"{mid}: disposition must be one of {sorted(DISPOSITIONS)}")
        for d in m.get("also_acceptable", []):
            _rule(d in DISPOSITIONS and d != m["disposition"], f"{mid}: bad also_acceptable {d!r}")
        _rule(not {"targets", "invariant_only", "invariant"} & set(m), f"{mid}: interpretation mutants target readings, not obligations")
        also = _list(m.get("also_acceptable", []), f"{mid}.also_acceptable", 0)
        _rule(len(set(also)) == len(also), f"{mid}: repeated also_acceptable")
        _rule(("open_question" in m) <= bool(also), f"{mid}: open_question is for a disposition the paper leaves open (needs also_acceptable)")
    else:
        _fail("rule", f"{mid}: kind must be code or interpretation")
    if "requires" in m:
        _text(m["requires"], f"{mid}.requires")
    return m


def _open_questions(sid: str, value: object) -> set[str]:
    """Order Acceptance 2: what the paper leaves open is listed with the pack's provisional answer."""
    ids: set[str] = set()
    for q in _list(value, f"{sid}.open_questions"):
        q = _fields(q, {"id", "question", "provisional", "source"}, set(), f"{sid} open question")
        qid = _text(q["id"], "open question id")
        _rule(re.fullmatch(rf"{sid}-Q\d+", qid) is not None, f"{qid}: open question id must be {sid}-Q<n>")
        _rule(qid not in ids, f"{sid}: duplicate open question {qid}")
        ids.add(qid)
        for key in ("question", "provisional", "source"):
            _text(q[key], f"{qid}.{key}")
    return ids


def _citations(sid: str, d: Mapping[str, Any]) -> None:
    """Every element of the manifest names the paper section it comes from."""
    c = d["citations"]
    _fields(c, (set(d) - UNCITED) | {"grades"}, set(), f"{sid}.citations")
    for key, value in c.items():
        _text(value, f"{sid}.citations.{key}")


def _scoring(sid: str, value: object) -> None:
    """How a run is scored: per-element rules, reported metrics, benchmark gates and the verdict."""
    s = _fields(value, SCORING_TEXT | {"metrics", "gates"}, set(), f"{sid}.scoring")
    for key in sorted(SCORING_TEXT):
        _text(s[key], f"{sid}.scoring.{key}")
    for name, required, body in (("metrics", REQUIRED_METRICS, "definition"), ("gates", REQUIRED_GATES, "condition")):
        ids = []
        for item in _list(s[name], f"{sid}.scoring.{name}"):
            item = _fields(item, {"id", body, "source"}, set(), f"{sid}.scoring.{name} item")
            ids.append(_text(item["id"], f"{sid}.scoring.{name} id"))
            _text(item[body], f"{sid}.scoring.{name}.{item['id']}.{body}")
            _text(item["source"], f"{sid}.scoring.{name}.{item['id']}.source")
        _rule(len(set(ids)) == len(ids), f"{sid}.scoring.{name}: repeated id")
        _rule(set(ids) == required, f"{sid}.scoring.{name} must be exactly {sorted(required)}")


def validate_spec(document: object) -> Mapping[str, Any]:
    """Validate one O<n> manifest against the B.1 common rules and its own section's minimums."""
    d = _fields(document, SPEC_FIELDS, SPEC_OPTIONAL, "benchmark spec")
    try:  # JSON-only values, no lone surrogates anywhere (keys included), as for the artifact spine
        it._json_value(d, "benchmark spec")
    except it.TraceError as exc:
        _fail(exc.code, str(exc))
    _rule(d["schema"] == SPEC_SCHEMA, f"schema must be {SPEC_SCHEMA}")
    sid = d["id"]
    _rule(sid in EXPECTED, f"unknown benchmark id {sid!r}")
    section, sequence, min_code = EXPECTED[sid]
    _int(d["version"], f"{sid}.version", 1)
    for key in ("title", "shape", "purpose"):
        _text(d[key], f"{sid}.{key}")
    src = _fields(d["source"], {"document", "section"}, set(), f"{sid}.source")
    _rule(src["section"] == section, f"{sid}: source section must be {section}")
    _text(src["document"], f"{sid}.source.document")
    _rule(d["sequence"] == sequence, f"{sid}: B.7 order puts it at {sequence}")
    env = _fields(d["envelope"], {"summary", "must_fix"}, set(), f"{sid}.envelope")
    _text(env["summary"], f"{sid}.envelope.summary")
    for i, item in enumerate(_list(env["must_fix"], f"{sid}.envelope.must_fix")):
        _text(item, f"{sid}.envelope.must_fix[{i}]")
    e = _fields(d["environment"], {"finite", "fixtures", "external_services", "pins"}, set(), f"{sid}.environment")
    _rule(e["finite"] is True, f"{sid}: B.1 rule 1 requires a finite or fixture-bounded environment")
    for i, item in enumerate(_list(e["fixtures"], f"{sid}.environment.fixtures")):
        _text(item, f"{sid}.environment.fixtures[{i}]")
    _text(e["external_services"], f"{sid}.environment.external_services")
    _text(e["pins"], f"{sid}.environment.pins")
    b = _fields(d["budgets"], {"max_questions", "skeptic_rounds", "interpreter_families"}, set(), f"{sid}.budgets")
    _int(b["max_questions"], f"{sid}.budgets.max_questions", 1)
    _int(b["skeptic_rounds"], f"{sid}.budgets.skeptic_rounds", 1)
    _int(b["interpreter_families"], f"{sid}.budgets.interpreter_families", 2)
    defaults = _fields(d["outcome_defaults"], set(), set(OUTCOMES) - {"pass", "fail"}, f"{sid}.outcome_defaults")
    roles = d["backend_roles"]
    _fields(roles, set(), BACKENDS, f"{sid}.backend_roles")
    for name, role in roles.items():
        _text(role, f"{sid}.backend_roles.{name}")
    inapplicable = set(_list(d["inapplicable_backends"], f"{sid}.inapplicable_backends", 0))
    for name in inapplicable:
        _rule(name in roles, f"{sid}: inapplicable backend {name!r} must state why in backend_roles")
    seen: set[str] = set()
    obligations: set[str] = set()
    for ob in _list(d["obligations"], f"{sid}.obligations"):
        oid = _obligation(sid, ob, defaults, roles, inapplicable)["id"]
        if oid in seen:
            _fail("duplicate", f"{sid}: duplicate id {oid}")
        seen.add(oid)
        obligations.add(oid)
    used = {bk for ob in d["obligations"] for bk in ob["backends"]}
    for name in roles:
        _rule(name in used or name in inapplicable, f"{sid}: backend {name!r} has a role but owns no obligation")
    oof = _list(d["out_of_fragment"], f"{sid}.out_of_fragment")  # B.1 rule 5
    for item in oof:
        item = _fields(item, {"id", "requirement", "desired"}, {"note"}, f"{sid} out_of_fragment")
        _rule(re.fullmatch(rf"{sid}-OOF\d+", str(item["id"])) is not None, f"{item['id']}: id must be {sid}-OOF<n>")
        if item["id"] in seen:
            _fail("duplicate", f"{sid}: duplicate id {item['id']}")
        seen.add(item["id"])
        _text(item["requirement"], f"{item['id']}.requirement")
        _rule(item["desired"] in OOF_DESIRED, f"{item['id']}: desired must be question, hole or unknown")
    code = interp = invariant_only = 0
    for m in _list(d["mutants"], f"{sid}.mutants"):  # B.1 rules 4 and 6
        m = _mutant(sid, m, obligations)
        if m["id"] in seen:
            _fail("duplicate", f"{sid}: duplicate id {m['id']}")
        seen.add(m["id"])
        code += m["kind"] == "code"
        interp += m["kind"] == "interpretation"
        invariant_only += m.get("invariant_only") is True
    _rule(code >= min_code, f"{sid}: {section} preregisters at least {min_code} code mutants, found {code}")
    _rule(interp >= 2, f"{sid}: B.1 rule 6 needs at least two interpretation mutants")
    _rule(invariant_only >= 1, f"{sid}: B.1 rule 4 needs a mutant catchable only by an independent invariant")
    p = _fields(d["plantings"], {"min_count", "required_classes", "gold"}, set(), f"{sid}.plantings")
    _int(p["min_count"], f"{sid}.plantings.min_count", 2)
    _rule(p["min_count"] <= 6, f"{sid}: I1 plants two to six items per document")
    classes = p["required_classes"]
    _rule(isinstance(classes, list) and set(classes) <= TAXONOMY and len(set(classes)) == len(classes),
          f"{sid}: required_classes must be distinct I1 taxonomy letters a-h")
    _rule(len(classes) <= p["min_count"], f"{sid}: more required classes than plantings")
    _rule(REQUIRED_PLANTING_CLASSES.get(sid, set()) <= set(classes), f"{sid}: {section} requires classes {sorted(REQUIRED_PLANTING_CLASSES.get(sid, ()))}")
    _rule(p["gold"] == GOLD_SEALED, f"{sid}: gold must be exactly {GOLD_SEALED!r}: gold records stay sealed outside the pack")
    h = _fields(d["hive"], {"admission", "receipts_required"}, set(), f"{sid}.hive")
    _rule(h["admission"] == "hive_trace" and h["receipts_required"] is True, f"{sid}: B.1 rule 6 hive admission with receipts")
    if "follow_on" in d:
        _text(d["follow_on"], f"{sid}.follow_on")
    questions = _open_questions(sid, d["open_questions"])
    for m in d["mutants"]:
        if "open_question" in m:
            _rule(m["open_question"] in questions, f"{m['id']}: open_question {m['open_question']!r} is not listed")
    _citations(sid, d)
    _scoring(sid, d["scoring"])
    _scan_forbidden(d, sid)
    return d


def spec_hash(document: Mapping[str, Any]) -> str:
    return it.content_hash(document)


def load_spec_file(path: str | Path) -> Mapping[str, Any]:
    return validate_spec(parse_json(Path(path).read_bytes(), str(path)))


def load_pack(directory: str | Path = DEFAULT_DIR) -> dict[str, Mapping[str, Any]]:
    """Load INDEX.json and every manifest it lists; versions and hashes must match the index."""
    directory = Path(directory)
    index = _fields(parse_json((directory / "INDEX.json").read_bytes(), "INDEX.json"),
                    {"schema", "pack_version", "specs"}, set(), "index")
    _rule(index["schema"] == INDEX_SCHEMA, f"index schema must be {INDEX_SCHEMA}")
    _int(index["pack_version"], "index.pack_version", 1)
    entries = _fields(index["specs"], set(EXPECTED), set(), "index.specs")
    pack: dict[str, Mapping[str, Any]] = {}
    for sid, entry in entries.items():
        entry = _fields(entry, {"path", "version", "content_hash"}, set(), f"index.specs.{sid}")
        _rule(entry["path"] == f"{sid}.json", f"index.specs.{sid}: path must be {sid}.json")
        spec = load_spec_file(directory / entry["path"])
        _rule(spec["id"] == sid, f"{entry['path']}: id {spec['id']!r} does not match index key {sid}")
        if spec["version"] != entry["version"]:
            _fail("stale_ref", f"{sid}: index records version {entry['version']}, file has {spec['version']}")
        if spec_hash(spec) != entry["content_hash"]:
            _fail("hash_mismatch", f"{sid}: content hash differs from the recorded {entry['content_hash']}")
        pack[sid] = spec
    return pack
