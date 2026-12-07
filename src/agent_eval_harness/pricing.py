"""Model price table with its source and retrieval date.

Prices live in ``data/pricing.json``, copied from the public pricing page on
the date recorded in the file. Costs computed from it are list-price
estimates: billed amounts can differ (discounts, data residency, batch).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Any

from agent_eval_harness.types import Usage

MILLION = 1_000_000


class PricingError(KeyError):
    """A model has no entry in the price table."""


@dataclass(frozen=True)
class Rates:
    input: float
    output: float
    cache_write: float
    cache_read: float


@dataclass(frozen=True)
class ModelPrice:
    model: str
    base: Rates
    long_context: Rates | None = None
    long_threshold: int = 0

    def rates_for(self, prompt_tokens: int) -> Rates:
        if self.long_context is not None and prompt_tokens > self.long_threshold:
            return self.long_context
        return self.base


@dataclass(frozen=True)
class PriceTable:
    source: str
    retrieved: str
    models: dict[str, ModelPrice]

    def price(self, model: str) -> ModelPrice:
        if model not in self.models:
            raise PricingError(f"no price for model {model!r}; known: {sorted(self.models)}")
        return self.models[model]


def _rates(data: dict[str, Any]) -> Rates:
    return Rates(
        float(data["input"]),
        float(data["output"]),
        float(data["cache_write"]),
        float(data["cache_read"]),
    )


@cache
def load_prices() -> PriceTable:
    text = resources.files("agent_eval_harness").joinpath("data", "pricing.json").read_text("utf-8")
    raw = json.loads(text)
    models = {}
    for name, entry in raw["models"].items():
        long = entry.get("long_context")
        models[name] = ModelPrice(
            model=name,
            base=_rates(entry),
            long_context=_rates(long) if long else None,
            long_threshold=int(long["threshold_prompt_tokens"]) if long else 0,
        )
    return PriceTable(source=str(raw["source"]), retrieved=str(raw["retrieved"]), models=models)


def call_cost(model: str, usage: Usage, table: PriceTable | None = None) -> float:
    """List-price cost of one model call (tiers are decided per request)."""
    price = (table or load_prices()).price(model)
    prompt = usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens
    r = price.rates_for(prompt)
    return (
        usage.input_tokens * r.input
        + usage.output_tokens * r.output
        + usage.cache_write_tokens * r.cache_write
        + usage.cache_read_tokens * r.cache_read
    ) / MILLION
