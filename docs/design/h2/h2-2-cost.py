"""Prints the H2.3 cost table of h2-2-cost.md. No model call, no network.
Usage: PYTHONPATH=src python3 docs/design/h2/h2-2-cost.py"""
from pathlib import Path

from specatom_hs.interpreter_prompt import build_interpreter_prompt

ROOT = Path(__file__).resolve().parents[3]
DOCS = ("01_greeting", "02_task_list", "03_forecast")
REPEATS, MAX_CALLS = 3, 3                    # planned runs per document; HarnessBounds.max_calls
BYTES_PER_TOKEN = 3                          # assumed; the upper limit uses 1 byte per token
FRAMING = 200                                # assumed per-call allowance for provider framing (limit only)
OUT_TOKENS, MAX_OUT = 8_000, 32_000          # assumed (thinking + JSON); SamplingSettings limit
PRICES = (("claude-sonnet-5-6", 2, 10), ("claude-opus-5-6", 4, 20), ("gpt-6.2-sol", 2, 10),
          ("gpt-6.3-astra", 8, 40), ("gemini-4-neon", 3, 15), ("gemini-4-carbon", 4, 20))


def prompt_bytes(stem):
    source = (ROOT / "examples" / "evaluation" / f"{stem}.plain").read_bytes()
    return [len(m.content.encode()) for m in build_interpreter_prompt(source, stem, "anthropic").messages]


def main():
    sizes = {d: prompt_bytes(d) for d in DOCS}
    for d, (s, u) in sizes.items():
        print(f"| {d} | {s} | {u} | {s + u} | {round((s + u) / BYTES_PER_TOKEN)} |")
    total = sum(s + u for s, u in sizes.values())
    calls = len(DOCS) * REPEATS
    tin, tout = round(total / BYTES_PER_TOKEN) * REPEATS, calls * OUT_TOKENS
    uin, uout = (total * REPEATS + calls * FRAMING) * MAX_CALLS, calls * MAX_CALLS * MAX_OUT
    print(f"expected: {calls} calls, {tin} in, {tout} out; limit: {calls * MAX_CALLS} calls, {uin} in, {uout} out")
    for name, pin, pout in PRICES:
        print(f"| {name} | {pin} | {pout} | {(tin * pin + tout * pout) / 1e6:.2f} | {(uin * pin + uout * pout) / 1e6:.2f} |")


if __name__ == "__main__":
    main()
