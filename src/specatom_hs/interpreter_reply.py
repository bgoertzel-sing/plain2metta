"""Interpreter reply -> trace, or a named refusal (docs/design/h2/h2-2-harness.md s4).

Nothing is repaired: no field is defaulted, trimmed, re-offset, re-quoted, re-classed or dropped
to make a reply pass. The only fields removed are the envelope-only "quote" fields, after they
have been checked, because the frozen trace schema has no place for them.
"""

from __future__ import annotations

import json
from typing import Any, Mapping

from . import interpretation_trace as it
from .interpreter_prompt import INTERPRETER_SINKS, REPLY_SCHEMA, InterpreterPrompt

PRODUCER_ROLE = "interpreter"
PRODUCER_VERSION = "h2.2"

REPLY_REFUSALS = (
    "empty_reply", "truncated", "not_json", "extra_text", "bad_envelope", "wrong_document_hash",
    "unknown_move_class", "span_outside_document", "quote_not_in_source", "span_quote_mismatch",
    "missing_family", "family_mismatch", "sink_unavailable", "cyclic_dependency", "trace_invalid",
)
BOUND_REFUSALS = (
    "prompt_too_large", "time_limit", "call_time_limit", "token_limit", "usage_unreported",
    "call_limit", "retry_limit", "transport_error", "provider_reply_malformed",
)
REFUSAL_KINDS = REPLY_REFUSALS + BOUND_REFUSALS

ENVELOPE_FIELDS = {"schema", "source_sha256", "groundings", "moves"}
GROUNDING_REPLY_FIELDS = it.GROUNDING_FIELDS | {"quote"}
MOVE_REPLY_FIELDS = it.MOVE_FIELDS | {"quote"}


class InterpreterRefusal(Exception):
    def __init__(self, kind: str, detail: str):
        if kind not in REFUSAL_KINDS:
            raise ValueError(f"unknown refusal kind {kind!r}")
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "detail": self.detail}


def _refuse(kind: str, detail: str) -> None:
    raise InterpreterRefusal(kind, detail)


