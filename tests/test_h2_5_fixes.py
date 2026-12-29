"""H2.5: the fixes for the H2.4 findings and the decided open questions (docs/design/h2/h2-5-fixes.md).

Provider-free, $0, no network: every reply is synthetic.
"""

import http.client
import json
import socket
import unittest

from specatom_hs import interpreter_adapters as ad
from specatom_hs import interpreter_reply as ir
from specatom_hs import trace_coverage as tc

from tests.test_h2_4_harness_adversarial import HarnessCase, anthropic, good, openai, edited
from tests.test_h2_4_join_adversarial import JoinCase, ground, hole, scope, side


class Sequence:
    kind = "synthetic"

    def __init__(self, *responses):
        self.responses, self.requests = list(responses), []

    def __call__(self, request):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


class StopReasonTests(HarnessCase):
    """s3: only the provider's normal end is read."""

    ANTHROPIC = {"end_turn": "normal", "max_tokens": "truncated", "model_context_window_exceeded": "truncated",
                 "server_timeout": "truncated", "stop_sequence": "abnormal", "tool_use": "abnormal",
                 "pause_turn": "abnormal", "refusal": "abnormal", "schema_enforcement_failed": "abnormal",
                 "a_value_added_next_year": "abnormal"}
    OPENAI = {"stop": "normal", "length": "truncated", "content_filter": "abnormal", "tool_calls": "abnormal",
              "function_call": "abnormal", "a_value_added_next_year": "abnormal"}
    RESULT = {"normal": None, "truncated": "truncated", "abnormal": "abnormal_stop"}

    def test_every_documented_anthropic_stop_reason_lands_in_its_class(self):
        for stop, cls in self.ANTHROPIC.items():
            with self.subTest(stop=stop):
                self.assertEqual(ad.AnthropicMessagesAdapter.stop_class(stop), cls)
                result = self.run_one(anthropic(json.dumps(good()), stop=stop))
                self.assertEqual(result.refusal.kind if result.refusal else None, self.RESULT[cls])
                self.assertEqual(result.record["attempts"][0]["stop_reason"], stop)

    def test_every_documented_openai_finish_reason_lands_in_its_class(self):
        for stop, cls in self.OPENAI.items():
            with self.subTest(stop=stop):
                self.assertEqual(ad.OpenAIChatAdapter.stop_class(stop), cls)
                result = self.run_one(openai(json.dumps(good("openai")), finish=stop), adapter=ad.OpenAIChatAdapter)
                self.assertEqual(result.refusal.kind if result.refusal else None, self.RESULT[cls])

    def test_openai_refusal_field_is_an_abnormal_stop(self):
        body = {"model": "m", "choices": [{"message": {"content": None, "refusal": "I can't help with that."},
                                           "finish_reason": "stop"}], "usage": {"prompt_tokens": 9, "completion_tokens": 4}}
        result = self.refused(ad.TransportResponse(200, body), "abnormal_stop", adapter=ad.OpenAIChatAdapter)
        self.assertEqual(result.record["attempts"][0]["billing"], "reported")
        body["choices"][0]["message"] = {"content": json.dumps(good("openai")), "refusal": "no"}
        self.refused(ad.TransportResponse(200, body), "abnormal_stop", adapter=ad.OpenAIChatAdapter)

    def test_openai_refusal_text_is_kept_and_named(self):
        """review 1 finding 1: the refusal text is the raw reply, and the detail names the refusal, not 'stop'."""
        from hashlib import sha256
        said = "I can't help with that."
        body = {"model": "m", "choices": [{"message": {"content": None, "refusal": said},
                                           "finish_reason": "stop"}], "usage": {"prompt_tokens": 9, "completion_tokens": 4}}
        result = self.refused(ad.TransportResponse(200, body), "abnormal_stop", adapter=ad.OpenAIChatAdapter)
        self.assertEqual(result.reply_text, said)
        self.assertEqual(result.record["attempts"][0]["reply_hash"], "sha256:" + sha256(said.encode()).hexdigest())
        self.assertIn("message.refusal", result.refusal.detail)
        self.assertNotIn("is not the normal end", result.refusal.detail)
        body["choices"][0]["message"] = {"content": "partial", "refusal": said}
        result = self.refused(ad.TransportResponse(200, body), "abnormal_stop", adapter=ad.OpenAIChatAdapter)
        self.assertIn("partial", result.reply_text)
        self.assertIn(said, result.reply_text)

    def test_openai_null_refusal_is_normal_and_a_bad_refusal_is_malformed(self):
        body = {"model": "m", "choices": [{"message": {"content": json.dumps(good("openai")), "refusal": None},
                                           "finish_reason": "stop"}], "usage": {"prompt_tokens": 9, "completion_tokens": 4}}
        self.accepted(ad.TransportResponse(200, body), adapter=ad.OpenAIChatAdapter)
        body["choices"][0]["message"]["refusal"] = 7
        self.refused(ad.TransportResponse(200, body), "provider_reply_malformed", adapter=ad.OpenAIChatAdapter)

    def test_truncation_is_named_before_an_abnormal_stop(self):
        self.assertRaisesRegex(ir.InterpreterRefusal, "^truncated", ir.decode_reply, "{", truncated=True,
                               abnormal_stop="refusal")


