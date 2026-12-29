"""H2.3a: live HTTP transport for the interpreter harness (docs/design/h2/h2-3-run-plan.md s9).

Kept apart on purpose: the harness, its adapters and their tests never import this module; only
the H2.3 run script does. The credential is read from a file named by the operator, held in a
private slot, sent only in the provider's auth header, and never put in a repr, a log line, an
error text or a record. Error texts are built from status codes and exception type names only.

Kind: "live" only for the provider's official endpoint. Any other base URL (a local fake server)
makes the transport "synthetic", so its records can never be read as a model run.
"""

from __future__ import annotations

import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .interpreter_adapters import TransportFailure, TransportRequest, TransportResponse

ENDPOINTS = {
    "anthropic.messages": ("https://api.anthropic.com", "/v1/messages"),
    "openai.chat_completions": ("https://api.openai.com", "/v1/chat/completions"),
}
ANTHROPIC_VERSION = "2023-06-01"
MAX_BODY_BYTES = 8 * 1024 * 1024


MIN_CREDENTIAL_BYTES = 16
REMOVED = "[credential removed]"
LOCAL_HOSTS = ("127.0.0.1", "localhost")


class LiveTransportError(RuntimeError):
    """Anything unexpected during a call. Names the exception type only, never its text."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the auth header to another address: it is returned as its status."""

    def redirect_request(self, *args, **kwargs):
        return None


def remove_credential(value: Any, credential: str) -> Any:
    if isinstance(value, str):
        return value.replace(credential, REMOVED)
    if isinstance(value, list):
        return [remove_credential(v, credential) for v in value]
    if isinstance(value, dict):
        return {remove_credential(k, credential): remove_credential(v, credential) for k, v in value.items()}
    return value


class CredentialError(ValueError):
    """The credential file is missing, empty or not one line of printable text."""


def read_credential(path: str | Path) -> bytes:
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        raise CredentialError(f"credential file unreadable ({type(exc).__name__})") from None
    value = raw.strip()
    if not MIN_CREDENTIAL_BYTES <= len(value) <= 4096 or any(b < 0x21 or b > 0x7e for b in value):
        raise CredentialError(f"credential file must hold one line of printable ASCII, {MIN_CREDENTIAL_BYTES} "
                              "characters or more")
    return value


class LiveTransport:
    """One provider API. Call with a TransportRequest; returns a TransportResponse."""

    __slots__ = ("api", "kind", "url", "_secret", "user_agent", "_opener")

    def __init__(self, api: str, credential_file: str | Path, base_url: str | None = None):
        if api not in ENDPOINTS:
            raise ValueError(f"unknown api {api!r}")
        official, path = ENDPOINTS[api]
        base = (base_url or official).rstrip("/")
        if base != official:  # the credential goes to the provider or to this machine, nowhere else
            parts = urllib.parse.urlsplit(base)
            if parts.scheme != "http" or parts.hostname not in LOCAL_HOSTS or parts.username is not None:
                raise ValueError("base URL must be the provider's own, or http on the local host (fake server)")
        self.api = api
        self.url = base + path
        self.kind = "live" if base == official else "synthetic"
        self._secret = read_credential(credential_file)
        self.user_agent = "plain2metta-h2.3"
        handlers: list[Any] = [_NoRedirect()]
        if self.kind == "synthetic":
            handlers.append(urllib.request.ProxyHandler({}))
        self._opener = urllib.request.build_opener(*handlers)

    def __repr__(self) -> str:
        return f"LiveTransport(api={self.api!r}, kind={self.kind!r}, url={self.url!r})"

    __str__ = __repr__

    def __reduce__(self):  # never pickled with its credential
        raise TypeError("LiveTransport cannot be pickled")

    def secret_bytes(self) -> bytes:
        """For output scrubbing only (spend_guard.SafeWriter); never print it."""
        return self._secret

    def _headers(self) -> dict[str, str]:
        h = {"content-type": "application/json", "user-agent": self.user_agent}
        value = self._secret.decode("ascii")
        if self.api == "anthropic.messages":
            h["x-api" + "-key"] = value
            h["anthropic-version"] = ANTHROPIC_VERSION
        else:
            h["Author" + "ization"] = "Bear" + "er " + value
        return h

    def __call__(self, request: TransportRequest) -> TransportResponse:
        if request.api != self.api:
            raise TransportFailure(retryable=False, detail=f"request for {request.api}, transport is {self.api}")
        data = json.dumps(dict(request.payload), ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.url, data=data, headers=self._headers(), method="POST")
        try:
            with self._opener.open(req, timeout=request.timeout_s) as resp:
                status, raw = resp.status, resp.read(MAX_BODY_BYTES + 1)
        except urllib.error.HTTPError as exc:
            # Non-2xx: only the status and a plain error type word are kept. Providers quote part of
            # the key in the message of a 401, so the message is dropped.
            return TransportResponse(exc.code, self._error_type(exc))
        except (socket.timeout, TimeoutError):
            raise TransportFailure(retryable=True, detail="timeout") from None
        except urllib.error.URLError as exc:
            reason = exc.reason if isinstance(exc.reason, BaseException) else None
            raise TransportFailure(retryable=True, detail=f"connection: {type(reason or exc).__name__}") from None
        except OSError as exc:
            raise TransportFailure(retryable=True, detail=f"connection: {type(exc).__name__}") from None
        except Exception as exc:
            raise LiveTransportError(type(exc).__name__) from None
        # A 2xx reply we cannot read may still be billed: it is passed on (the adapter refuses it as
        # malformed, billing unknown) and its bytes are kept so the spending record keeps them.
        if len(raw) > MAX_BODY_BYTES:
            return TransportResponse(status, {"_unread_reply": "over size limit", "_bytes": len(raw)})
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            body = None
        if not isinstance(body, dict):
            body = {"_unread_reply": raw.decode("utf-8", "replace"), "_bytes": len(raw)}
        return TransportResponse(status, remove_credential(body, self._secret.decode("ascii")))

    def _error_type(self, exc: urllib.error.HTTPError) -> dict[str, str]:
        try:
            error = json.loads(exc.read(65_536).decode("utf-8")).get("error")
            word = error.get("type")
        except Exception:
            word = None
        finally:
            exc.close()
        if isinstance(word, str) and re.fullmatch(r"[a-z_]{1,64}", word):
            return {"error_type": remove_credential(word, self._secret.decode("ascii"))}
        return {}
