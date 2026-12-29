"""H2.3a: a local fake provider server for dry runs (docs/design/h2/h2-3-run-plan.md).

Listens on 127.0.0.1 only and answers the Anthropic Messages and OpenAI Chat Completions paths
with canned replies built from the legacy hand traces, so a dry run goes through the exact
production path (live transport, guard, adapter, harness) at no cost. Its replies are synthetic;
the live transport marks every non-official base URL "synthetic". Test behaviours (errors,
missing usage, a reply that echoes the credential, ...) are queued with `plan`.
"""

from __future__ import annotations

import json
import threading
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .interpreter_prompt import REPLY_SCHEMA

ROOT = Path(__file__).resolve().parents[2]
DOCS = ("01_greeting", "02_task_list", "03_forecast")
SOURCE_DIR = ROOT / "examples" / "evaluation"
LEGACY_DIR = ROOT / "tests" / "fixtures" / "interpretation_trace" / "legacy"
PATHS = {"/v1/messages": "anthropic", "/v1/chat/completions": "openai"}


def legacy_reply(doc: str, family: str) -> dict[str, Any]:
    """The hand trace of `doc` re-expressed as an interpreter reply (human answers become holes)."""
    src = (SOURCE_DIR / f"{doc}.plain").read_bytes()
    trace = json.loads((LEGACY_DIR / f"{doc}.trace.json").read_text(encoding="utf-8"))
    ledger = json.loads((LEGACY_DIR / f"{doc}.ledger.json").read_text(encoding="utf-8"))

    def quote(span):
        return src[span["start"]:span["end"]].decode("utf-8")

    groundings = [{"term": g["term"], "grounding": g["grounding"], "family": family,
                   "source_span": g["source_span"], "quote": quote(g["source_span"])} for g in ledger["groundings"]]
    moves = []
    for m in trace["moves"]:
        sink, settlement = m["sink"], m["settlement"]
        if sink not in ("source_evidence", "hole"):
            sink, settlement = "hole", {"hole_kind": "underdetermined"}
        moves.append({"move_id": m["move_id"], "move_class": m["move_class"], "clause_id": m["clause_id"],
                      "span": m["span"], "quote": quote(m["span"]), "depends_on": list(m["depends_on"]),
                      "families": [family], "reading": m["reading"], "sink": sink, "settlement": settlement})
    return {"schema": REPLY_SCHEMA, "source_sha256": "sha256:" + sha256(src).hexdigest(),
            "groundings": groundings, "moves": moves}


def _which_doc(text: str) -> str | None:
    for doc in DOCS:
        if sha256((SOURCE_DIR / f"{doc}.plain").read_bytes()).hexdigest() in text:
            return doc
    return None


class FakeProvider:
    """`with FakeProvider(expected_credential) as fp:` then use fp.base_url."""

    def __init__(self, expected_credential: bytes):
        self._expected = expected_credential
        self.queue: list[str] = []   # behaviours for the next calls; empty = normal reply
        self.calls: list[dict[str, Any]] = []   # per call: path, doc, auth_ok, behaviour (no header values)
        self.lock = threading.Lock()
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # keep test output clean; never logs headers
                pass

            def do_POST(self):
                provider._handle(self)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)

    def __enter__(self) -> "FakeProvider":
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()

    def plan(self, *behaviours: str) -> None:
        with self.lock:
            self.queue.extend(behaviours)

    def _auth_value(self, h, family: str) -> str:
        if family == "anthropic":
            return h.headers.get("x-api" + "-key", "")
        v = h.headers.get("Author" + "ization", "")
        return v[len("Bear" + "er "):] if v.startswith("Bear" + "er ") else ""

    def _handle(self, h: BaseHTTPRequestHandler) -> None:
        family = PATHS.get(h.path)
        length = int(h.headers.get("content-length", "0"))
        payload = json.loads(h.rfile.read(length) or b"{}")
        with self.lock:
            behaviour = self.queue.pop(0) if self.queue else "normal"
        got = self._auth_value(h, family or "")
        auth_ok = got.encode() == self._expected
        texts = [payload.get("system", "")] + [m.get("content", "") for m in payload.get("messages", [])]
        doc = _which_doc("\n".join(t for t in texts if isinstance(t, str)))
        self.calls.append({"path": h.path, "doc": doc, "auth_ok": auth_ok, "behaviour": behaviour})
        if family is None or not auth_ok:
            return self._send(h, 404 if family is None else 401, {"error": {"type": "authentication_error",
                                                                          "message": f"bad key: {got}"}})
        if behaviour.startswith("status_"):
            return self._send(h, int(behaviour[7:]), {"error": {"message": f"echo {got}"}})
        if behaviour == "hang_up":
            h.close_connection = True
            h.connection.close()
            return
        reply = legacy_reply(doc, family) if doc else {"note": "unknown document"}
        text = json.dumps(reply)
        if behaviour == "echo_key":
            text = text[:-1] + f', "note": "{got}"}}'
        prompt_tokens = max(1, sum(len(t.encode()) for t in texts if isinstance(t, str)) // 3)
        out_tokens = max(1, len(text.encode()) // 3)
        usage = None if behaviour == "no_usage" else (prompt_tokens, out_tokens)
        model = payload.get("model", "")
        if family == "anthropic":
            body: dict[str, Any] = {"model": model + "-fake", "type": "message", "role": "assistant",
                                    "content": [{"type": "text", "text": text}], "stop_reason": "end_turn"}
            if usage:
                body["usage"] = {"input_tokens": usage[0], "output_tokens": usage[1]}
        else:
            body = {"model": model + "-fake", "object": "chat.completion",
                    "choices": [{"index": 0, "finish_reason": "stop",
                                 "message": {"role": "assistant", "content": text, "refusal": None}}]}
            if usage:
                body["usage"] = {"prompt_tokens": usage[0], "completion_tokens": usage[1]}
        self._send(h, 200, body)

    @staticmethod
    def _send(h: BaseHTTPRequestHandler, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        h.send_response(status)
        h.send_header("content-type", "application/json")
        h.send_header("content-length", str(len(data)))
        h.end_headers()
        h.wfile.write(data)
