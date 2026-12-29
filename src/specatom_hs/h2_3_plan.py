"""H2.3 constants fixed by the run plan (docs/design/h2/h2-3-run-plan.md). No I/O, no network."""

from __future__ import annotations

DOCS = ("01_greeting", "02_task_list", "03_forecast")
FIRST = ("01_greeting", 1)
ORDER = [FIRST] + [(d, r) for r in (1, 2, 3) for d in DOCS if (d, r) != FIRST]
MAX_ATTEMPTS = 2
PLAN_LIMIT = "9"
PLAN_PRICES = ("2", "10")  # dollars per 1M input, output tokens; both models (h2-2-cost.md)

# s7a: disputed hand moves; True where the review names a hole as better (rule D1)
DISPUTED = {"R-FORECAST-4": True, "R-GREET-1": True, "R-FORECAST-1": False}
GAP_CLAUSES = ("FORECAST-3", "TASK-1", "GREET-2")  # s7b
# s10: free-text lists no program can match; they never decide a class
SET_ASIDE = ("reading.assertions", "reading.alternatives")
NARROW_REFUSALS = ("unknown_move_class", "sink_unavailable", "bad_envelope")
CLASSES = ("model wrong", "hand trace wrong", "both defensible")


def slot_name(doc: str, repeat: int) -> str:
    return f"{doc}-r{repeat}"


def source_path(doc: str) -> str:
    return f"examples/evaluation/{doc}.plain"
