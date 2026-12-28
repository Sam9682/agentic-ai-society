"""Benchmark task generation (splits, freeze gate and evaluator live in later tasks)."""

from cli_agentic_society.bench.generators import (
    DATASET_REF,
    DIFFICULTIES,
    FAMILIES,
    GENERATOR_VERSIONS,
    GeneratedTask,
    build_manifest,
    dedupe_by_structure,
    generate_dataset,
    generate_tasks,
    write_manifest,
)

from cli_agentic_society.bench.splits import (
    FreezeError,
    FreezeGate,
    Splits,
    assign_split,
    build_splits,
)

__all__ = [
    "FreezeError",
    "FreezeGate",
    "Splits",
    "assign_split",
    "build_splits",
    "DATASET_REF",
    "DIFFICULTIES",
    "FAMILIES",
    "GENERATOR_VERSIONS",
    "GeneratedTask",
    "build_manifest",
    "dedupe_by_structure",
    "generate_dataset",
    "generate_tasks",
    "write_manifest",
]
