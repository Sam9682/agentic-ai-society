"""Shared base for versioned domain models."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

SCHEMA_VERSION: Literal[1] = 1


class CasModel(BaseModel):
    """Base model: strict about unknown fields, carries ``schema_version: 1``."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: Literal[1] = SCHEMA_VERSION
