"""Canonical, provider-independent H2.2 interpreter prompt (docs/design/h2/h2-2-harness.md s2).

The prompt is a pure function of the source bytes and the family label, plus the frozen H1 move
taxonomy. The source path is kept for the trace but never sent: a path can name a document's role. There is no parameter through which another run's output, a hand-written
trace, a ledger or an answer could reach it.
"""

from __future__ import annotations

from dataclasses import dataclass
import json

from . import interpretation_trace as it

PROMPT_SCHEMA = "plain2metta-interpreter-prompt/v1"
REPLY_SCHEMA = "plain2metta-interpreter-reply/v1"
# Sinks a single interpreter may use: human_answer needs a human (H4), consensus needs two
# families (H3). Replies using the others are refused, never re-routed.
INTERPRETER_SINKS = ("source_evidence", "hole")
_KIND_TEXT = {"ident": "identifier", "phrase": "exact source phrase inside the move span",
              "text": "text", "text_list": "non-empty list of distinct texts", "world": '"closed" or "open"'}


def _taxonomy() -> str:
    lines = []
    for cls, info in it.MOVE_CLASSES.items():
        shape = ", ".join(f"{k} ({_KIND_TEXT[v]})" for k, v in it.READING_SHAPES[cls].items())
        sinks = ", ".join(s for s in info["sinks"] if s in INTERPRETER_SINKS)
        lines.append(f"- {cls} (risk {info['risk']}): reading = {{{shape}}}; sinks here: {sinks}")
    opt = ", ".join(f"{k} ({_KIND_TEXT[v]})" for k, v in it.READING_OPTIONAL.items())
    lines.append(f"Any reading may also carry: {opt}.")
    for cls, key in it.CHOSEN_KEY.items():
        lines.append(f"For {cls}, alternatives must not contain the chosen {key}.")
    lines.append("Settlement objects: " + "; ".join(
        f"{s} = {{{', '.join(sorted(it.SINKS[s]))}}}" for s in INTERPRETER_SINKS) + ".")
    lines.append("Sinks not open to you: " + ", ".join(s for s in it.SINKS if s not in INTERPRETER_SINKS) + ".")
    return "\n".join(lines)


SYSTEM_PROMPT = f"""You are one Interpreter. Read the source document in the user message and produce one complete candidate reading of it as a trace of typed interpretive moves.
Return exactly one JSON object and nothing else: no Markdown fence, no commentary before or after it.
The object has exactly these fields:
{{"schema": "{REPLY_SCHEMA}", "source_sha256": <the source_sha256 you were given>, "groundings": [...], "moves": [...]}}
Each grounding is exactly {{"term", "grounding", "family", "source_span", "quote"}}: one entry per defined :Term: you rely on, term without colons, grounding = what the term denotes, source_span covering the text that defines it (it must contain :Term:).
Each move is exactly {{"move_id", "move_class", "clause_id", "span", "quote", "depends_on", "families", "reading", "sink", "settlement"}}.
Spans are {{"start": int, "end": int}}: half-open byte offsets [start, end) into the UTF-8 source bytes; line_offsets gives the byte offset where each line starts. quote must be exactly the source text in that span.
clause_id is the [id:...] marker on the line of the move span. depends_on lists move_ids of this reply that the move relies on; dependencies must not form a cycle.
families and every grounding family must be exactly your family label, given in the user message.
Move classes (the only ones allowed):
{_taxonomy()}
source_evidence means another clause of the document decides the move; its citation_span must not overlap the move's own span or clause line.
When the document does not determine an answer, settle the move as a hole and name the hole_kind; do not invent an answer. High-risk classes can only be holes here.
Every term_grounding move's ledger_term must be one of your groundings."""


@dataclass(frozen=True)
class PromptMessage:
    role: str
    content: str


@dataclass(frozen=True)
class InterpreterPrompt:
    source_path: str
    source_sha256: str
    byte_length: int
    family: str
    messages: tuple[PromptMessage, ...]
    prompt_hash: str


def line_offsets(source_bytes: bytes) -> list[int]:
    offsets = [0]
    for i, b in enumerate(source_bytes):
        if b == 0x0A and i + 1 < len(source_bytes):
            offsets.append(i + 1)
    return offsets


def build_interpreter_prompt(source_bytes: bytes, source_path: str, family: str) -> InterpreterPrompt:
    if not isinstance(source_bytes, bytes) or not source_bytes:
        raise ValueError("source_bytes must be non-empty bytes")
    for label, value in (("source_path", source_path), ("family", family)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} must be non-blank text")
    try:
        text = source_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("source is not valid UTF-8; spans could not be quoted") from exc
    digest = it.bytes_hash(source_bytes)
    user = {"schema": PROMPT_SCHEMA, "source_sha256": digest,
            "byte_length": len(source_bytes), "family": family,
            "line_offsets": line_offsets(source_bytes), "source_text": text}
    messages = (PromptMessage("system", SYSTEM_PROMPT), PromptMessage("user", it.canonical_json(user)))
    prompt_hash = it.content_hash([{"role": m.role, "content": m.content} for m in messages])
    return InterpreterPrompt(source_path, digest, len(source_bytes), family, messages, prompt_hash)