class BrokenObjectTests(unittest.TestCase):
    """review 1 note on F4: broken JSON that starts with a brace stays not_json even if it holds a whole inner object."""

    def test_inner_object_does_not_make_broken_json_extra_text(self):
        for text in ('{"a": {"b": 1}, "c": }', '  {"x": 1 {"y": 2}}', '{"a": [{"b": 1}], }'):
            with self.subTest(text=text):
                self.assertRaisesRegex(ir.InterpreterRefusal, "^not_json", ir.decode_reply, text, truncated=False)

    def test_prose_before_an_object_is_still_extra_text(self):
        for text in ('Here it is: {"a": 1}', '[note] {"a": 1}', 'x {bad {"a": 1}', '{a} {"a": 1}',
                     '{"unclosed": } {"a": 1}  '):
            with self.subTest(text=text):
                self.assertRaisesRegex(ir.InterpreterRefusal, "^extra_text", ir.decode_reply, text, truncated=False)


class CutReplyTests(unittest.TestCase):
    """F6: a reply that does not parse but is a proper prefix of some JSON text is `truncated`."""

    REPLIES = [
        json.dumps(good()),
        json.dumps(good(), ensure_ascii=False, indent=1),
        json.dumps({"a": [True, False, None, -1.5e-3, 0, 12, 1E+5, -0.0], "b": "x\u00e9\\\"y\ud83d\ude00\u2028",
                    "c": {}, "d": [], "e": [[{}], {"f": [None]}]}),
        json.dumps({"a": "\t\n\r\b\f/"}),
    ]

    def test_every_cut_of_every_reply_is_truncated(self):
        for reply in self.REPLIES:
            for n in range(1, len(reply)):
                with self.subTest(cut=reply[max(0, n - 10):n]):
                    with self.assertRaises(ir.InterpreterRefusal) as caught:
                        ir.decode_reply(reply[:n], truncated=False)
                    self.assertEqual(caught.exception.kind, "truncated")
                    self.assertTrue(ir.is_json_prefix(reply[:n]))

    def test_a_cut_followed_by_white_space_is_still_truncated(self):
        self.assertTrue(ir.is_json_prefix('{"a": [1, 2 \n  '))
        self.assertTrue(ir.is_json_prefix('{"a": "x\\u00'))
        self.assertTrue(ir.is_json_prefix('{"a": tr '))  # trailing white space is set aside (s2)

    def test_what_no_completion_can_repair_is_not_a_prefix(self):
        for bad in ['{"a": 1 x', '{"a": tx', '{"a": 01', '{"a": "\\x', '{"a"} ', '{"a": "\x01', '[1,]', '{,',
                    '[nul l', '{"a": tr x', '{"a": "\\u12g', '{"a": 1}}', '{"a": 1}', '{"a": NaN', '{"a": .5',
                    '{"a": 1.e', '{"a": --1', '[1 2']:
            with self.subTest(text=bad):
                self.assertFalse(ir.is_json_prefix(bad))


