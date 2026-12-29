"""H2.2 tests: interpreter harness with synthetic replies only ($0, no model call, no key).

See docs/design/h2/h2-2-harness.md. Every reply below is synthetic and every transport is a fake
that declares kind="synthetic"; nothing here is a model run.
"""
import ast
import copy
import json
import socket
import unittest
import urllib.request
from hashlib import sha256
from pathlib import Path
from unittest import mock

from specatom_hs import interpretation_trace as it
from specatom_hs import interpreter_adapters as ad
from specatom_hs import interpreter_harness as hz
from specatom_hs import interpreter_prompt as ip
from specatom_hs import interpreter_reply as ir

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / "tests" / "fixtures" / "interpretation_trace" / "legacy"
EXAMPLES = ROOT / "examples" / "evaluation"
HARNESS_FILES = [ROOT / "src" / "specatom_hs" / f"{m}.py" for m in
                 ("interpreter_prompt", "interpreter_adapters", "interpreter_reply", "interpreter_harness")]

# A test-only document (deliberately not one of the legacy examples).
SRC = (b"# Notes service\n\n## Definitions\n- :Note: is a text record with an author.\n\n"
       b"## Requirements\n- [id:N-1] The service shall store each :Note: with its author.\n"
       b"- [id:N-2] The service shall reject a :Note: whose text is empty.\n")
PATH = "test/notes.plain"
FAMILY = "anthropic"


def _span(text: bytes) -> dict:
    start = SRC.index(text)
    return {"start": start, "end": start + len(text)}


DEF = b"- :Note: is a text record with an author."
N1 = b"[id:N-1] The service shall store each :Note: with its author."
N2 = b"[id:N-2] The service shall reject a :Note: whose text is empty."


def good_reply(family=FAMILY) -> dict:
    return {
        "schema": ip.REPLY_SCHEMA,
        "source_sha256": "sha256:" + sha256(SRC).hexdigest(),
        "groundings": [{"term": "Note", "grounding": "record(text: text, author: text)", "family": family,
                        "source_span": _span(DEF), "quote": DEF.decode()}],
        "moves": [
            {"move_id": "m1", "move_class": "term_grounding", "clause_id": "N-1", "span": _span(N1),
             "quote": N1.decode(), "depends_on": [], "families": [family],
             "reading": {"ledger_term": "Note", "phrase": ":Note:"},
             "sink": "source_evidence", "settlement": {"citation_span": _span(DEF)}},
            {"move_id": "m2", "move_class": "policy_default", "clause_id": "N-2", "span": _span(N2),
             "quote": N2.decode(), "depends_on": ["m1"], "families": [family],
             "reading": {"situation": "what 'reject' does to the caller", "default": "refuse and report"},
             "sink": "hole", "settlement": {"hole_kind": "unstated_policy_default"}},
        ],
    }


def text_of(doc) -> str:
    return json.dumps(doc)


class FakeTransport:
    """Synthetic transport: returns canned provider bodies, never touches the network."""
    kind = "synthetic"

    def __init__(self, responses, clock=None, call_cost_s=0.0):
        self.responses = list(responses)
        self.requests = []
        self.clock = clock
        self.call_cost_s = call_cost_s

    def __call__(self, request):
        self.requests.append(request)
        if self.clock is not None:
            self.clock.advance(self.call_cost_s)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeClock:
    def __init__(self):
        self.now = 1000.0
        self.slept = []

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def anthropic_body(text, stop="end_turn", usage=(900, 400), model="claude-test-1"):
    body = {"model": model, "content": [{"type": "text", "text": text}], "stop_reason": stop}
    if usage is not None:
        body["usage"] = {"input_tokens": usage[0], "output_tokens": usage[1]}
    return ad.TransportResponse(200, body)


def openai_body(text, finish="stop", usage=(900, 400), model="gpt-test-1"):
    body = {"model": model, "choices": [{"message": {"role": "assistant", "content": text},
                                         "finish_reason": finish}]}
    if usage is not None:
        body["usage"] = {"prompt_tokens": usage[0], "completion_tokens": usage[1]}
    return ad.TransportResponse(200, body)


SETTINGS = ad.SamplingSettings(model="claude-test-1", temperature=0.0, max_output_tokens=4000)


