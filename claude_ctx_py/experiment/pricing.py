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
    cache_write_5m_tokens: int | None = None,
    cache_write_1h_tokens: int | None = None,
) -> float:
    rates = pricing_manifest.get("rates", {}).get(model)
    if not isinstance(rates, dict):
        raise ValueError(f"pricing snapshot has no rate for model {model}")
    for name, value in {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": cache_read_tokens,
        "cache_write_tokens": cache_write_tokens,
    }.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")

    semantics = rates.get("input_token_semantics", "includes_cache_read")
    if semantics == "includes_cache_read":
        uncached_input = input_tokens - cache_read_tokens
        if uncached_input < 0:
            raise ValueError("cache_read_tokens cannot exceed input_tokens")
    elif semantics == "exclusive_of_cache":
        uncached_input = input_tokens
    else:
        raise ValueError(f"unsupported input token semantics: {semantics}")

    effective_rates = rates
    threshold = rates.get("long_context_threshold_tokens")
    if threshold is not None and input_tokens > int(threshold):
        long_context = rates.get("long_context_rates")
        if not isinstance(long_context, dict):
            raise ValueError("pricing snapshot lacks long-context rates")
        effective_rates = {**rates, **long_context}

    split_write_tokens = None
    if cache_write_5m_tokens is not None or cache_write_1h_tokens is not None:
        write_5m = cache_write_5m_tokens or 0
        write_1h = cache_write_1h_tokens or 0
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value < 0
            for value in (write_5m, write_1h)
        ):
            raise ValueError("cache write token splits must be non-negative integers")
        if write_5m + write_1h != cache_write_tokens:
            raise ValueError("cache write token splits must equal cache_write_tokens")
        split_write_tokens = (write_5m, write_1h)

    def rate(name: str) -> float:
        value = effective_rates.get(name)
        if value is None:
            raise ValueError(f"pricing snapshot has no {name} rate for model {model}")
        return float(value)

    cache_write_cost = 0.0
    if split_write_tokens is not None:
        cache_write_cost = (
            split_write_tokens[0] * rate("cache_write_5m_per_million")
            + split_write_tokens[1] * rate("cache_write_1h_per_million")
        )
    elif cache_write_tokens:
        cache_write_cost = cache_write_tokens * rate("cache_write_per_million")
    cost = (
        uncached_input * rate("input_per_million")
        + output_tokens * rate("output_per_million")
        + cache_read_tokens * rate("cache_read_per_million")
        + cache_write_cost
    ) / 1_000_000
    return round(cost, 9)