class EnvelopeTests(HarnessCase):
    def test_f4_each_brace_is_tried(self):
        for prose in ("Here is {the} trace: ", "{a} {b} {c}: ", "x { y ", "{\"unclosed\": } "):
            with self.subTest(prose=prose):
                self.refused(prose + json.dumps(good()), "extra_text")

    def test_f4_a_reply_with_no_object_after_the_prose_stays_not_json(self):
        self.refused("Here is {the} trace, sorry, I ran out of ideas", "not_json")

    def test_f5_family_entries(self):
        self.refused(edited(lambda d: d["moves"][0].update(families=["anthropic", "openai"])), "family_mismatch")
        self.refused(edited(lambda d: d["moves"][0].update(families=["anthropic", 3])), "bad_envelope")
        self.refused(edited(lambda d: d["moves"][0].update(families=["anthropic"] * 3)), "trace_invalid")


class BillingTests(HarnessCase):
    """s4: every attempt says whether its cost is known; transport exceptions are refused, not retried."""

    def run_seq(self, *responses, adapter=ad.AnthropicMessagesAdapter):
        from specatom_hs import interpreter_harness as hz
        from tests.test_h2_4_harness_adversarial import PATH, SRC
        self.transport = Sequence(*responses)
        return hz.run_interpreter(
            source_bytes=SRC, source_path=PATH, adapter=adapter(self.transport),
            settings=ad.SamplingSettings(model="test-model", max_output_tokens=4000),
            clock=lambda: 0.0, sleep=lambda s: None)

    def attempts(self, result):
        return [(a["status"], a["billing"]) for a in result.record["attempts"]]

    def test_transport_exception_is_not_retried_even_with_retries_left(self):
        result = self.run_seq(http.client.IncompleteRead(b"partial"), anthropic(json.dumps(good())))
        self.assertEqual(result.refusal.kind, "transport_exception")
        self.assertEqual(len(self.transport.requests), 1)
        self.assertEqual(self.attempts(result), [(None, "unknown")])
        self.assertTrue(result.record["attempts"][0]["error"].startswith("exception: IncompleteRead"))
        self.assertIsNone(result.record["outcome"]["coverage"])

    def test_retried_status_is_not_billed_and_the_reply_is_reported(self):
        result = self.run_seq(ad.TransportResponse(503, {}), anthropic(json.dumps(good())))
        self.assertIsNone(result.refusal)
        self.assertEqual(self.attempts(result), [(503, "not_billed"), (200, "reported")])
        self.assertEqual(result.record["totals"]["unknown_billing_calls"], 0)

    def test_fatal_status_is_not_billed(self):
        result = self.run_seq(ad.TransportResponse(400, {"error": "bad"}))
        self.assertEqual(result.refusal.kind, "transport_error")
        self.assertEqual(self.attempts(result), [(400, "not_billed")])

    def test_timeout_is_unknown_and_retried(self):
        result = self.run_seq(socket.timeout(), anthropic(json.dumps(good())))
        self.assertIsNone(result.refusal)
        self.assertEqual(self.attempts(result), [(None, "unknown"), (200, "reported")])
        self.assertEqual(result.record["totals"]["unknown_billing_calls"], 1)

    def test_malformed_body_and_missing_usage_are_unknown(self):
        result = self.run_seq(ad.TransportResponse(200, {"content": "no"}))
        self.assertEqual(result.refusal.kind, "provider_reply_malformed")
        self.assertEqual(self.attempts(result), [(200, "unknown")])
        body = anthropic(json.dumps(good())).body
        del body["usage"]
        result = self.run_seq(ad.TransportResponse(200, body))
        self.assertEqual(result.refusal.kind, "usage_unreported")
        self.assertEqual(self.attempts(result), [(200, "unknown")])

    def test_an_error_in_our_own_parsing_is_not_called_a_transport_exception(self):
        class Broken(ad.AnthropicMessagesAdapter):
            def _parse(self, body):
                raise KeyError("our bug")
        with self.assertRaises(KeyError):
            self.run_seq(anthropic(json.dumps(good())), adapter=Broken)

    def test_keyboard_interrupt_is_not_caught(self):
        with self.assertRaises(KeyboardInterrupt):
            self.run_seq(KeyboardInterrupt())


