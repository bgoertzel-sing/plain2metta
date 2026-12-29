"""Vendor adapters for the H2.2 interpreter harness (docs/design/h2/h2-2-harness.md s5).

An adapter only turns the canonical prompt into one provider request dict and one provider
response dict back into a Completion. All I/O goes through an injected Transport; adapters import
no HTTP or socket module and never handle credentials (that is the transport's job, supplied by
an operator for a real run). Every transport declares kind "synthetic" or "live".
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import math
from typing import Any, Mapping, Protocol

from .interpreter_prompt import InterpreterPrompt

TRANSPORT_KINDS = ("synthetic", "live")


@dataclass(frozen=True)
class SamplingSettings:
    model: str
    temperature: float | None = None  # None: not sent, provider default (several current models reject it)
    max_output_tokens: int = 32_000  # includes thinking tokens on current models

    def __post_init__(self) -> None:
        if not isinstance(self.model, str) or not self.model.strip():
            raise ValueError("model must be non-blank text")
        t = self.temperature
        if t is not None and (not isinstance(t, (int, float)) or isinstance(t, bool)
                              or not math.isfinite(t) or not 0.0 <= t <= 2.0):
            raise ValueError("temperature must be None or a finite number from 0 through 2")
        m = self.max_output_tokens
        if not isinstance(m, int) or isinstance(m, bool) or not 1 <= m <= 1_000_000:
            raise ValueError("max_output_tokens must be an integer from 1 through 1000000")


@dataclass(frozen=True)
class TransportRequest:
    api: str
    payload: Mapping[str, Any]
    timeout_s: float


@dataclass(frozen=True)
class TransportResponse:
    status: int
    body: Mapping[str, Any]


class TransportFailure(Exception):
    """Raised by a transport (timeout, connection reset, ...) or for a non-2xx status."""

    def __init__(self, *, retryable: bool, detail: str, status: int | None = None):
        super().__init__(detail)
        self.retryable = retryable
        self.detail = detail
        self.status = status  # the HTTP status when a response came back, else None


class TransportException(Exception):
    """The transport raised something that is neither a TransportFailure nor an OSError (H2.5 H24).

    Whether the provider received, ran and billed the request is unknown, so it is never retried.
    """

    def __init__(self, cause: Exception):
        super().__init__(f"{type(cause).__name__}: {cause}")
        self.detail = str(self)


class ProviderReplyMalformed(ValueError):
    """The provider body does not have the documented shape; nothing is guessed from it."""
    status: int | None = None


class Transport(Protocol):
    kind: str

    def __call__(self, request: TransportRequest) -> TransportResponse: ...


@dataclass(frozen=True)
class Completion:
    text: str
    stop_class: str  # "normal" | "truncated" | "abnormal" (h2-5-fixes.md s3)
    stop_reason: str
    input_tokens: int | None
    output_tokens: int | None
    model_version: str | None
    status: int | None = None
    # why the reply is abnormal when the stop reason alone does not say it (OpenAI message.refusal)
    abnormal_detail: str | None = None

    @property
    def truncated(self) -> bool:
        return self.stop_class == "truncated"


STOP_CLASSES = ("normal", "truncated", "abnormal")


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


class _Adapter:
    family = ""
    name = ""
    api = ""
    NORMAL_STOPS: tuple[str, ...] = ()
    TRUNCATED_STOPS: tuple[str, ...] = ()

    @classmethod
    def stop_class(cls, stop: str) -> str:
        """Only the provider's normal end is "normal"; an unknown value is "abnormal"."""
        return "normal" if stop in cls.NORMAL_STOPS else "truncated" if stop in cls.TRUNCATED_STOPS \
            else "abnormal"

    def __init__(self, transport: Transport):
        if not callable(transport) or getattr(transport, "kind", None) not in TRANSPORT_KINDS:
            raise ValueError("transport must be callable and declare kind 'synthetic' or 'live'")
        self.transport = transport

    @property
    def transport_kind(self) -> str:
        return self.transport.kind

    def build_request(self, prompt: InterpreterPrompt, settings: SamplingSettings,
                      timeout_s: float) -> TransportRequest:
        if not isinstance(prompt, InterpreterPrompt) or prompt.family != self.family:
            raise ValueError(f"prompt was not built for family {self.family!r}")
        if not isinstance(settings, SamplingSettings):
            raise ValueError("settings must be SamplingSettings")
        system, user = (m.content for m in prompt.messages)
        payload = self._payload(system, user, settings)
        if settings.temperature is not None:
            payload["temperature"] = settings.temperature
        return TransportRequest(self.api, payload, timeout_s)

    def complete(self, prompt: InterpreterPrompt, settings: SamplingSettings, timeout_s: float) -> Completion:
        request = self.build_request(prompt, settings, timeout_s)
        try:
            response = self.transport(request)
        except (TransportFailure, OSError):
            raise
        except Exception as exc:  # only the transport call: errors in our own code are not caught
            raise TransportException(exc) from exc
        if not isinstance(response, TransportResponse) or not isinstance(response.body, Mapping):
            raise ProviderReplyMalformed("transport returned no TransportResponse")
        if not 200 <= response.status < 300:
            raise TransportFailure(retryable=response.status == 429 or response.status >= 500,
                                   detail=f"status {response.status}", status=response.status)
        try:
            return replace(self._parse(response.body), status=response.status)
        except ProviderReplyMalformed as exc:
            exc.status = response.status
            raise

    def _payload(self, system: str, user: str, settings: SamplingSettings) -> dict[str, Any]:
        raise NotImplementedError

    def _parse(self, body: Mapping[str, Any]) -> Completion:
        raise NotImplementedError