def _no_dupes(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError(f"duplicate key in object: {sorted(k for k in set(keys) if keys.count(k) > 1)}")
    return dict(pairs)


def _no_constant(name: str) -> None:
    raise ValueError(f"non-finite number {name} is not JSON")


_DECODER = json.JSONDecoder(object_pairs_hook=_no_dupes, parse_constant=_no_constant)


def decode_reply(text: str, *, truncated: bool) -> Any:
    """Steps 1-4 (+ duplicate keys / NaN as bad_envelope): the text must be exactly one JSON value."""
    if truncated:  # first: a reply that is empty because thinking used the whole limit is truncated
        _refuse("truncated", "provider stopped at the output token limit")
    if not isinstance(text, str) or not text.strip():
        _refuse("empty_reply", "reply text is empty")
    lead = len(text) - len(text.lstrip())
    try:
        value, end = _DECODER.raw_decode(text, lead)
    except json.JSONDecodeError as exc:
        body = text.rstrip()
        if text[lead] in "{[" and (exc.msg.startswith("Unterminated string") or exc.pos >= len(body)):
            _refuse("truncated", f"JSON ends early ({exc.msg} at {exc.pos})")
        first = text.find("{")
        if first > lead:
            try:
                _DECODER.raw_decode(text, first)
            except (ValueError, RecursionError):
                pass
            else:
                _refuse("extra_text", f"{first - lead} characters of text precede the JSON object")
        _refuse("not_json", f"{exc.msg} at {exc.pos}")
    except ValueError as exc:
        _refuse("bad_envelope", str(exc))
    except RecursionError:
        _refuse("bad_envelope", "JSON is nested too deeply to read")
    if text[end:].strip():
        _refuse("extra_text", f"{len(text[end:].strip())} characters of text follow the JSON value")
    return value


def _span_of(value: object, label: str, length: int) -> tuple[int, int]:
    if not isinstance(value, Mapping) or set(value) != {"start", "end"} or not all(
            isinstance(value[k], int) and not isinstance(value[k], bool) for k in ("start", "end")):
        _refuse("bad_envelope", f"{label} must be {{start:int, end:int}}")
    start, end = value["start"], value["end"]
    if start < 0 or end <= start or end > length:
        _refuse("span_outside_document", f"{label} [{start},{end}) outside the {length}-byte document")
    return start, end


def _quote(item: Mapping[str, Any], span: tuple[int, int], label: str, source: bytes) -> None:
    quote = item["quote"]
    if not isinstance(quote, str):
        _refuse("bad_envelope", f"{label}.quote must be text")
    data = quote.encode("utf-8", "surrogatepass")
    if data == source[span[0]:span[1]]:
        return
    if data and data in source:
        _refuse("span_quote_mismatch", f"{label}.quote occurs in the source but not at [{span[0]},{span[1]})")
    _refuse("quote_not_in_source", f"{label}.quote does not occur in the source")


def _families(item: Mapping[str, Any], key: str, label: str, family: str) -> None:
    value = item.get(key)
    if key == "family":
        if not isinstance(value, str) or not value.strip():
            _refuse("missing_family", f"{label} has no family")
        if value != family:
            _refuse("family_mismatch", f"{label} claims family {value!r}, run family is {family!r}")
        return
    if not isinstance(value, list) or not value or any(isinstance(f, str) and not f.strip() for f in value):
        _refuse("missing_family", f"{label} has no family attribution")
    if value != [family]:
        _refuse("family_mismatch", f"{label} claims families {value!r}, run family is {family!r}")


def check_reply(value: Any, prompt: InterpreterPrompt, source: bytes) -> Mapping[str, Any]:
    """Steps 5-13: envelope, document hash, then each grounding and move in reply order."""
    if not isinstance(value, dict) or set(value) != ENVELOPE_FIELDS:
        _refuse("bad_envelope", f"reply must be an object with exactly {sorted(ENVELOPE_FIELDS)}")
    if value["schema"] != REPLY_SCHEMA:
        _refuse("bad_envelope", f"schema must be {REPLY_SCHEMA!r}")
    if not isinstance(value["groundings"], list) or not isinstance(value["moves"], list) or not value["moves"]:
        _refuse("bad_envelope", "groundings must be a list and moves a non-empty list")
    if value["source_sha256"] != prompt.source_sha256:
        _refuse("wrong_document_hash", "source_sha256 is not the hash of the document sent")
    length = len(source)
    for i, g in enumerate(value["groundings"]):
        label = f"groundings[{i}]"
        if not isinstance(g, dict):
            _refuse("bad_envelope", f"{label} must be an object")
        _families(g, "family", label, prompt.family)
        if set(g) != GROUNDING_REPLY_FIELDS:
            _refuse("bad_envelope", f"{label} must have exactly {sorted(GROUNDING_REPLY_FIELDS)}")
        _quote(g, _span_of(g["source_span"], f"{label}.source_span", length), label, source)
    for i, m in enumerate(value["moves"]):
        label = f"moves[{i}]"
        if not isinstance(m, dict):
            _refuse("bad_envelope", f"{label} must be an object")
        _families(m, "families", label, prompt.family)
        if set(m) != MOVE_REPLY_FIELDS:
            _refuse("bad_envelope", f"{label} must have exactly {sorted(MOVE_REPLY_FIELDS)}")
        if not isinstance(m["move_class"], str) or m["move_class"] not in it.MOVE_CLASSES:
            _refuse("unknown_move_class", f"{label}.move_class {m['move_class']!r}")
        span = _span_of(m["span"], f"{label}.span", length)
        settlement = m["settlement"]
        if isinstance(settlement, Mapping) and "citation_span" in settlement:
            _span_of(settlement["citation_span"], f"{label}.settlement.citation_span", length)
        _quote(m, span, label, source)
        if isinstance(m["sink"], str) and m["sink"] in it.SINKS and m["sink"] not in INTERPRETER_SINKS:
            _refuse("sink_unavailable", f"{label}.sink {m['sink']!r} is not open to a single interpreter")
    return value


def build_from_reply(value: Mapping[str, Any], prompt: InterpreterPrompt, source: bytes,
                     model: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Steps 14-15: build ledger + trace from the checked reply; the frozen validator decides."""
    groundings = [{k: v for k, v in g.items() if k != "quote"} for g in value["groundings"]]
    moves = [{k: v for k, v in m.items() if k != "quote"} for m in value["moves"]]
    try:
        ledger = it.build_ledger(version=1, source_bytes=source, source_path=prompt.source_path,
                                 groundings=groundings)
        trace = it.build_trace(source_bytes=source, source_path=prompt.source_path, ledger=ledger, moves=moves,
                               producer={"role": PRODUCER_ROLE,
                                         "version": f"{PRODUCER_VERSION}/{prompt.family}/{model}"})
        it.validate_trace(trace, source_bytes=source, ledger=ledger)
    except it.TraceError as exc:
        code = getattr(exc, "code", "malformed")
        if code == "cycle":
            _refuse("cyclic_dependency", str(exc))
        _refuse("trace_invalid", f"{code}: {exc}")
    return ledger, trace


def interpret_reply(text: str, *, truncated: bool, prompt: InterpreterPrompt, source: bytes,
                    model: str) -> tuple[dict[str, Any], dict[str, Any]]:
    value = decode_reply(text, truncated=truncated)
    check_reply(value, prompt, source)
    return build_from_reply(value, prompt, source, model)
