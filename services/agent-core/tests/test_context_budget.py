from __future__ import annotations

import math

import pytest


def test_context_budget_reserves_output_and_safety_space():
    from bolt_core.context_budget import ContextBudget

    budget = ContextBudget(128_000, 16_384, 4_096, 0.72)

    assert budget.input_limit == 107_520
    assert budget.trigger_tokens == 92_160
    assert budget.remaining_input(90_000) == 17_520
    assert budget.should_compact(92_159) is False
    assert budget.should_compact(92_160) is True


def test_context_budget_uses_hard_input_limit_when_it_precedes_ratio():
    from bolt_core.context_budget import ContextBudget

    budget = ContextBudget(10_000, 2_500, 1_000, 0.75)

    assert budget.input_limit == 6_500
    assert budget.trigger_tokens == 6_500
    assert budget.should_compact(6_500) is True
    assert budget.remaining_input(7_000) == 0


def test_context_budget_uses_exact_ceiling_for_fractional_trigger():
    from bolt_core.context_budget import ContextBudget

    budget = ContextBudget(10, 1, 1, 0.72)

    assert budget.trigger_tokens == 8
    assert budget.should_compact(7) is False
    assert budget.should_compact(8) is True


@pytest.mark.parametrize(
    ("trigger_ratio", "numerator", "denominator"),
    [(0.70, 70, 100), (0.72, 72, 100), (0.75, 75, 100)],
)
def test_context_budget_uses_decimal_ratio_at_64_bit_boundary(
    trigger_ratio, numerator, denominator
):
    from bolt_core.context_budget import ContextBudget

    context_window = 2**63 - 1
    budget = ContextBudget(context_window, 1, 1, trigger_ratio)
    expected = (context_window * numerator + denominator - 1) // denominator

    assert budget.trigger_tokens == expected


@pytest.mark.parametrize("trigger_ratio", [0.70, 0.72, 0.75])
def test_context_budget_accepts_only_safe_trigger_range(trigger_ratio):
    from bolt_core.context_budget import ContextBudget

    assert ContextBudget(8_192, 1_024, 512, trigger_ratio).trigger_ratio == trigger_ratio


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("context_window", 0),
        ("context_window", True),
        ("context_window", 2**63),
        ("max_output_tokens", 0),
        ("max_output_tokens", True),
        ("safety_reserve", 0),
        ("safety_reserve", True),
        ("trigger_ratio", 0.69),
        ("trigger_ratio", 0.76),
        ("trigger_ratio", math.nan),
        ("trigger_ratio", math.inf),
        ("trigger_ratio", -math.inf),
        ("trigger_ratio", True),
    ],
)
def test_context_budget_rejects_invalid_boundaries(field, value):
    from bolt_core.context_budget import ContextBudget

    values = {
        "context_window": 8_192,
        "max_output_tokens": 1_024,
        "safety_reserve": 512,
        "trigger_ratio": 0.72,
    }
    values[field] = value

    with pytest.raises(ValueError, match="invalid context budget"):
        ContextBudget(**values)


def test_context_budget_rejects_reservations_that_consume_the_window():
    from bolt_core.context_budget import ContextBudget

    with pytest.raises(ValueError, match="invalid context budget"):
        ContextBudget(8_192, 7_000, 1_192, 0.72)


@pytest.mark.parametrize("context_used", [-1, True, 1.5, 8_193, 10**400])
def test_context_budget_rejects_invalid_usage(context_used):
    from bolt_core.context_budget import ContextBudget

    budget = ContextBudget(8_192, 1_024, 512, 0.72)

    with pytest.raises(ValueError, match="invalid context usage"):
        budget.should_compact(context_used)
