"""Bounded single-document interpreter run (docs/design/h2/h2-2-harness.md s6-s7).

One run = one document, one family, one sample. Only transport failures are retried; a bad reply
ends the run with its named refusal. Every bound ends the run with a refusal naming it.
The clock and sleep are injected so that bound tests are deterministic.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import math
import time
from typing import Any, Callable

from . import interpretation_trace as it
from .interpreter_adapters import ProviderReplyMalformed, SamplingSettings, TransportException, TransportFailure
from .interpreter_prompt import build_interpreter_prompt
from .interpreter_reply import InterpreterRefusal, interpret_reply
from .trace_coverage import coverage

RUN_SCHEMA = "plain2metta-interpreter-run/v1"
BACKOFF_S = (2, 8, 30)


@dataclass(frozen=True)
class HarnessBounds:
    max_wall_s: float = 1800
    max_call_s: float = 600
    max_prompt_bytes: int = 65_536
    max_total_tokens: int = 100_000
    max_calls: int = 3
    max_retries: int = 2

    def __post_init__(self) -> None:
        for name in ("max_wall_s", "max_call_s"):
            v = getattr(self, name)
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or v <= 0:
                raise ValueError(f"{name} must be a positive finite number")
        for name, low in (("max_prompt_bytes", 1), ("max_total_tokens", 1), ("max_calls", 1), ("max_retries", 0)):
            v = getattr(self, name)
            if not isinstance(v, int) or isinstance(v, bool) or v < low:
                raise ValueError(f"{name} must be an integer >= {low}")


@dataclass(frozen=True)
class InterpreterRun:
    trace: dict[str, Any] | None
    ledger: dict[str, Any] | None
    refusal: InterpreterRefusal | None
    record: dict[str, Any]
    reply_text: str | None


def _ms(seconds: float) -> int:
    return int(round(seconds * 1000))


def run_interpreter(*, source_bytes: bytes, source_path: str, adapter: Any, settings: SamplingSettings,
                    bounds: HarnessBounds = HarnessBounds(), clock: Callable[[], float] = time.monotonic,
                    sleep: Callable[[float], None] = time.sleep) -> InterpreterRun:
    started = clock()
    prompt = build_interpreter_prompt(source_bytes, source_path, adapter.family)
    attempts: list[dict[str, Any]] = []
    state: dict[str, Any] = {"reply": None, "version": None}

    def elapsed() -> float:
        return clock() - started

    def call_until_reply():
        prompt_bytes = sum(len(m.content.encode("utf-8")) for m in prompt.messages)
        if prompt_bytes > bounds.max_prompt_bytes:
            raise InterpreterRefusal("prompt_too_large", f"{prompt_bytes} > {bounds.max_prompt_bytes} bytes")
        retries = 0
        while True:
            left = bounds.max_wall_s - elapsed()
            if left <= 0:
                raise InterpreterRefusal("time_limit", f"run exceeded {bounds.max_wall_s} s")
            timeout = min(bounds.max_call_s, left)
            request = adapter.build_request(prompt, settings, timeout)
            entry: dict[str, Any] = {
                "n": len(attempts) + 1, "request_hash": it.content_hash(_no_floats(dict(request.payload))),
                "reply_hash": None, "status": None, "stop_reason": None, "input_tokens": None,
                "output_tokens": None, "elapsed_ms": None, "error": None, "billing": "unknown"}
            attempts.append(entry)
            before = clock()
            failure = completion = unexpected = None
            try:
                completion = adapter.complete(prompt, settings, timeout)
            except TransportFailure as exc:
                failure = exc
            except OSError as exc:
                failure = TransportFailure(retryable=True, detail=type(exc).__name__)
            except ProviderReplyMalformed as exc:
                entry.update(error=f"malformed: {exc}", status=exc.status)
            except TransportException as exc:
                unexpected = exc
                entry["error"] = f"exception: {exc.detail}"
            took = clock() - before
            entry["elapsed_ms"] = _ms(took)
            if failure is not None:
                entry.update(error=failure.detail, status=failure.status)
                if failure.status is not None:  # the provider answered with a non-2xx status
                    entry["billing"] = "not_billed"
            if completion is not None:
                state["reply"] = completion.text
                state["version"] = completion.model_version
                entry.update(reply_hash="sha256:" + sha256(
                    completion.text.encode("utf-8", "surrogatepass")).hexdigest(),
                    status=completion.status, stop_reason=completion.stop_reason,
                    input_tokens=completion.input_tokens, output_tokens=completion.output_tokens)
                if completion.input_tokens is not None and completion.output_tokens is not None:
                    entry["billing"] = "reported"
            if elapsed() > bounds.max_wall_s:
                raise InterpreterRefusal("time_limit", f"run exceeded {bounds.max_wall_s} s")
            if took > bounds.max_call_s:
                raise InterpreterRefusal("call_time_limit", f"call {entry['n']} exceeded {bounds.max_call_s} s")
            if completion is not None:
                return completion
            if unexpected is not None:  # never retried: the call may have been billed
                raise InterpreterRefusal("transport_exception", f"{unexpected.detail}; the call may have been billed")
            if failure is None:
                raise InterpreterRefusal("provider_reply_malformed", entry["error"])
            if not failure.retryable:
                raise InterpreterRefusal("transport_error", failure.detail)
            if retries >= bounds.max_retries:
                raise InterpreterRefusal("retry_limit", f"{retries} retries used; last: {failure.detail}")
            if len(attempts) >= bounds.max_calls:
                raise InterpreterRefusal("call_limit", f"{len(attempts)} calls used; last: {failure.detail}")
            pause = BACKOFF_S[min(retries, len(BACKOFF_S) - 1)]
            if elapsed() + pause >= bounds.max_wall_s:
                raise InterpreterRefusal("time_limit", f"no time left to retry within {bounds.max_wall_s} s")
            retries += 1
            sleep(pause)

    def check_tokens(completion) -> None:
        used_in, used_out = completion.input_tokens, completion.output_tokens
        if used_in is None or used_out is None:
            raise InterpreterRefusal("usage_unreported", "provider did not report token counts")
        if used_out > settings.max_output_tokens:
            raise InterpreterRefusal("token_limit", f"output {used_out} > {settings.max_output_tokens} tokens")
        total = used_in + used_out
        if total > bounds.max_total_tokens:
            raise InterpreterRefusal("token_limit", f"total {total} > {bounds.max_total_tokens} tokens")

    trace = ledger = refusal = None
    try:
        completion = call_until_reply()
        check_tokens(completion)
        ledger, trace = interpret_reply(
            completion.text, truncated=completion.truncated, prompt=prompt, source=source_bytes,
            model=settings.model,
            abnormal_stop=completion.stop_reason if completion.stop_class == "abnormal" else None,
            abnormal_detail=completion.abnormal_detail)
    except InterpreterRefusal as exc:
        refusal = exc

    record: dict[str, Any] = {
        "schema": RUN_SCHEMA, "transport_kind": adapter.transport_kind, "family": adapter.family,
        "adapter": adapter.name, "model": settings.model, "model_version": state["version"],
        "sampling": {"temperature": settings.temperature, "max_output_tokens": settings.max_output_tokens},
        "source": {"path": source_path, "sha256": prompt.source_sha256, "byte_length": prompt.byte_length},
        "prompt_hash": prompt.prompt_hash, "bounds": asdict(bounds), "attempts": attempts,
        "totals": {"calls": len(attempts), "retries": max(0, len(attempts) - 1),
                   "input_tokens": sum(a["input_tokens"] or 0 for a in attempts),
                   "output_tokens": sum(a["output_tokens"] or 0 for a in attempts),
                   "elapsed_ms": _ms(elapsed()),
                   "unknown_billing_calls": sum(a["billing"] == "unknown" for a in attempts)},
        "outcome": {"kind": "refusal" if refusal else "trace",
                    "trace_id": trace["trace_id"] if trace else None,
                    "ledger_id": ledger["ledger_id"] if ledger else None,
                    "refusal": refusal.to_dict() if refusal else None,
                    "coverage": coverage(source_bytes, trace["moves"]) if trace else None},
    }
    record = _no_floats(record)
    record["run_id"] = run_id(record)
    return InterpreterRun(trace, ledger, refusal, record, state["reply"])


def run_id(record: dict[str, Any]) -> str:
    """Canonical-hash id over the record body, same rule as trace_id / ledger_id."""
    body = {k: v for k, v in record.items() if k != "run_id"}
    return "run-" + it.content_hash(body)[len("sha256:"):][:24]


def _no_floats(value: Any) -> Any:
    """Canonical JSON forbids floats (H1 rule): write them as decimal text."""
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, dict):
        return {k: _no_floats(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_no_floats(v) for v in value]
    return value
