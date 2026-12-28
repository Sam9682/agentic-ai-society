"""Regenerate benchmarks/manifests/cas-benchmark-v1.yaml (public metadata only)."""
from __future__ import annotations

from pathlib import Path

from cli_agentic_society.bench import generate_dataset, write_manifest

SEED = 42
PER_CELL = 30

if __name__ == "__main__":
    tasks = generate_dataset(SEED, PER_CELL)
    root = Path(__file__).resolve().parent.parent
    out = root / "benchmarks" / "manifests" / "cas-benchmark-v1.yaml"
    manifest = write_manifest(tasks, SEED, PER_CELL, out)
    print(len(tasks), manifest["manifest_hash"])
