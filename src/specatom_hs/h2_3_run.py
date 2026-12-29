"""H2.3 run command (docs/design/h2/h2-3-run-plan.md s1-s5, s9).

    PYTHONPATH=src python3 scripts/h2-3-run.py --provider anthropic --key-file K --limit 9 --out DIR
    ... the same again with --continue after reading the first call's numbers.

The only module that joins the live transport to the harness. The harness decides every reply;
this script orders the slots, guards the money and keeps the records.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
import time
from pathlib import Path
from typing import Any, Callable, TextIO

from .h2_3_plan import DOCS, FIRST, MAX_ATTEMPTS, ORDER, PLAN_LIMIT, PLAN_PRICES, slot_name, source_path
from .interpreter_adapters import AnthropicMessagesAdapter, OpenAIChatAdapter, SamplingSettings
from .interpreter_harness import HarnessBounds, run_interpreter
from .interpreter_prompt import build_interpreter_prompt
from .live_transport import CredentialError, LiveTransport
from .spend_guard import (GuardedTransport, Ledger, Prices, RecordFailure, RunLocked, SafeWriter, SecretLeak,
                          dollars, micro_from_dollars, worst_case_micro)

ROOT = Path(__file__).resolve().parents[2]
PROVIDERS = {
    "anthropic": (AnthropicMessagesAdapter, "anthropic.messages", "claude-sonnet-5-6"),
    "openai": (OpenAIChatAdapter, "openai.chat_completions", "gpt-6.2-sol"),
}
STOP_STATUSES = (400, 401, 403, 404)
RUN_META = "plain2metta-h2.3-run-meta/v1"


SLEEP = time.sleep  # the harness's pause between transport retries; tests replace it


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Run:
    def __init__(self, args: argparse.Namespace, transport: LiveTransport, writer: SafeWriter, out: TextIO,
                 clock: Callable[[], str] = utc_now):
        self.args = args
        self.adapter_cls, self.api, model = PROVIDERS[args.provider]
        self.settings = SamplingSettings(model=model)
        self.bounds = HarnessBounds()
        self.transport = transport
        self.writer = writer
        self.outf = out
        self.clock = clock
        self.dir = Path(args.out)
        self.prices = Prices(args.input_price, args.output_price)
        self.limit = micro_from_dollars(args.limit)

    # -- output -----------------------------------------------------------------------------
    def say(self, line: str) -> None:
        self.outf.write(self.writer.text(line) + "\n")
        self.outf.flush()
        self.writer.append_line(self.dir / "run.log", {"at": self.clock(), "kind": self.transport.kind, "line": line})

    # -- state ------------------------------------------------------------------------------
    def meta(self) -> dict[str, Any]:
        return {"schema": RUN_META, "kind": self.transport.kind, "provider": self.args.provider, "api": self.api,
                "model": self.settings.model, "limit_micro": self.limit,
                "prices_per_m": {"input": self.prices.input_per_m, "output": self.prices.output_per_m},
                "order": [slot_name(d, r) for d, r in ORDER], "max_attempts": MAX_ATTEMPTS}

    def check_meta(self) -> None:
        path = self.dir / "meta.json"
        mine = self.meta()
        if path.exists():
            old = json.loads(path.read_text(encoding="utf-8"))
            if old != mine:
                diff = sorted(k for k in set(old) | set(mine) if old.get(k) != mine.get(k))
                raise SystemExit(f"out directory was started with other settings ({', '.join(diff)}); use a new --out")
        else:
            self.writer.write_json(path, mine)

    def attempts(self, ledger: Ledger, slot: str) -> tuple[int, bool]:
        """(attempts begun, done) for a slot, from the ledger and the stored run records."""
        begun = {c["slot"] for c in ledger.calls().values() if c["slot"].startswith(slot + "/")}
        begun |= {f"{slot}/{p.name}" for p in (self.dir / "slots" / slot).glob("a*") if p.is_dir()}
        done = any((self.dir / "slots" / s / "run.json").exists() for s in begun)
        return len(begun), done

    def prompt_and_worst(self, doc: str) -> tuple[bytes, int]:
        src = (ROOT / source_path(doc)).read_bytes()
        prompt = build_interpreter_prompt(src, source_path(doc), self.adapter_cls.family)
        req = self.adapter_cls(self.transport).build_request(prompt, self.settings, self.bounds.max_call_s)
        return src, worst_case_micro(req.payload, self.prices)

    # -- one slot ---------------------------------------------------------------------------
    def run_slot(self, ledger: Ledger, doc: str, repeat: int, attempt: int) -> dict[str, Any]:
        slot = slot_name(doc, repeat)
        key = f"{slot}/a{attempt}"
        sdir = self.dir / "slots" / slot / f"a{attempt}"
        sdir.mkdir(parents=True, exist_ok=True)   # marks the attempt as begun, even before a call
        src, _ = self.prompt_and_worst(doc)
        guarded = GuardedTransport(self.transport, ledger, key)
        result = run_interpreter(source_bytes=src, source_path=source_path(doc),
                                 adapter=self.adapter_cls(guarded), settings=self.settings, bounds=self.bounds,
                                 sleep=SLEEP)
        kind = self.transport.kind
        if result.reply_text is not None:
            self.writer.write(sdir / f"reply.{kind}.txt", result.reply_text.encode("utf-8", "surrogatepass"))
        if result.trace is not None:
            self.writer.write_json(sdir / f"trace.{kind}.json", result.trace)
            self.writer.write_json(sdir / f"ledger.{kind}.json", result.ledger)
        record = {"kind": kind, "slot": slot, "attempt": attempt, "document": doc, "repeat": repeat,
                  "ledger_calls": guarded.call_ids, "record": result.record}
        self.writer.write_json(sdir / "run.json", record)   # last: its presence means the slot is done
        refusal = result.refusal.to_dict() if result.refusal else None
        self.say(f"{key}: {'trace ' + result.trace['trace_id'] if result.trace else 'refusal ' + refusal['kind']}"
                 f"; calls {len(guarded.call_ids)}; counted {dollars(ledger.counted())} of {dollars(self.limit)}")
        return record

    def first_call_report(self, ledger: Ledger, record: dict[str, Any]) -> None:
        rec = record["record"]
        sdir = self.dir / "slots" / record["slot"] / f"a{record['attempt']}"
        reply = sdir / f"reply.{record['kind']}.txt"
        size = reply.stat().st_size if reply.exists() else None
        last = rec["attempts"][-1] if rec["attempts"] else {}
        i1, o1 = last.get("input_tokens"), last.get("output_tokens")
        b1 = len(self.prompt_text_bytes(FIRST[0]))
        call_worst = {d: self.prompt_and_worst(d)[1] for d in DOCS}
        rest = ORDER[1:]
        worst_rest = sum(call_worst[d] * self.bounds.max_calls for d, _ in rest)
        lines = [f"first call done ({record['kind']}): outcome {rec['outcome']['kind']}"
                 + (f" {rec['outcome']['refusal']['kind']}" if rec['outcome']['refusal'] else ""),
                 f"reply size: {size} bytes; tokens in {i1}, out {o1}",
                 f"counted so far: {dollars(ledger.counted())} of limit {dollars(self.limit)}"]
        estimate = None
        if isinstance(i1, int) and isinstance(o1, int):
            estimate = sum(self.prices.micro(-(-i1 * len(self.prompt_text_bytes(d)) // b1), o1) for d, _ in rest)
            lines.append(f"new estimate for the other {len(rest)} slots (one call each, measured sizes): "
                         f"{dollars(estimate)}; total {dollars(ledger.counted() + estimate)}")
        else:
            lines.append("no new estimate: the provider did not report token counts")
        lines.append(f"worst case for the other {len(rest)} slots ({self.bounds.max_calls} calls each): "
                     f"{dollars(worst_rest)}; the guard stops before the limit either way")
        lines.append("stopped after the first call; run again with --continue to go on")
        for line in lines:
            self.say(line)
        self.writer.write_json(self.dir / "first_call.json", {
            "kind": record["kind"], "reply_bytes": size, "input_tokens": i1, "output_tokens": o1,
            "counted_micro": ledger.counted(), "estimate_rest_micro": estimate, "worst_rest_micro": worst_rest})

    def prompt_text_bytes(self, doc: str) -> bytes:
        src = (ROOT / source_path(doc)).read_bytes()
        prompt = build_interpreter_prompt(src, source_path(doc), self.adapter_cls.family)
        return "".join(m.content for m in prompt.messages).encode("utf-8")

    # -- the whole run ----------------------------------------------------------------------
    def execute(self) -> int:
        with Ledger(self.dir, self.limit, self.prices, self.writer, clock=self.clock,
                    kind=self.transport.kind) as ledger:
            self.check_meta()
            first_begun, first_done = self.attempts(ledger, slot_name(*FIRST))
            if not first_done:  # also after an interruption: nothing else runs before call 1 is measured
                if first_begun >= MAX_ATTEMPTS:
                    self.say(f"{slot_name(*FIRST)}: interrupted {first_begun} times; the operator looks first")
                    return 5
                record = self.run_slot(ledger, *FIRST, attempt=first_begun + 1) if self.fits_slot(ledger, FIRST[0]) else None
                if record is None:
                    self.say("budget_stop: the first slot's worst case does not fit under the limit")
                    return 4
                self.first_call_report(ledger, record)
                return 0
            if not self.args.cont:
                self.say("the first call is already done; nothing is called without --continue")
                return 0
            for doc, repeat in ORDER:
                slot = slot_name(doc, repeat)
                begun, done = self.attempts(ledger, slot)
                if done:
                    continue
                if begun >= MAX_ATTEMPTS:
                    self.say(f"{slot}: interrupted {begun} times; not tried again")
                    continue
                if begun:
                    self.say(f"{slot}: attempt {begun} was interrupted; its money stays counted; trying once more")
                if not self.fits_slot(ledger, doc):
                    self.say(f"budget_stop before {slot}: counted {dollars(ledger.counted())}, slot worst case "
                             f"{dollars(self.prompt_and_worst(doc)[1] * self.bounds.max_calls)}, "
                             f"limit {dollars(self.limit)}")
                    return 4
                record = self.run_slot(ledger, doc, repeat, attempt=begun + 1)
                stop = self.stop_reason(record["record"])
                if stop:
                    self.say(f"run stopped after {slot}: {stop}; the operator looks first")
                    return 5
            self.say("all slots done")
            return 0

    def fits_slot(self, ledger: Ledger, doc: str) -> bool:
        return ledger.fits(self.prompt_and_worst(doc)[1] * self.bounds.max_calls)

    @staticmethod
    def stop_reason(rec: dict[str, Any]) -> str | None:
        refusal = rec["outcome"]["refusal"]
        if not refusal:
            return None
        if refusal["kind"] == "transport_exception":
            return "transport_exception"
        if refusal["kind"] == "transport_error" and refusal.get("detail", "").startswith("spending guard"):
            return "spending guard refused a call"
        status = rec["attempts"][-1].get("status") if rec["attempts"] else None
        if refusal["kind"] == "transport_error" and status in STOP_STATUSES:
            return f"transport_error status {status}"
        return None


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="h2-3-run", description="H2.3: the first real interpreter run")
    p.add_argument("--provider", required=True, choices=sorted(PROVIDERS))
    p.add_argument("--key-file", required=True, help="file holding the provider key (never printed or stored)")
    p.add_argument("--limit", required=True, help=f"spending limit in US dollars, at most {PLAN_LIMIT}")
    p.add_argument("--out", required=True, help="out directory: records, ledger, lock")
    p.add_argument("--continue", dest="cont", action="store_true", help="go on after the first call")
    p.add_argument("--input-price", default=PLAN_PRICES[0], help="dollars per 1M input tokens; not below the plan's")
    p.add_argument("--output-price", default=PLAN_PRICES[1], help="dollars per 1M output tokens; not below the plan's")
    p.add_argument("--base-url", default=None, help="fake server URL for a dry run; its records are synthetic")
    return p


def main(argv: list[str] | None = None, out: TextIO = sys.stdout, clock: Callable[[], str] = utc_now) -> int:
    args = parser().parse_args(argv)
    if micro_from_dollars(args.limit) > micro_from_dollars(PLAN_LIMIT):
        out.write(f"limit {args.limit} is over the plan's {PLAN_LIMIT} dollars; refused\n")
        return 2
    if any(micro_from_dollars(given) < micro_from_dollars(plan)
           for given, plan in zip((args.input_price, args.output_price), PLAN_PRICES)):
        out.write("a price below the plan's would let the guard undercount; refused\n")
        return 2
    if ROOT in Path(args.key_file).resolve().parents:
        out.write("the key file is inside the repository; move it out first\n")
        return 2
    _, api, _ = PROVIDERS[args.provider]
    try:
        transport = LiveTransport(api, args.key_file, base_url=args.base_url)
    except CredentialError as exc:
        out.write(f"key file: {exc}\n")
        return 2
    except ValueError as exc:
        out.write(f"{exc}\n")
        return 2
    writer = SafeWriter([transport.secret_bytes()])
    try:
        return Run(args, transport, writer, out, clock).execute()
    except RunLocked as exc:
        out.write(f"{exc}; nothing was called\n")
        return 3
    except SecretLeak as exc:
        out.write(f"stopped: {exc}\n")
        return 6
    except (RecordFailure, OSError) as exc:
        out.write(f"stopped: a record could not be written ({type(exc).__name__}); restart continues from the ledger\n")
        return 7