def run(responses, *, bounds=None, adapter_cls=ad.AnthropicMessagesAdapter, settings=SETTINGS,
        clock=None, call_cost_s=0.0, source=SRC):
    clock = clock or FakeClock()
    transport = FakeTransport(responses, clock=clock, call_cost_s=call_cost_s)
    result = hz.run_interpreter(source_bytes=source, source_path=PATH, adapter=adapter_cls(transport),
                                settings=settings, bounds=bounds or hz.HarnessBounds(),
                                clock=clock, sleep=clock.sleep)
    return result, transport, clock


class GoodReplyTests(unittest.TestCase):
    def test_good_reply_becomes_a_trace_the_frozen_validator_accepts(self):
        result, transport, _ = run([anthropic_body(text_of(good_reply()))])
        self.assertIsNone(result.refusal)
        it.validate_trace(result.trace, source_bytes=SRC, ledger=result.ledger)
        self.assertEqual([m["move_id"] for m in result.trace["moves"]], ["m1", "m2"])
        self.assertTrue(all("quote" not in m for m in result.trace["moves"]))
        self.assertEqual(result.trace["producer"]["role"], "interpreter")
        self.assertEqual(len(transport.requests), 1)

    def test_openai_family_adapter_gives_the_same_trace_shape(self):
        reply = good_reply("openai")
        settings = ad.SamplingSettings(model="gpt-test-1", temperature=0.0, max_output_tokens=4000)
        result, _, _ = run([openai_body(text_of(reply))], adapter_cls=ad.OpenAIChatAdapter, settings=settings)
        self.assertIsNone(result.refusal)
        it.validate_trace(result.trace, source_bytes=SRC, ledger=result.ledger)
        self.assertEqual(result.record["family"], "openai")

    def test_run_record_has_model_settings_hashes_tokens_time_and_synthetic_kind(self):
        text = text_of(good_reply())
        result, _, _ = run([anthropic_body(text, usage=(1234, 567), model="claude-test-1-20261201")],
                           call_cost_s=2.5)
        rec = result.record
        self.assertEqual(rec["schema"], hz.RUN_SCHEMA)
        self.assertEqual(rec["transport_kind"], "synthetic")
        self.assertEqual((rec["family"], rec["model"], rec["model_version"]),
                         ("anthropic", "claude-test-1", "claude-test-1-20261201"))
        self.assertEqual(rec["sampling"], {"temperature": "0.0", "max_output_tokens": 4000})
        self.assertEqual(rec["prompt_hash"], ip.build_interpreter_prompt(SRC, PATH, FAMILY).prompt_hash)
        self.assertEqual(rec["attempts"][0]["reply_hash"], "sha256:" + sha256(text.encode()).hexdigest())
        self.assertEqual((rec["totals"]["input_tokens"], rec["totals"]["output_tokens"]), (1234, 567))
        self.assertEqual(rec["totals"]["elapsed_ms"], 2500)
        self.assertEqual(rec["outcome"], {"kind": "trace", "trace_id": result.trace["trace_id"],
                                          "ledger_id": result.ledger["ledger_id"], "refusal": None,
                                          "coverage": rec["outcome"]["coverage"]})
        self.assertEqual(set(rec["outcome"]["coverage"]), {
            "clauses_total", "clauses_untouched", "clauses_untouched_share", "lines_total", "lines_untouched",
            "lines_touched_share"})
        self.assertEqual(rec["run_id"], hz.run_id(rec))
        json.dumps(rec, allow_nan=False)


def mutate(fn):
    doc = good_reply()
    fn(doc)
    return text_of(doc)


def _drop(d, key):
    d.pop(key)


