"""API-equivalent cost derivation from frozen pricing snapshots."""

from __future__ import annotations

from typing import Any


def derive_cost_usd(
    pricing_manifest: dict[str, Any],
    *,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    rates = pricing_manifest.get("rates", {}).get(model)
    if not isinstance(rates, dict):
        raise ValueError(f"pricing snapshot has no rate for model {model}")
    uncached_input = input_tokens - cache_read_tokens
    if uncached_input < 0:
        raise ValueError("cache_read_tokens cannot exceed input_tokens")
    cost = (
        uncached_input * float(rates["input_per_million"])
        + output_tokens * float(rates["output_per_million"])
        + cache_read_tokens * float(rates["cache_read_per_million"])
        + cache_write_tokens * float(rates["cache_write_per_million"])
    ) / 1_000_000
    return round(cost, 9)
