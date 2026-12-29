"""H2.3a: live transport, spending guard, run and report scripts. Local fake server only, $0."""

import ast
import copy
import io
import json
import os
import pickle
import random
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from specatom_hs import h2_3_plan as plan
from specatom_hs import h2_3_report as report
from specatom_hs import h2_3_run as run
from specatom_hs import live_transport as lt
from specatom_hs import spend_guard as sg
from specatom_hs.h2_3_fake_server import FakeProvider
from specatom_hs.interpreter_adapters import TransportFailure, TransportRequest, TransportResponse
from specatom_hs.trace_join import join_traces

ROOT = Path(__file__).resolve().parents[1]
KEY = "planted-" + "FAKE-" + "0123456789abcdef"
API = {"anthropic": "anthropic.messages", "openai": "openai.chat_completions"}
PAYLOAD = {"model": "m", "max_tokens": 1000, "system": "s" * 100, "messages": [{"role": "user", "content": "u" * 100}]}
PRICES = sg.Prices("2", "10")
WORST = 2 * 400 + 10 * 1000


def request(api="anthropic.messages"):
    return TransportRequest(api, PAYLOAD, 5)


class Inner:
    kind = "synthetic"

    def __init__(self, action):
        self.action, self.calls = action, 0

    def __call__(self, req):
        self.calls += 1
        return self.action()


def ok(used=(100, 200)):
    return TransportResponse(200, {"usage": {"input_tokens": used[0], "output_tokens": used[1]}})


