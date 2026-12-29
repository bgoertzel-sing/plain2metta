#!/usr/bin/env python3
"""H2.3 run: see docs/design/h2/h2-3-run-plan.md. Run from the repository root."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from specatom_hs.h2_3_run import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