BAD = {
    "empty_reply": [("blank", "   \n")],
    "not_json": [("prose", "I am sorry, I cannot interpret this document."),
                 ("broken", '{"schema": "x", oops}')],
    "truncated": [("cut", text_of(good_reply())[:-40])],
    "extra_text": [("fenced", "```json\n" + text_of(good_reply()) + "\n```"),
                   ("trailing", text_of(good_reply()) + "\nHope this helps!"),
                   ("leading", "Here is the trace: " + text_of(good_reply()))],
    "bad_envelope": [("array", "[]"), ("schema", mutate(lambda d: d.update(schema="other/v1"))),
                     ("extra_field", mutate(lambda d: d.update(notes="x"))),
                     ("dup_key", text_of(good_reply())[:-1] + ', "moves": []}'),
                     ("nan", mutate(lambda d: d["moves"][0]["span"].update(end=float("nan")))),
                     ("move_extra_key", mutate(lambda d: d["moves"][0].update(confidence=0.9)))],
    "wrong_document_hash": [("hash", mutate(lambda d: d.update(source_sha256="sha256:" + "0" * 64)))],
    "unknown_move_class": [("class", mutate(lambda d: d["moves"][1].update(move_class="vibe_check")))],
    "span_outside_document": [
        ("move", mutate(lambda d: d["moves"][0].update(span={"start": 10, "end": len(SRC) + 5}))),
        ("citation", mutate(lambda d: d["moves"][0]["settlement"].update(
            citation_span={"start": len(SRC), "end": len(SRC) + 3}))),
        ("grounding", mutate(lambda d: d["groundings"][0].update(source_span={"start": -1, "end": 4})))],
    "quote_not_in_source": [("move", mutate(lambda d: d["moves"][0].update(quote="The service shall delete notes."))),
                            ("grounding", mutate(lambda d: d["groundings"][0].update(quote="- :Note: is a number.")))],
    "span_quote_mismatch": [("move", mutate(lambda d: d["moves"][0].update(quote=N2.decode())))],
    "missing_family": [("absent", mutate(lambda d: _drop(d["moves"][0], "families"))),
                       ("empty", mutate(lambda d: d["moves"][1].update(families=[]))),
                       ("grounding", mutate(lambda d: d["groundings"][0].update(family="")))],
    "family_mismatch": [("other", mutate(lambda d: d["moves"][0].update(families=["openai"]))),
                        ("extra", mutate(lambda d: d["moves"][0].update(families=["anthropic", "google"])))],
    "sink_unavailable": [("human", mutate(lambda d: d["moves"][1].update(
        sink="human_answer", settlement={"question": "q?", "answer": "a", "answered_at": "now"}))),
        ("consensus", mutate(lambda d: d["moves"][0].update(sink="consensus", settlement={"skeptic_budget": 3})))],
    "cyclic_dependency": [("cycle", mutate(lambda d: d["moves"][0].update(depends_on=["m2"])))],
    "trace_invalid": [("bad_reading", mutate(lambda d: d["moves"][0]["reading"].update(phrase="author record"))),
                      ("self_citation", mutate(lambda d: d["moves"][0]["settlement"].update(citation_span=_span(N1)))),
                      ("stale_dep", mutate(lambda d: d["moves"][1].update(depends_on=["m9"])))],
}


class BadReplyTests(unittest.TestCase):
    def test_every_bad_reply_kind_gives_its_named_refusal_and_no_trace(self):
        self.assertTrue(set(BAD) <= set(ir.REFUSAL_KINDS))
        for kind, cases in BAD.items():
            for label, text in cases:
                with self.subTest(kind=kind, case=label):
                    result, transport, _ = run([anthropic_body(text)])
                    self.assertIsNotNone(result.refusal, "a bad reply produced a trace")
                    self.assertEqual(result.refusal.kind, kind, result.refusal.detail)
                    self.assertIsNone(result.trace)
                    self.assertIsNone(result.ledger)
                    self.assertEqual(result.record["outcome"]["kind"], "refusal")
                    self.assertEqual(result.record["outcome"]["refusal"]["kind"], kind)
                    self.assertEqual(result.reply_text, text)
                    self.assertEqual(len(transport.requests), 1, "a bad reply must not be retried")

    def test_provider_stop_reason_length_is_truncated_even_if_text_parses(self):
        result, _, _ = run([anthropic_body(text_of(good_reply()), stop="max_tokens")])
        self.assertEqual(result.refusal.kind, "truncated")
        settings = ad.SamplingSettings(model="gpt-test-1", temperature=0.0, max_output_tokens=4000)
        result, _, _ = run([openai_body(text_of(good_reply("openai")), finish="length")],
                           adapter_cls=ad.OpenAIChatAdapter, settings=settings)
        self.assertEqual(result.refusal.kind, "truncated")

    def test_refusal_detail_carries_the_validator_code(self):
        result, _, _ = run([anthropic_body(BAD["trace_invalid"][0][1])])
        self.assertIn("bad_reading", result.refusal.detail)

    def test_hostile_values_are_refused_not_crashed(self):
        texts = ["[" * 100_000, "null", "7", '"x"', "\ufeff" + text_of(good_reply())]
        paths = [("schema",), ("source_sha256",), ("groundings",), ("moves",), ("groundings", 0)]
        paths += [("groundings", 0, k) for k in good_reply()["groundings"][0]]
        paths += [("moves", 0)] + [("moves", i, k) for i in (0, 1) for k in good_reply()["moves"][0]]
        for path in paths:
            for value in (None, True, -1, 1.5, "", "\ud800", [], [[]], {}, [{}], {"start": 0}):
                doc = good_reply()
                node = doc
                for key in path[:-1]:
                    node = node[key]
                if (path[-1], value) == ("depends_on", []):
                    continue  # still a valid reply
                node[path[-1]] = value
                texts.append(text_of(doc))
        for text in texts:
            with self.subTest(text=text[:80]):
                result, _, _ = run([anthropic_body(text)])
                self.assertIsNotNone(result.refusal)
                self.assertIsNone(result.trace)

    def test_parser_never_repairs_input(self):
        doc = good_reply()
        doc["moves"][0]["quote"] = "  " + doc["moves"][0]["quote"]  # whitespace-padded quote is not trimmed
        result, _, _ = run([anthropic_body(text_of(doc))])
        self.assertEqual(result.refusal.kind, "quote_not_in_source")