class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.key = self.tmp / "key"
        self.key.write_text(KEY + "\n")
        self.dir = self.tmp / "out"
        patcher = mock.patch.object(run, "SLEEP", lambda s: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def ledger(self, limit=3 * WORST):
        return sg.Ledger(self.dir, limit, PRICES, sg.SafeWriter([KEY.encode()]))

    def start(self, fp, *extra, provider="anthropic", limit="9", out=None):
        text = io.StringIO()
        code = run.main(["--provider", provider, "--key-file", str(self.key), "--limit", limit, "--out",
                         str(out or self.dir), "--base-url", fp.base_url, *extra], out=text)
        return code, text.getvalue()

    def report(self, *extra):
        text = io.StringIO()
        return report.main(["--out", str(self.dir), *extra], out=text), text.getvalue()


class DryRunTests(Temp):
    def test_nine_calls_and_report_for_both_providers(self):
        for provider in ("anthropic", "openai"):
            with self.subTest(provider=provider), FakeProvider(KEY.encode()) as fp:
                self.dir = self.tmp / provider
                code, text = self.start(fp, provider=provider)
                self.assertEqual((code, len(fp.calls)), (0, 1))
                self.assertIn("reply size: ", text)
                self.assertIn("new estimate for the other 8 slots", text)
                self.assertIn("stopped after the first call", text)
                code, text = self.start(fp, provider=provider)
                self.assertEqual((code, len(fp.calls)), (0, 1), "no call without --continue")
                code, text = self.start(fp, "--continue", provider=provider)
                self.assertEqual((code, len(fp.calls)), (0, 9))
                self.assertEqual([c["doc"] for c in fp.calls], [d for d, _ in plan.ORDER])
                self.assertTrue(all(c["auth_ok"] for c in fp.calls))
                self.start(fp, "--continue", provider=provider)
                self.assertEqual(len(fp.calls), 9, "a finished run calls nothing")
                code, text = self.report()
                self.assertEqual(code, 0)
                self.assertIn("Validity rate 9/9", text)
                heads = [line for line in text.splitlines() if line.startswith("## ")]
                self.assertTrue(heads and all(h.endswith("[SYNTHETIC]") for h in heads))
                data = json.loads((self.dir / "report.synthetic.json").read_text())
                self.assertEqual(data["classes_by_rule"], {"model wrong": 0, "hand trace wrong": 6, "both defensible": 9})
                self.assertEqual((len(data["against_hand"]), len(data["repeats"])), (9, 9))

    def test_estimate_matches_the_measured_sizes(self):
        with FakeProvider(KEY.encode()) as fp:
            self.start(fp)
        first = json.loads((self.dir / "first_call.json").read_text())
        rec = json.loads((self.dir / "slots/01_greeting-r1/a1/run.json").read_text())["record"]
        self.assertEqual(first["output_tokens"], rec["totals"]["output_tokens"])
        self.assertEqual(first["reply_bytes"], (self.dir / "slots/01_greeting-r1/a1/reply.synthetic.txt").stat().st_size)
        low = 8 * (10 * first["output_tokens"] + 2 * first["input_tokens"])
        self.assertTrue(low <= first["estimate_rest_micro"] <= low * 1.1)

    def test_wrong_key_stops_and_a_bad_reply_does_not(self):
        with FakeProvider(KEY.encode()) as fp:
            self.start(fp)
            fp.plan("no_usage", "status_403")
            code, text = self.start(fp, "--continue")
            self.assertEqual((code, len(fp.calls)), (5, 3))
            self.assertIn("transport_error status 403", text)

    def test_refused_arguments(self):
        inside = ROOT / "no-such-key"
        cases = [(["--limit", "9.01"], "over the plan"), (["--output-price", "1"], "undercount"),
                 (["--key-file", str(inside)], "inside the repository"),
                 (["--base-url", "https://example.org"], "base URL"),
                 (["--base-url", "http://127.0.0.1.example.org"], "base URL")]
        with FakeProvider(KEY.encode()) as fp:
            for extra, words in cases:
                with self.subTest(extra=extra):
                    code, text = self.start(fp, *extra)
                    self.assertEqual(code, 2)
                    self.assertIn(words, text)
            self.assertEqual(fp.calls, [])

    def test_settings_cannot_change_in_a_started_directory(self):
        with FakeProvider(KEY.encode()) as fp:
            self.start(fp)
            with self.assertRaises(SystemExit):
                self.start(fp, "--continue", limit="8")
            self.assertEqual(len(fp.calls), 1)


class GuardTests(Temp):
    def test_limit_reached(self):
        inner = Inner(lambda: ok((400, 1000)))
        with self.ledger(limit=2 * WORST) as led:
            guarded = sg.GuardedTransport(inner, led, "s/a1")
            guarded(request()), guarded(request())
            with self.assertRaises(TransportFailure) as caught:
                guarded(request())
            self.assertFalse(caught.exception.retryable)
            self.assertEqual((inner.calls, led.counted()), (2, 2 * WORST))

    def test_run_stops_at_the_limit(self):
        with FakeProvider(KEY.encode()) as fp:
            code, _ = self.start(fp, limit="0.5")
            self.assertEqual((code, len(fp.calls)), (4, 0))
            self.dir = self.tmp / "second"
            fp.plan("no_usage", "no_usage", "no_usage")
            self.assertEqual(self.start(fp, limit="1.4")[0], 0)
            code, text = self.start(fp, "--continue", limit="1.4")
            self.assertEqual((code, len(fp.calls)), (4, 2))
            self.assertIn("budget_stop", text)

    def test_unknown_billing_counts_at_worst_case(self):
        def boom(exc):
            def action():
                raise exc
            return action
        cases = {"no usage": lambda: TransportResponse(200, {}), "server error": lambda: TransportResponse(503, {}),
                 "timeout": boom(TransportFailure(retryable=True, detail="timeout")), "bug": boom(RuntimeError("x")),
                 "kill": boom(KeyboardInterrupt())}
        for name, action in cases.items():
            self.dir = self.tmp / name
            with self.subTest(name), self.ledger() as led:
                try:
                    sg.GuardedTransport(Inner(action), led, "s/a1")(request())
                except BaseException:
                    pass
                self.assertEqual(led.counted(), WORST)
        self.dir = self.tmp / "refused"
        with self.ledger() as led:
            sg.GuardedTransport(Inner(lambda: TransportResponse(400, {})), led, "s/a1")(request())
            self.assertEqual(led.counted(), 0)

    def crash(self, where):
        code = f"""
import os, sys
sys.path.insert(0, {str(ROOT / 'src')!r})
from pathlib import Path
from specatom_hs import spend_guard as sg
from specatom_hs.interpreter_adapters import TransportRequest, TransportResponse
class Inner:
    kind = 'synthetic'
    def __call__(self, r):
        if {where!r} == 'during': os._exit(9)
        return TransportResponse(200, {{'usage': {{'input_tokens': 1, 'output_tokens': 1}}, 'paid': 'reply'}})
if {where!r} == 'after':
    sg.Ledger.settle = lambda *a, **k: os._exit(9)
with sg.Ledger(Path({str(self.dir)!r}), {WORST + 100}, sg.Prices('2', '10'), sg.SafeWriter()) as led:
    sg.GuardedTransport(Inner(), led, 's/a1')(TransportRequest('anthropic.messages', {PAYLOAD!r}, 5))
"""
        self.assertEqual(subprocess.run([sys.executable, "-c", code], timeout=60).returncode, 9)

    def test_crash_between_call_and_record(self):
        for where in ("during", "after"):
            self.dir = self.tmp / where
            with self.subTest(where):
                self.crash(where)
                inner = Inner(ok)
                with self.ledger(limit=WORST + 100) as led:  # the lock died with the process
                    self.assertEqual(led.counted(), WORST)
                    with self.assertRaises(TransportFailure):
                        sg.GuardedTransport(inner, led, "s/a2")(request())
                self.assertEqual(inner.calls, 0)
        self.assertIn("paid", (self.tmp / "after/bodies/c001.json").read_text(), "the paid reply is kept")

    def test_restart_after_a_crash_tries_the_slot_once_more(self):
        with FakeProvider(KEY.encode()) as fp:
            real = sg.SafeWriter.write_json

            def die(writer, path, value):
                if path.name == "run.json":
                    raise KeyboardInterrupt
                real(writer, path, value)
            for n in (1, 2):
                with mock.patch.object(sg.SafeWriter, "write_json", die), self.assertRaises(KeyboardInterrupt):
                    self.start(fp, "--continue")
                self.assertEqual(len(fp.calls), n)
            code, text = self.start(fp, "--continue")
            self.assertEqual((code, len(fp.calls)), (5, 2), "never a third time, and no other slot runs")
            code, text = self.report()
            self.assertIn("| 01_greeting-r1/a1 |", text)
            self.assertIn("in 2 calls", text)

    def test_interrupted_first_slot_is_measured_before_anything_else(self):
        (self.dir / "slots/01_greeting-r1/a1").mkdir(parents=True)
        with FakeProvider(KEY.encode()) as fp:
            code, text = self.start(fp, "--continue")
            self.assertEqual((code, len(fp.calls)), (0, 1))
            self.assertIn("stopped after the first call", text)

    def test_torn_last_line(self):
        with self.ledger() as led:
            sg.GuardedTransport(Inner(ok), led, "s/a1")(request())
            spent = led.counted()
        path = self.dir / "ledger.jsonl"
        whole = path.read_bytes()
        path.write_bytes(whole + b'{"event": "reserve", "ca')
        with self.ledger() as led:
            self.assertEqual(led.counted(), spent)
            self.assertEqual(path.read_bytes(), whole)
        path.write_bytes(whole[:-5])  # torn settle: the reserve counts at its worst case
        with self.ledger() as led:
            self.assertEqual(led.counted(), WORST)

    def test_unwritable_record_stops_without_a_retry(self):
        real = sg.SafeWriter.write_json

        def full(writer, path, value):
            if path.parent.name == "bodies":
                raise OSError(28, "no space")
            real(writer, path, value)
        with FakeProvider(KEY.encode()) as fp:
            self.start(fp)
            with mock.patch.object(sg.SafeWriter, "write_json", full):
                code, text = self.start(fp, "--continue")
            self.assertEqual((code, len(fp.calls)), (5, 2))
            self.assertIn("transport_exception", text)

    def test_two_runs_at_once(self):
        with FakeProvider(KEY.encode()) as fp:
            with self.ledger():
                code, text = self.start(fp)
                self.assertEqual((code, fp.calls), (3, []))
                self.assertIn("nothing was called", text)
            gate, codes = threading.Barrier(2), []

            def go():
                gate.wait()
                codes.append(self.start(fp)[0])
            threads = [threading.Thread(target=go) for _ in range(2)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            self.assertEqual(len(fp.calls), 1)
            self.assertIn(0, codes)
            self.assertTrue(set(codes) <= {0, 3})

    def test_no_sequence_of_outcomes_passes_the_limit(self):
        rng = random.Random(23)
        for n in range(25):
            self.dir, billed = self.tmp / f"seq{n}", 0
            limit = rng.randrange(0, 6 * WORST)

            def action():
                nonlocal billed
                used = (rng.randint(0, 400), rng.randint(0, 1000))
                how = rng.choice(("reported", "no usage", "raise", "status"))
                if how == "status":
                    return TransportResponse(429, {})
                billed += PRICES.micro(*used)
                if how == "raise":
                    raise TransportFailure(retryable=True, detail="reset")
                return ok(used) if how == "reported" else TransportResponse(200, {})
            for _ in range(12):
                with self.ledger(limit) as led:  # every call after a restart
                    try:
                        sg.GuardedTransport(Inner(action), led, "s/a1")(request())
                    except TransportFailure:
                        pass
                    self.assertLessEqual(billed, led.counted())
                    self.assertLessEqual(led.counted(), limit)

    def test_money_is_exact(self):
        self.assertEqual(sg.Prices("0.1", "0.3").micro(1, 1), 1)
        self.assertEqual(sg.micro_from_dollars("0.0000019"), 1)
        self.assertEqual(sg.dollars(9_000_001), "9.000001")


class KeyTests(Temp):
    def everything(self):
        return b"".join(str(p).encode() + p.read_bytes() for p in self.tmp.rglob("*") if p.is_file() and p != self.key)

    def test_planted_key_reaches_no_output(self):
        for provider in API:
            for behaviour in ("echo_key", "status_400", "status_500", "hang_up", "no_usage"):
                with self.subTest(provider=provider, behaviour=behaviour), FakeProvider(KEY.encode()) as fp:
                    self.dir = self.tmp / f"{provider}-{behaviour}"
                    fp.plan(behaviour, behaviour, behaviour)
                    with mock.patch("sys.stderr", io.StringIO()) as err:
                        _, text = self.start(fp, provider=provider)
                        _, table = self.report()
                    self.assertTrue(fp.calls and all(c["auth_ok"] for c in fp.calls))
                    self.assertNotIn(KEY, text + table + err.getvalue())
                    if behaviour == "echo_key":
                        self.assertIn(lt.REMOVED.encode(), self.everything())
        self.assertNotIn(KEY.encode(), self.everything())

    def test_wrong_key_is_not_echoed(self):
        with FakeProvider(b"another-key-entirely") as fp:
            _, text = self.start(fp)
        self.assertNotIn(KEY.encode(), self.everything() + text.encode())
        self.assertIn(b"authentication_error", self.everything())

    def test_transport_object_and_errors_hide_the_key(self):
        t = lt.LiveTransport("openai.chat_completions", self.key, "http://127.0.0.1:9")
        self.assertNotIn(KEY, repr(t) + str(t))
        with self.assertRaises(TypeError):
            pickle.dumps(t)
        with mock.patch.object(t._opener, "open", side_effect=ValueError(f"bad header {KEY}")):
            with self.assertRaises(lt.LiveTransportError) as caught:
                t(request("openai.chat_completions"))
        self.assertEqual(str(caught.exception), "ValueError")
        for bad in ("", "short", KEY + "\n" + KEY, KEY + "\u00e9"):
            self.key.write_text(bad)
            with self.assertRaises(lt.CredentialError) as caught:
                lt.read_credential(self.key)
            self.assertNotIn(KEY, str(caught.exception))

    def test_writer_refuses_the_key(self):
        for key in (KEY, 'quote"and\\slash-0123456789'):
            writer = sg.SafeWriter([key.encode()])
            with self.assertRaises(sg.SecretLeak) as caught:
                writer.write_json(self.tmp / "x.json", {"a": key})
            self.assertNotIn(key, str(caught.exception))
            self.assertFalse((self.tmp / "x.json").exists())

    def test_redirect_is_not_followed(self):
        with FakeProvider(KEY.encode()) as fp:
            real = fp._send
            with mock.patch.object(fp, "_send", lambda h, s, b: (h.send_response(302), h.send_header(
                    "location", fp.base_url + "/elsewhere"), h.send_header("content-length", "0"), h.end_headers())):
                response = lt.LiveTransport("anthropic.messages", self.key, fp.base_url)(request())
            self.assertEqual((response.status, len(fp.calls)), (302, 1))
            self.assertIsNotNone(real)

    def test_kind_follows_the_address(self):
        self.assertEqual(lt.LiveTransport("anthropic.messages", self.key).kind, "live")
        self.assertEqual(lt.LiveTransport("anthropic.messages", self.key, "http://localhost:1").kind, "synthetic")

    def test_key_is_not_in_the_repository(self):
        found = subprocess.run(["git", "-C", str(ROOT), "grep", "-lF", KEY], capture_output=True, text=True)
        self.assertEqual(found.stdout, "")


class SeparationTests(unittest.TestCase):
    def imports(self, path):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                yield from (a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                yield from [node.module or ""] + [a.name for a in node.names]

    def test_only_the_run_command_imports_the_live_transport(self):
        users = [p.name for folder in ("src/specatom_hs", "tests", "scripts") for p in (ROOT / folder).glob("*.py")
                 if any("live_transport" in name for name in self.imports(p))]
        self.assertEqual(sorted(users), ["h2_3_run.py", Path(__file__).name])

    def test_report_loads_no_network_code(self):
        code = ("import sys; sys.path.insert(0, 'src'); import specatom_hs.h2_3_report; "
                "print([m for m in ('urllib.request', 'http.client', 'specatom_hs.live_transport') if m in sys.modules])")
        base = code.replace("h2_3_report", "interpreter_harness")
        got = [subprocess.run([sys.executable, "-c", c], cwd=ROOT, capture_output=True, text=True).stdout for c in (code, base)]
        self.assertEqual(got[0], got[1])
        self.assertNotIn("live_transport", got[0])


class ReportTests(Temp):
    def filled(self):
        with FakeProvider(KEY.encode()) as fp:
            self.start(fp)
            self.start(fp, "--continue")

    def test_report_makes_no_network_call(self):
        self.filled()

        def boom(*a, **k):
            raise AssertionError("network call attempted")
        with mock.patch.object(socket, "socket", boom), mock.patch.object(socket, "create_connection", boom), \
                mock.patch.object(socket, "getaddrinfo", boom):
            self.assertEqual(self.report()[0], 0)

    def test_live_and_synthetic_are_labelled_and_never_mixed(self):
        self.filled()
        path = self.dir / "slots/02_task_list-r2/a1/run.json"
        run_doc = json.loads(path.read_text())
        path.write_text(json.dumps({**run_doc, "kind": "live"}))
        code, text = self.report()
        self.assertEqual(code, 1)
        self.assertIn("never mixed", text)
        for word in ("live", "synthetic"):
            self.assertIn(word.upper(), report.LABEL[word])
        self.assertIn("[LIVE]", "\n".join(report._table("Slots", "live", ["a"], [["b"]])))

    def test_reader_can_only_move_towards_model_wrong(self):
        self.filled()
        notes = self.tmp / "notes.json"
        item = "01_greeting-r1:R-GREET-1|R-GREET-1"
        good = {"kind": "model_wrong", "slot": "01_greeting-r1", "item": item, "source_quote": "Greeting", "reason": "r"}
        notes.write_text(json.dumps([good]))
        self.assertEqual(self.report("--notes", str(notes))[0], 0)
        data = json.loads((self.dir / "report.synthetic.json").read_text())
        self.assertEqual((data["classes_by_rule"]["model wrong"], data["classes_after_reading"]["model wrong"]), (0, 1))
        for bad in ({"kind": "hand_trace_wrong"}, {"source_quote": "not in the document"}, {"item": "x"},
                    {"kind": "schema_too_narrow", "reply_quote": "moves"}):
            with self.subTest(bad):
                notes.write_text(json.dumps([{**good, **bad}]))
                self.assertEqual(self.report("--notes", str(notes))[0], 1)


class ClassTests(unittest.TestCase):
    """Rules D1 to D5, on hand traces altered in one place."""

    def classes(self, doc, change):
        src = (ROOT / plan.source_path(doc)).read_bytes()
        hand, ledger = (json.loads((report.LEGACY / f"{doc}.{p}.json").read_text()) for p in ("trace", "ledger"))
        model = copy.deepcopy(hand)
        model["moves"] = change({m["move_id"]: m for m in model["moves"]})
        model["trace_id"] = "trace-model"
        with mock.patch("specatom_hs.trace_join.it.validate_trace"):
            join = join_traces(src, (model, ledger), (hand, ledger))
        return {(c["model_move"], c["hand_move"]): (c["rule"], c["class"]) for c in report.classify(join, model, hand)}

    @staticmethod
    def edit(move_id, **fields):
        def change(moves):
            moves[move_id].update(fields)
            return list(moves.values())
        return change

    HOLE = {"sink": "hole", "settlement": {"hole_kind": "underdetermined"}}

    def test_disputed_moves(self):
        for doc, move, want in (("01_greeting", "R-GREET-1", ("D1", "hand trace wrong")),
                                ("03_forecast", "R-FORECAST-4", ("D1", "hand trace wrong")),
                                ("03_forecast", "R-FORECAST-1", ("D3", "both defensible"))):
            with self.subTest(move):
                self.assertEqual(self.classes(doc, self.edit(move, **self.HOLE)), {(move, move): want})

    def test_d1_when_both_are_unaligned(self):
        def change(moves):
            m = moves["R-GREET-1"]
            hole = {"move_id": "h", "move_class": "hole_declaration", "reading": {"question": "q", "alternatives": ["a"]}}
            return [moves["R-GREET-2"], {**m, **self.HOLE, **hole}, {**m, **self.HOLE, **hole, "move_id": "h2"}]
        got = self.classes("01_greeting", change)
        self.assertEqual(set(got.values()), {("D1", "hand trace wrong")})
        self.assertEqual(len(got), 3)

    def test_gap_clause_wording_and_default(self):
        def extra(clause, near):
            return lambda moves: list(moves.values()) + [
                {**moves[near], **self.HOLE, "move_id": "new", "move_class": "hole_declaration", "clause_id": clause,
                 "reading": {"question": "q", "alternatives": ["a"]}}]
        self.assertEqual(self.classes("03_forecast", extra("FORECAST-3", "R-FORECAST-3")),
                         {("new", None): ("D2", "hand trace wrong")})
        self.assertEqual(self.classes("03_forecast", extra("FORECAST-2", "R-FORECAST-2")),
                         {("new", None): ("D5", "model wrong")})
        reading = {"phrase": "earlier than the evaluation window", "evaluated_at": "other words", "alternatives": ["z"]}
        self.assertEqual(self.classes("03_forecast", self.edit("R-FORECAST-1", reading=reading)),
                         {("R-FORECAST-1",) * 2: ("D4", "both defensible")})
        self.assertEqual(self.classes("03_forecast", self.edit("R-FORECAST-1", span={"start": 152, "end": 200})),
                         {("R-FORECAST-1",) * 2: ("D5", "model wrong")})
        self.assertEqual(self.classes("03_forecast", lambda m: [v for k, v in m.items() if k != "R-FORECAST-4"]),
                         {(None, "R-FORECAST-4"): ("D5", "model wrong")})


if __name__ == "__main__":
    unittest.main()
