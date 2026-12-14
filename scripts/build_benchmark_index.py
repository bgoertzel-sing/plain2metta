"""Rebuild benchmarks/specs/INDEX.json from the O1-O4 manifests (validates each first).

Run after an approved edit to a manifest: bump that manifest's "version", then
    PYTHONPATH=src python3 scripts/build_benchmark_index.py
Refuses to write if any manifest fails validation.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from specatom_hs import benchmark_spec as bs  # noqa: E402


def build(directory: Path = bs.DEFAULT_DIR, pack_version: int = 1) -> dict:
    specs = {}
    for sid in sorted(bs.EXPECTED):
        spec = bs.load_spec_file(directory / f"{sid}.json")
        specs[sid] = {"path": f"{sid}.json", "version": spec["version"], "content_hash": bs.spec_hash(spec)}
    return {"schema": bs.INDEX_SCHEMA, "pack_version": pack_version, "specs": specs}


if __name__ == "__main__":
    index = build()
    (bs.DEFAULT_DIR / "INDEX.json").write_text(json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for sid, entry in index["specs"].items():
        print(sid, entry["version"], entry["content_hash"])
