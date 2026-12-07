"""List-price cost per call, including cache tokens and Haiku's long-context tier."""

from __future__ import annotations

import pytest

from agent_eval_harness.pricing import (
    ModelPrice,
    PriceTable,
    PricingError,
    Rates,
    call_cost,
    load_prices,
)
from agent_eval_harness.types import Usage

M = 1_000_000

# Per million tokens: input, output, cache write, cache read.
EXPECTED = {
    "claude-opus-5-5": (4.0, 20.0, 5.0, 0.20),
    "claude-sonnet-5-5": (2.0, 10.0, 2.5, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}
HAIKU_LONG = (0.50, 2.50, 0.625, 0.05)


def _usage(i: int = 0, o: int = 0, cw: int = 0, cr: int = 0) -> Usage:
    return Usage(input_tokens=i, output_tokens=o, cache_write_tokens=cw, cache_read_tokens=cr,
                 model_calls=1)


def test_table_metadata() -> None:
    table = load_prices()
    assert table is load_prices()  # cached
    assert table.source.startswith("https://") and table.retrieved == "2026-12-07"
    assert set(table.models) == set(EXPECTED)


@pytest.mark.parametrize("model", sorted(EXPECTED))
def test_rates_match_the_pinned_prices(model: str) -> None:
    rates = load_prices().price(model).base
    assert (rates.input, rates.output, rates.cache_write, rates.cache_read) == EXPECTED[model]


@pytest.mark.parametrize("model", sorted(EXPECTED))
def test_each_token_kind_at_its_rate(model: str) -> None:
    i, o, cw, cr = EXPECTED[model]
    n = 100_000  # the largest prompt that stays in Haiku's base tier
    assert call_cost(model, _usage(i=n)) == pytest.approx(i * n / M)
    assert call_cost(model, _usage(o=M)) == pytest.approx(o)
    assert call_cost(model, _usage(cw=n)) == pytest.approx(cw * n / M)
    assert call_cost(model, _usage(cr=n)) == pytest.approx(cr * n / M)


def test_opus_mixed_call() -> None:
    usage = _usage(i=12_000, o=3_000, cw=40_000, cr=150_000)
    expected = (12_000 * 4.0 + 3_000 * 20.0 + 40_000 * 5.0 + 150_000 * 0.20) / M
    assert call_cost("claude-opus-5-5", usage) == pytest.approx(expected)
    assert expected == pytest.approx(0.338)


def test_sonnet_mixed_call() -> None:
    usage = _usage(i=1_000, o=500, cw=2_000, cr=10_000)
    expected = (1_000 * 2.0 + 500 * 10.0 + 2_000 * 2.5 + 10_000 * 0.10) / M
    assert call_cost("claude-sonnet-5-5", usage) == pytest.approx(expected)
    assert expected == pytest.approx(0.013)


def test_opus_and_sonnet_have_no_long_tier() -> None:
    for model in ("claude-opus-5-5", "claude-sonnet-5-5"):
        price = load_prices().price(model)
        assert price.long_context is None
        assert price.rates_for(10**9) == price.base
        assert call_cost(model, _usage(i=500_000)) == pytest.approx(500_000 * EXPECTED[model][0]
                                                                     / M)


def test_haiku_short_tier() -> None:
    usage = _usage(i=40_000, o=2_000, cw=10_000, cr=50_000)  # prompt exactly 100,000
    expected = (40_000 * 0.10 + 2_000 * 0.50 + 10_000 * 0.125 + 50_000 * 0.01) / M
    assert call_cost("claude-haiku-5-5", usage) == pytest.approx(expected)


def test_haiku_long_tier_above_100k_prompt_tokens() -> None:
    i, o, cw, cr = HAIKU_LONG
    usage = _usage(i=40_001, o=2_000, cw=10_000, cr=50_000)  # prompt 100,001
    expected = (40_001 * i + 2_000 * o + 10_000 * cw + 50_000 * cr) / M
    assert call_cost("claude-haiku-5-5", usage) == pytest.approx(expected)
    # Output tokens do not count toward the threshold.
    assert call_cost("claude-haiku-5-5", _usage(i=100_000, o=900_000)) == pytest.approx(
        (100_000 * 0.10 + 900_000 * 0.50) / M)
    assert call_cost("claude-haiku-5-5", _usage(i=100_001)) == pytest.approx(100_001 * i / M)
    # Cache reads alone can push a request into the long tier.
    assert call_cost("claude-haiku-5-5", _usage(i=10, cr=100_000)) == pytest.approx(
        (10 * i + 100_000 * cr) / M)


def test_haiku_tier_object() -> None:
    price = load_prices().price("claude-haiku-5-5")
    assert price.long_threshold == 100_000
    assert price.rates_for(100_000) == price.base
    assert price.rates_for(100_001) == price.long_context == Rates(*HAIKU_LONG)


def test_zero_usage_costs_nothing() -> None:
    assert call_cost("claude-opus-5-5", Usage()) == 0.0


def test_unknown_model() -> None:
    with pytest.raises(PricingError, match="claude-unknown"):
        call_cost("claude-unknown", _usage(i=1))
    with pytest.raises(KeyError):
        load_prices().price("gpt-4o")


def test_custom_table() -> None:
    table = PriceTable(source="test", retrieved="today", models={
        "m": ModelPrice("m", base=Rates(1.0, 2.0, 3.0, 4.0))})
    assert call_cost("m", _usage(i=M, o=M, cw=M, cr=M), table) == pytest.approx(10.0)
    with pytest.raises(PricingError):
        call_cost("claude-opus-5-5", _usage(i=1), table)
