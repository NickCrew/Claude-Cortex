"""Cost-accounting tests for provider-specific token semantics."""

from pathlib import Path

import pytest

from claude_ctx_py.experiment.manifests import load_and_verify_manifest
from claude_ctx_py.experiment.pricing import derive_cost_usd


REPO_ROOT = Path(__file__).resolve().parents[2]
PRICING = (
    REPO_ROOT
    / "data/model-workflow-experiment/pricing-api-equivalent-v1.json"
)


@pytest.mark.unit
def test_frozen_api_equivalent_pricing_has_provenance_and_is_not_paid_ready() -> None:
    pricing = load_and_verify_manifest(PRICING)

    assert pricing["paid_run_ready"] is False
    assert {source["provider"] for source in pricing["pricing_sources"]} == {
        "anthropic",
        "openai",
        "aws-bedrock",
    }


@pytest.mark.unit
def test_claude_cost_treats_base_input_as_exclusive_of_cache() -> None:
    pricing = load_and_verify_manifest(PRICING)

    cost = derive_cost_usd(
        pricing,
        model="claude-sonnet-5",
        input_tokens=100,
        output_tokens=20,
        cache_read_tokens=50,
        cache_write_tokens=30,
        cache_write_5m_tokens=20,
        cache_write_1h_tokens=10,
    )

    assert cost == pytest.approx(0.0005)


@pytest.mark.unit
def test_claude_cache_write_duration_is_required_for_costing() -> None:
    pricing = load_and_verify_manifest(PRICING)

    with pytest.raises(ValueError, match="cache_write_per_million"):
        derive_cost_usd(
            pricing,
            model="claude-sonnet-5",
            input_tokens=100,
            output_tokens=20,
            cache_write_tokens=30,
        )


@pytest.mark.unit
def test_openai_cached_input_is_not_double_charged() -> None:
    pricing = load_and_verify_manifest(PRICING)

    cost = derive_cost_usd(
        pricing,
        model="gpt-5.6-sol",
        input_tokens=100,
        output_tokens=20,
        cache_read_tokens=50,
    )

    assert cost == pytest.approx(0.00062)


@pytest.mark.unit
def test_openai_long_context_rates_apply_to_full_request() -> None:
    pricing = load_and_verify_manifest(PRICING)

    cost = derive_cost_usd(
        pricing,
        model="gpt-5.6-sol",
        input_tokens=272001,
        output_tokens=10,
    )

    assert cost == pytest.approx(2.176308)


@pytest.mark.unit
def test_grok_undocumented_cache_write_rate_fails_only_when_used() -> None:
    pricing = load_and_verify_manifest(PRICING)

    assert derive_cost_usd(
        pricing,
        model="global.xai.grok-4.6",
        input_tokens=100,
        output_tokens=20,
    ) == pytest.approx(0.00032)
    with pytest.raises(ValueError, match="cache_write_per_million"):
        derive_cost_usd(
            pricing,
            model="global.xai.grok-4.6",
            input_tokens=100,
            output_tokens=20,
            cache_write_tokens=1,
        )