class CoverageTests(unittest.TestCase):
    SRC = b"[id:A] first\n\nsecond line\n[id:B] [id:C] third\n"

    def moves(self, *spans):
        return [{"span": {"start": a, "end": b}} for a, b in spans]

    def test_partial_and_full(self):
        self.assertEqual(tc.coverage(self.SRC, self.moves((0, 5))), {
            "clauses_total": 3, "clauses_untouched": ["B", "C"], "clauses_untouched_share": "0.667",
            "lines_total": 3, "lines_untouched": 2, "lines_touched_share": "0.333"})
        full = tc.coverage(self.SRC, self.moves((0, 12), (14, 25), (26, 45)))
        self.assertEqual((full["clauses_untouched"], full["clauses_untouched_share"], full["lines_untouched"],
                          full["lines_touched_share"]), ([], "0.000", 0, "1.000"))

    def test_share_rounds_half_up_and_empty_source_has_none(self):
        src = b"a\nb\nc\nd\ne\nf\ng\nh\n"  # 1 of 8 = 0.125
        self.assertEqual(tc.coverage(src, self.moves((0, 1)))["lines_touched_share"], "0.125")
        src = b"\n".join([b"x"] * 16)  # 1 of 16 = 0.0625 -> 0.063
        self.assertEqual(tc.coverage(src, self.moves((0, 1)))["lines_touched_share"], "0.063")
        self.assertIsNone(tc.coverage(b"\n \n", [])["lines_touched_share"])
        self.assertIsNone(tc.coverage(src, [])["clauses_untouched_share"])  # no marked clause


class JoinFixTests(JoinCase):
    def test_f1_case_and_order_only_are_surface(self):
        self.join(side([ground(), hole("h", alternatives=("Guests", "banned  users"))]),
                  side([ground(), hole("h", alternatives=("banned users", "guests"))]))
        self.assertEqual(self.levels("h"), {"reading.alternatives": "surface"})

    def test_f1_replaced_and_added_entries_are_structural(self):
        for other in (("guests", "robots"), ("guests", "banned users", "robots"), ("guests", "GUESTS")):
            with self.subTest(other=other):
                self.join(side([ground(), hole("h")]), side([ground(), hole("h", alternatives=other)]))
                self.assertEqual(self.levels("h"), {"reading.alternatives": "structural"})
                self.assertFalse(self.pair("h")["wording_only"])

    def test_f2_identical_holes_told_apart_by_their_dependents(self):
        self.join(side([ground(), hole("p"), hole("q"), scope("s", deps=["p"])]),
                  side([ground(), hole("y"), hole("x"), scope("s", deps=["y"])]))
        self.assertEqual([p["status"] for p in self.doc["pairs"]], ["agreed"] * 4)

    def test_f2_chain_of_identical_moves(self):
        self.join(side([ground(), hole("h1", deps=["g1"]), hole("h2", deps=["h1"]), hole("h3")]),
                  side([ground(), hole("z", deps=["g1"]), hole("y", deps=["z"]), hole("x")]))
        self.assertEqual([p["status"] for p in self.doc["pairs"]], ["agreed"] * 4)

    def test_f2_a_real_dependency_difference_still_shows(self):
        self.join(side([ground(), hole("p", deps=["g1"]), hole("q")]),
                  side([ground(), hole("y"), hole("x")]))
        self.assertEqual(sorted(p["status"] for p in self.doc["pairs"]), ["agreed", "agreed", "divergent"])


if __name__ == "__main__":
    unittest.main()
