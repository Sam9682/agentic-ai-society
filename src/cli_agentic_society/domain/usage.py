"""Usage with provenance; nulls always carry a reason (Requirement 11.2)."""
from __future__ import annotations

from enum import StrEnum

from pydantic import Field, model_validator

from cli_agentic_society.domain.base import CasModel

USAGE_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cached_tokens",
    "reasoning_tokens",
    "cost",
    "currency",
)


class UsageProvenance(StrEnum):
    MEASURED = "measured"
    REPORTED = "reported"
    ESTIMATED = "estimated"
    UNAVAILABLE = "unavailable"


class Usage(CasModel):
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    # Subset of input_tokens, never added on top of them.
    cached_tokens: int | None = Field(default=None, ge=0)
    reasoning_tokens: int | None = Field(default=None, ge=0)
    cost: float | None = Field(default=None, ge=0)
    currency: str | None = None
    usage_provenance: UsageProvenance
    missing_reasons: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_honesty(self) -> Usage:
        for name in USAGE_FIELDS:
            value = getattr(self, name)
            reason = self.missing_reasons.get(name)
            if value is None and not reason:
                raise ValueError(f"usage field {name!r} is null without a missing reason")
            if value is not None and name in self.missing_reasons:
                raise ValueError(f"usage field {name!r} has a value and a missing reason")
        unknown = set(self.missing_reasons) - set(USAGE_FIELDS)
        if unknown:
            raise ValueError(f"missing_reasons for unknown fields: {sorted(unknown)}")
        if self.cost is not None and self.currency is None:
            raise ValueError("cost requires a currency")
        if (
            self.cached_tokens is not None
            and self.input_tokens is not None
            and self.cached_tokens > self.input_tokens
        ):
            raise ValueError("cached_tokens is a subset of input_tokens")
        return self
