"""H2.3a spending guard (docs/design/h2/h2-3-run-plan.md s4).

An append-only ledger on disk, a reserve line forced to disk before each call and a settle line
after it. Money is counted in whole micro-dollars (no floats). A call whose billing is unknown,
or that was reserved and never settled (crash, kill), counts at its worst case. A call starts
only if the money counted so far plus its worst case fits under the limit. One process at a time
holds the out directory's lock. Every file written goes through SafeWriter, which refuses bytes
that contain a credential.
"""

from __future__ import annotations

import fcntl
import json
import os
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .interpreter_adapters import TransportFailure, TransportRequest, TransportResponse

LEDGER_SCHEMA = "plain2metta-spend-ledger/v1"
FRAMING_TOKENS = 200  # h2-2-cost.md upper-limit rule: 1 byte per token + 200 per call
BILLING = ("reported", "not_billed", "unknown")


class SecretLeak(RuntimeError):
    """A write would have put a credential on disk. The text names no part of it."""


class RecordFailure(RuntimeError):
    """The spending record could not be written. Not an OSError, so the harness never retries it."""


class BudgetStop(RuntimeError):
    """The next call or slot does not fit under the limit; nothing was called."""


class RunLocked(RuntimeError):
    """Another process holds the out directory."""


def _ceil(x: Fraction) -> int:
    return -((-x.numerator) // x.denominator)


@dataclass(frozen=True)
class Prices:
    """US dollars per 1M tokens, as decimal text; 1 dollar per 1M tokens = 1 micro-dollar per token."""
    input_per_m: str
    output_per_m: str

    def __post_init__(self) -> None:
        for v in (self.input_per_m, self.output_per_m):
            if Fraction(v) < 0:
                raise ValueError("prices must be >= 0")

    def micro(self, input_tokens: int, output_tokens: int) -> int:
        return _ceil(Fraction(self.input_per_m) * input_tokens + Fraction(self.output_per_m) * output_tokens)


def dollars(micro: int) -> str:
    return f"{micro // 1_000_000}.{micro % 1_000_000:06d}"


def micro_from_dollars(text: str) -> int:
    v = Fraction(text)
    if v < 0:
        raise ValueError("limit must be >= 0")
    return int(v * 1_000_000)  # floor: never more than the operator wrote


def prompt_bytes(payload: Mapping[str, Any]) -> int:
    """Bytes of the prompt text in a provider payload (system and message contents)."""
    n = len(payload.get("system", "").encode("utf-8")) if isinstance(payload.get("system"), str) else 0
    for m in payload.get("messages") or []:
        if isinstance(m, Mapping) and isinstance(m.get("content"), str):
            n += len(m["content"].encode("utf-8"))
    return n


def max_output(payload: Mapping[str, Any]) -> int:
    for key in ("max_tokens", "max_completion_tokens"):
        v = payload.get(key)
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            return v
    raise ValueError("payload names no output token limit; its worst case is unbounded")


def worst_case_micro(payload: Mapping[str, Any], prices: Prices) -> int:
    return prices.micro(prompt_bytes(payload) + FRAMING_TOKENS, max_output(payload))


def reported_usage(api: str, body: Mapping[str, Any]) -> tuple[int | None, int | None]:
    usage = body.get("usage") if isinstance(body.get("usage"), Mapping) else {}
    keys = ("input_tokens", "output_tokens") if api == "anthropic.messages" else ("prompt_tokens", "completion_tokens")
    vals = [usage.get(k) for k in keys]
    return tuple(v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None for v in vals)


class SafeWriter:
    """Writes files atomically and durably; refuses any bytes holding one of the secrets."""

    def __init__(self, secrets: Iterable[bytes] = ()):
        self._secrets = [s for s in secrets if s]

    def check(self, data: bytes) -> bytes:
        for s in self._secrets:
            if s in data or json.dumps(s.decode("ascii", "replace"))[1:-1].encode("ascii") in data:
                raise SecretLeak("refused to write: the bytes contain the credential")
        return data

    def text(self, value: str) -> str:
        self.check(value.encode("utf-8", "surrogatepass"))
        return value

    def write(self, path: Path, data: bytes) -> None:
        self.check(data)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        _fsync_dir(path.parent)

    def write_json(self, path: Path, value: Any) -> None:
        self.write(path, (json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"))

    def append_line(self, path: Path, value: Any) -> None:
        data = (json.dumps(value, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
        self.check(data)
        new = not path.exists()
        with open(path, "ab") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if new:
            _fsync_dir(path.parent)


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Ledger:
    """The out directory's spending ledger. Open it with `with Ledger(...) as led:` (takes the lock)."""

    def __init__(self, out_dir: Path, limit_micro: int, prices: Prices, writer: SafeWriter,
                 clock: Callable[[], str] | None = None, kind: str = "synthetic"):
        self.kind = kind
        self.dir = Path(out_dir)
        self.path = self.dir / "ledger.jsonl"
        self.bodies = self.dir / "bodies"
        self.limit = limit_micro
        self.prices = prices
        self.writer = writer
        self.clock = clock or (lambda: "")
        self._lock = None

    # -- lock -------------------------------------------------------------------------------
    def __enter__(self) -> "Ledger":
        self.dir.mkdir(parents=True, exist_ok=True)
        f = open(self.dir / "run.lock", "a+")
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            raise RunLocked(f"another run holds {self.dir}") from None
        self._lock = f
        self._repair_tail()
        return self

    def __exit__(self, *exc) -> None:
        if self._lock is not None:
            fcntl.flock(self._lock.fileno(), fcntl.LOCK_UN)
            self._lock.close()
            self._lock = None

    def _held(self) -> None:
        if self._lock is None:
            raise RuntimeError("ledger used without its lock")

    def _repair_tail(self) -> None:
        """Drop a torn last line. A torn reserve was never followed by a call (the call waits for the
        fsync); a torn settle leaves its reserve open, which counts at the worst case."""
        if not self.path.exists():
            return
        data = self.path.read_bytes()
        if data and not data.endswith(b"\n"):
            keep = data[: data.rfind(b"\n") + 1]
            with open(self.path, "r+b") as f:
                f.truncate(len(keep))
                os.fsync(f.fileno())

    # -- reading ----------------------------------------------------------------------------
    def entries(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        data = self.path.read_bytes()
        whole = data[: data.rfind(b"\n") + 1]  # a torn last line is not an entry
        return [json.loads(line) for line in whole.split(b"\n") if line.strip()]

    def calls(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for e in self.entries():
            if e.get("event") == "reserve":
                out[e["call_id"]] = {**e, "settled": None}
            elif e.get("event") == "settle" and e.get("call_id") in out:
                out[e["call_id"]]["settled"] = e
        return out

    @staticmethod
    def counted_for(call: Mapping[str, Any]) -> int:
        s = call.get("settled")
        if s is None or s["billing"] == "unknown":
            return call["worst_micro"]
        if s["billing"] == "not_billed":
            return 0
        return s["cost_micro"]

    def counted(self) -> int:
        return sum(self.counted_for(c) for c in self.calls().values())

    def fits(self, worst_micro: int) -> bool:
        return self.counted() + worst_micro <= self.limit

    # -- writing ----------------------------------------------------------------------------
    def reserve(self, slot: str, worst_micro: int, request_api: str) -> str:
        self._held()
        spent = self.counted()
        if spent + worst_micro > self.limit:
            raise BudgetStop(f"call not made: counted {dollars(spent)} + worst case {dollars(worst_micro)} "
                             f"> limit {dollars(self.limit)}")
        call_id = f"c{len(self.calls()) + 1:03d}"
        self.writer.append_line(self.path, {"schema": LEDGER_SCHEMA, "event": "reserve", "call_id": call_id, "kind": self.kind,
                                            "slot": slot, "api": request_api, "worst_micro": worst_micro,
                                            "counted_before_micro": spent, "limit_micro": self.limit,
                                            "at": self.clock()})
        return call_id

    def settle(self, call_id: str, billing: str, input_tokens: int | None, output_tokens: int | None,
               status: int | None, body_file: str | None, note: str | None = None) -> None:
        self._held()
        if billing not in BILLING:
            raise ValueError(billing)
        cost = self.prices.micro(input_tokens, output_tokens) if billing == "reported" else None
        worst = self.calls()[call_id]["worst_micro"]
        self.writer.append_line(self.path, {"schema": LEDGER_SCHEMA, "event": "settle", "call_id": call_id, "kind": self.kind,
                                            "billing": billing, "input_tokens": input_tokens,
                                            "output_tokens": output_tokens, "cost_micro": cost, "status": status,
                                            "over_worst_case": cost is not None and cost > worst,
                                            "body_file": body_file, "note": note, "at": self.clock()})


class GuardedTransport:
    """Wraps a transport: reserve before the call, keep the raw body, settle after it.

    It decides nothing about the reply; the harness still does that. A call refused by the guard
    raises a non-retryable TransportFailure and nothing is sent.
    """

    def __init__(self, inner: Callable[[TransportRequest], TransportResponse], ledger: Ledger, slot: str):
        self.inner = inner
        self.kind = inner.kind
        self.ledger = ledger
        self.slot = slot
        self.call_ids: list[str] = []

    def _record(self, write: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        try:
            return write(*args, **kwargs)
        except OSError as exc:
            raise RecordFailure(f"spending record not written ({type(exc).__name__})") from None

    def __call__(self, request: TransportRequest) -> TransportResponse:
        led = self.ledger
        worst = worst_case_micro(request.payload, led.prices)
        try:
            call_id = self._record(led.reserve, self.slot, worst, request.api)
        except BudgetStop as exc:
            raise TransportFailure(retryable=False, detail=f"spending guard: {exc}") from None
        self.call_ids.append(call_id)
        try:
            response = self.inner(request)
        except BaseException as exc:  # no reply came back: it may have been billed
            self._record(led.settle, call_id, "unknown", None, None, getattr(exc, "status", None), None,
                         note=f"no reply: {type(exc).__name__}")
            raise
        status, body = response.status, dict(response.body)
        body_file = f"bodies/{call_id}.json"
        self._record(led.writer.write_json, led.dir / body_file,
                     {"call_id": call_id, "slot": self.slot, "kind": self.kind, "status": status, "body": body})
        used_in = used_out = note = None
        if 200 <= status < 300:
            used_in, used_out = reported_usage(request.api, body)
            billing = "unknown" if used_in is None or used_out is None else "reported"
            note = "usage not reported" if billing == "unknown" else None
        elif status >= 500:  # a gateway may give up after the model has run
            billing, note = "unknown", "server error"
        else:
            billing = "not_billed"
        self._record(led.settle, call_id, billing, used_in, used_out, status, body_file, note=note)
        return response
