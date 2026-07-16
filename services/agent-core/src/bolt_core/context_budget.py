"""Validated model-aware context budget and compaction threshold."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
import math


_MAX_CONTEXT_TOKENS = 2**63 - 1


@dataclass(frozen=True)
class ContextBudget:
    context_window: int
    max_output_tokens: int
    safety_reserve: int
    trigger_ratio: float = 0.72
    input_limit: int = field(init=False)
    trigger_tokens: int = field(init=False)

    def __post_init__(self) -> None:
        integers = (
            self.context_window,
            self.max_output_tokens,
            self.safety_reserve,
        )
        if any(
            type(value) is not int or not 0 < value <= _MAX_CONTEXT_TOKENS
            for value in integers
        ):
            raise ValueError("invalid context budget")
        if (
            isinstance(self.trigger_ratio, bool)
            or not isinstance(self.trigger_ratio, (int, float))
            or not math.isfinite(self.trigger_ratio)
            or not 0.70 <= self.trigger_ratio <= 0.75
        ):
            raise ValueError("invalid context budget")
        input_limit = self.context_window - self.max_output_tokens - self.safety_reserve
        if input_limit <= 0:
            raise ValueError("invalid context budget")
        object.__setattr__(self, "input_limit", input_limit)
        numerator, denominator = Decimal(str(self.trigger_ratio)).as_integer_ratio()
        ratio_tokens = (
            self.context_window * numerator + denominator - 1
        ) // denominator
        object.__setattr__(self, "trigger_tokens", min(ratio_tokens, input_limit))

    def should_compact(self, context_used: int) -> bool:
        _validate_usage(context_used, self.context_window)
        return context_used >= self.trigger_tokens

    def remaining_input(self, context_used: int) -> int:
        _validate_usage(context_used, self.context_window)
        return max(0, self.input_limit - context_used)


def _validate_usage(value: object, context_window: int) -> None:
    if type(value) is not int or not 0 <= value <= context_window:
        raise ValueError("invalid context usage")