class BoundsTests(unittest.TestCase):
    GOOD = staticmethod(lambda **kw: anthropic_body(text_of(good_reply()), **kw))

    def test_prompt_too_large_is_refused_before_any_call(self):
        result, transport, _ = run([self.GOOD()], bounds=hz.HarnessBounds(max_prompt_bytes=100))
        self.assertEqual(result.refusal.kind, "prompt_too_large")
        self.assertEqual(transport.requests, [])
        self.assertEqual(result.record["totals"]["calls"], 0)

    def test_output_token_bound_is_sent_and_enforced(self):
        result, transport, _ = run([self.GOOD(usage=(900, 4001))])
        self.assertEqual(transport.requests[0].payload["max_tokens"], 4000)
        self.assertEqual(result.refusal.kind, "token_limit")
        self.assertIsNone(result.trace)

    def test_total_token_bound(self):
        result, _, _ = run([self.GOOD(usage=(9000, 400))], bounds=hz.HarnessBounds(max_total_tokens=5000))
        self.assertEqual(result.refusal.kind, "token_limit")

    def test_unreported_usage_is_refused(self):
        result, _, _ = run([self.GOOD(usage=None)])
        self.assertEqual(result.refusal.kind, "usage_unreported")

    def test_per_call_time_bound(self):
        result, transport, _ = run([self.GOOD()], bounds=hz.HarnessBounds(max_call_s=30), call_cost_s=31)
        self.assertEqual(transport.requests[0].timeout_s, 30)
        self.assertEqual(result.refusal.kind, "call_time_limit")
        self.assertIsNone(result.trace)

    def test_whole_run_time_bound_stops_retries(self):
        fail = ad.TransportFailure(retryable=True, detail="503")
        result, transport, clock = run([fail, fail, fail, self.GOOD()], call_cost_s=40,
                                       bounds=hz.HarnessBounds(max_wall_s=100, max_call_s=60, max_retries=5))
        self.assertEqual(result.refusal.kind, "time_limit")
        self.assertLess(len(transport.requests), 4)

    def test_retries_cover_transport_failures_only_and_are_bounded(self):
        fail = ad.TransportFailure(retryable=True, detail="429")
        result, transport, clock = run([fail, self.GOOD()], bounds=hz.HarnessBounds(max_retries=2))
        self.assertIsNone(result.refusal)
        self.assertEqual(len(transport.requests), 2)
        self.assertEqual(result.record["totals"]["retries"], 1)
        self.assertEqual(clock.slept, [hz.BACKOFF_S[0]])
        self.assertEqual(result.record["attempts"][0]["error"], "429")
        result, transport, _ = run([fail, fail, fail, self.GOOD()], bounds=hz.HarnessBounds(max_retries=2))
        self.assertEqual(result.refusal.kind, "retry_limit")
        self.assertEqual(len(transport.requests), 3)

    def test_call_bound(self):
        fail = ad.TransportFailure(retryable=True, detail="500")
        result, transport, _ = run([fail, fail, self.GOOD()], bounds=hz.HarnessBounds(max_calls=2, max_retries=5))
        self.assertEqual(result.refusal.kind, "call_limit")
        self.assertEqual(len(transport.requests), 2)

    def test_fatal_transport_status_is_not_retried(self):
        result, transport, _ = run([ad.TransportResponse(400, {"error": {"message": "bad request"}})])
        self.assertEqual(result.refusal.kind, "transport_error")
        self.assertEqual(len(transport.requests), 1)

    def test_malformed_provider_body_is_refused(self):
        result, _, _ = run([ad.TransportResponse(200, {"content": "nope"})])
        self.assertEqual(result.refusal.kind, "provider_reply_malformed")

    def test_bounds_are_validated(self):
        for bad in ({"max_calls": 0}, {"max_retries": -1}, {"max_wall_s": 0}, {"max_total_tokens": True}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                hz.HarnessBounds(**bad)


class AdapterTests(unittest.TestCase):
    def test_two_families_build_their_own_request_shapes_from_the_same_prompt(self):
        prompt = ip.build_interpreter_prompt(SRC, PATH, "anthropic")
        a = ad.AnthropicMessagesAdapter(FakeTransport([]))
        req = a.build_request(prompt, SETTINGS, 60)
        self.assertEqual(req.api, "anthropic.messages")
        self.assertEqual(req.payload["system"], prompt.messages[0].content)
        self.assertEqual(req.payload["messages"], [{"role": "user", "content": prompt.messages[1].content}])
        prompt_o = ip.build_interpreter_prompt(SRC, PATH, "openai")
        o = ad.OpenAIChatAdapter(FakeTransport([]))
        req = o.build_request(prompt_o, ad.SamplingSettings("gpt-test-1", 0.0, 4000), 60)
        self.assertEqual(req.api, "openai.chat_completions")
        self.assertEqual([m["role"] for m in req.payload["messages"]], ["system", "user"])
        self.assertEqual(req.payload["max_completion_tokens"], 4000)
        self.assertEqual((a.family, o.family), ("anthropic", "openai"))

    def test_openai_request_holds_only_supported_fields(self):
        # gpt-6.2-sol refuses "n" with status 400 (unsupported_parameter), even as 1; the default is one choice
        prompt = ip.build_interpreter_prompt(SRC, PATH, "openai")
        transport = FakeTransport([])
        req = ad.OpenAIChatAdapter(transport).build_request(prompt, ad.SamplingSettings("gpt-test-1"), 60)
        self.assertEqual(set(req.payload), {"model", "max_completion_tokens", "messages"})

    def test_unset_temperature_is_not_sent_and_is_recorded_as_null(self):
        settings = ad.SamplingSettings(model="claude-test-1", max_output_tokens=4000)
        result, transport, _ = run([anthropic_body(text_of(good_reply()))], settings=settings)
        self.assertNotIn("temperature", transport.requests[0].payload)
        self.assertIsNone(result.record["sampling"]["temperature"])
        _, transport, _ = run([anthropic_body(text_of(good_reply()))])
        self.assertEqual(transport.requests[0].payload["temperature"], 0.0)

    def test_thinking_blocks_are_not_part_of_the_reply(self):
        body = anthropic_body(text_of(good_reply()))
        body.body["content"].insert(0, {"type": "thinking", "thinking": "hmm {", "signature": "s"})
        result, _, _ = run([body])
        self.assertIsNone(result.refusal)
        only = anthropic_body("x", stop="max_tokens")
        only.body["content"] = [{"type": "thinking", "thinking": "hmm", "signature": "s"}]
        result, _, _ = run([only])
        self.assertEqual(result.refusal.kind, "truncated")
        body.body["content"].append({"type": "tool_use", "name": "t"})
        result, _, _ = run([body])
        self.assertEqual(result.refusal.kind, "provider_reply_malformed")

    def test_adapter_refuses_a_prompt_built_for_another_family(self):
        prompt = ip.build_interpreter_prompt(SRC, PATH, "openai")
        with self.assertRaises(ValueError):
            ad.AnthropicMessagesAdapter(FakeTransport([])).build_request(prompt, SETTINGS, 60)

    def test_transport_must_declare_its_kind(self):
        with self.assertRaises(ValueError):
            ad.AnthropicMessagesAdapter(lambda request: None)


class IsolationAndSafetyTests(unittest.TestCase):
    def test_no_network_call_is_attempted(self):
        def boom(*a, **k):
            raise AssertionError("network call attempted")
        with mock.patch.object(socket.socket, "connect", boom), \
                mock.patch.object(socket, "create_connection", boom), \
                mock.patch.object(socket, "getaddrinfo", boom), \
                mock.patch.object(urllib.request, "urlopen", boom):
            run([anthropic_body(text_of(good_reply()))])
            for kind, cases in BAD.items():
                run([anthropic_body(cases[0][1])])
            run([ad.TransportFailure(retryable=True, detail="503"), anthropic_body("{}")])

    def test_harness_imports_no_network_library_and_names_no_credential(self):
        banned_imports = {"socket", "http", "urllib", "requests", "httpx", "aiohttp", "ssl", "anthropic", "openai"}
        banned_words = ["api" + "_key", "API" + "_KEY", "environ", "getenv", "Author" + "ization",
                        "x-api" + "-key", "Bear" + "er ", "dotenv", "secret", "token_file"]
        for path in HARNESS_FILES:
            text = path.read_text(encoding="utf-8")
            for node in ast.walk(ast.parse(text)):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    names = [node.module]
                for name in names:
                    with self.subTest(file=path.name, module=name):
                        self.assertNotIn(name.split(".")[0], banned_imports)
            for word in banned_words:
                with self.subTest(file=path.name, word=word):
                    self.assertNotIn(word.lower(), text.lower())

    def test_prompt_has_no_hand_trace_expected_answer_or_legacy_hint(self):
        def strings(value):
            if isinstance(value, str):
                yield value
            elif isinstance(value, dict):
                for v in value.values():
                    yield from strings(v)
            elif isinstance(value, list):
                for v in value:
                    yield from strings(v)
        system = ip.SYSTEM_PROMPT.lower()
        for word in ("greeting", "hello", "task", "forecast", "legacy", "profile", "curated",
                     "benchmark", "expected", "example"):
            self.assertNotIn(word, system)
        for stem in ("01_greeting", "02_task_list", "03_forecast"):
            source = (EXAMPLES / f"{stem}.plain").read_bytes()
            path = f"examples/evaluation/{stem}.plain"
            prompt = ip.build_interpreter_prompt(source, path, FAMILY)
            whole = "\n".join(m.content for m in prompt.messages)
            self.assertEqual(prompt.messages[0].content, ip.SYSTEM_PROMPT)
            user = json.loads(prompt.messages[1].content)
            self.assertEqual(user["source_text"].encode("utf-8"), source)
            leaked = []
            trace = json.loads((LEGACY / f"{stem}.trace.json").read_text(encoding="utf-8"))
            ledger = json.loads((LEGACY / f"{stem}.ledger.json").read_text(encoding="utf-8"))
            # The hand-written content: readings, settlements, move ids, families, groundings.
            # Schema vocabulary (class/sink names, world values) is the taxonomy, not an answer.
            vocab = set(it.MOVE_CLASSES) | set(it.SINKS) | {"closed", "open"}
            hand = [m["move_id"] for m in trace["moves"]] + list(strings([
                [m["reading"], m["settlement"], m["families"]] for m in trace["moves"]]))
            hand += list(strings([[g["grounding"], g["family"]] for g in ledger["groundings"]]))
            hand += list(strings(trace["producer"]))
            for s in hand:
                if len(s) >= 4 and s not in vocab and s not in source.decode("utf-8") and s in whole:
                    leaked.append(s)
            self.assertEqual(leaked, [], stem)
            self.assertNotIn("legacy", whole.lower())
            self.assertNotIn("examples/", whole)  # the path would name the document's role
            self.assertNotIn(stem, whole)

    def test_prompt_is_a_function_of_source_and_family_only(self):
        a = ip.build_interpreter_prompt(SRC, PATH, FAMILY)
        self.assertEqual(a, ip.build_interpreter_prompt(SRC, PATH, FAMILY))
        self.assertEqual(a.prompt_hash, ip.build_interpreter_prompt(SRC, "other/path.plain", FAMILY).prompt_hash)
        self.assertNotEqual(a.prompt_hash, ip.build_interpreter_prompt(SRC + b"\n", PATH, FAMILY).prompt_hash)
        user = json.loads(a.messages[1].content)
        self.assertEqual(set(user), {"schema", "source_sha256", "byte_length", "family",
                                     "line_offsets", "source_text"})
        self.assertEqual(user["line_offsets"][:2], [0, SRC.index(b"\n") + 1])
        with self.assertRaises(ValueError):
            ip.build_interpreter_prompt(b"\xff\xfe", PATH, FAMILY)

    def test_prompt_renders_the_frozen_taxonomy(self):
        for cls, shape in it.READING_SHAPES.items():
            self.assertIn(cls, ip.SYSTEM_PROMPT)
            for key in shape:
                self.assertIn(key, ip.SYSTEM_PROMPT)
        for sink, fields in it.SINKS.items():
            self.assertIn(sink, ip.SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