class AnthropicMessagesAdapter(_Adapter):
    """Anthropic Messages API shape (family "anthropic")."""
    family = "anthropic"
    name = "anthropic-messages"
    api = "anthropic.messages"
    # Provider-labelled reasoning, not part of the reply; its tokens are in usage.output_tokens.
    THINKING_BLOCKS = ("thinking", "redacted_thinking")
    # docs: platform.claude.com/docs/en/build-with-claude/handling-stop-reasons (2026-12-29)
    NORMAL_STOPS = ("end_turn",)
    TRUNCATED_STOPS = ("max_tokens", "model_context_window_exceeded", "server_timeout")

    def _payload(self, system, user, settings):
        return {"model": settings.model, "max_tokens": settings.max_output_tokens,
                "system": system,
                "messages": [{"role": "user", "content": user}]}

    def _parse(self, body):
        content = body.get("content")
        if not isinstance(content, list) or not all(isinstance(b, Mapping) and (
                b.get("type") in self.THINKING_BLOCKS
                or (b.get("type") == "text" and isinstance(b.get("text"), str))) for b in content):
            raise ProviderReplyMalformed("content must be a list of text and thinking blocks")
        stop = body.get("stop_reason")
        if not isinstance(stop, str):
            raise ProviderReplyMalformed("stop_reason missing")
        usage = body.get("usage") if isinstance(body.get("usage"), Mapping) else {}
        model = body.get("model") if isinstance(body.get("model"), str) else None
        return Completion("".join(b["text"] for b in content if b["type"] == "text"), self.stop_class(stop), stop,
                          _count(usage.get("input_tokens")), _count(usage.get("output_tokens")), model)


class OpenAIChatAdapter(_Adapter):
    """OpenAI Chat Completions API shape (family "openai")."""
    family = "openai"
    name = "openai-chat-completions"
    api = "openai.chat_completions"
    # docs: https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create, choices[].finish_reason and
    # choices[].message.refusal (read 2026-12-29)
    NORMAL_STOPS = ("stop",)
    TRUNCATED_STOPS = ("length",)

    def _payload(self, system, user, settings):
        return {"model": settings.model, "max_completion_tokens": settings.max_output_tokens,
                "n": 1,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}

    def _parse(self, body):
        choices = body.get("choices")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], Mapping):
            raise ProviderReplyMalformed("choices must hold exactly one choice")
        message = choices[0].get("message")
        if not isinstance(message, Mapping):
            raise ProviderReplyMalformed("choice has no message")
        refusal = message.get("refusal")
        if refusal is not None and not isinstance(refusal, str):
            raise ProviderReplyMalformed("message.refusal must be text or null")
        refused = bool(refusal and refusal.strip())
        content = message.get("content")
        if not isinstance(content, str) and not (refused and content is None):
            raise ProviderReplyMalformed("choice has no text content")
        stop = choices[0].get("finish_reason")
        if not isinstance(stop, str):
            raise ProviderReplyMalformed("finish_reason missing")
        usage = body.get("usage") if isinstance(body.get("usage"), Mapping) else {}
        model = body.get("model") if isinstance(body.get("model"), str) else None
        if refused:  # the refusal text is what the model said: keep it as the reply (h2-5-fixes.md s3)
            text = refusal if not content else content + "\n\n[message.refusal]\n" + refusal
            return Completion(text, "abnormal", stop, _count(usage.get("prompt_tokens")),
                              _count(usage.get("completion_tokens")), model,
                              abnormal_detail=f"provider set message.refusal (finish_reason {stop!r})")
        return Completion(content, self.stop_class(stop), stop,
                          _count(usage.get("prompt_tokens")), _count(usage.get("completion_tokens")), model)


ADAPTERS = {cls.family: cls for cls in (AnthropicMessagesAdapter, OpenAIChatAdapter)}
