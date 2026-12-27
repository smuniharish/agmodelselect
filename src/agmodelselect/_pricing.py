"""Deterministic token-rate arithmetic without exchange-rate assumptions."""

from datetime import date
from decimal import Context, Decimal, localcontext

from .contracts import CostEstimate, CostStatus, TokenEstimate
from .profile import PricingProfile, PricingUnit


def _estimate_cost(
    pricing: PricingProfile | None, tokens: TokenEstimate | None, currency: str, today: date
) -> tuple[CostStatus, CostEstimate | None]:
    if tokens is None:
        return CostStatus.NO_TOKEN_ESTIMATE, None
    if pricing is None:
        return CostStatus.NO_PRICING, None
    # Rates apply from the start of their effective date in UTC, never before.
    if pricing.effective_date > today:
        return CostStatus.PRICING_NOT_EFFECTIVE, None
    if pricing.currency != currency:
        return CostStatus.CURRENCY_MISMATCH, None
    inputs = tokens.input_tokens + tokens.reserved_system_tokens - tokens.cached_input_tokens
    segments = (
        (inputs, pricing.input_token_price),
        (tokens.cached_input_tokens, pricing.cached_input_token_price),
        (tokens.output_tokens, pricing.output_token_price),
    )
    if any(count and rate is None for count, rate in segments):
        return CostStatus.MISSING_RATE, None
    units = 10**6 if pricing.unit == PricingUnit.PER_MILLION_TOKENS else 1
    with localcontext(Context(prec=50)):
        regular, cached, output = (
            count * rate / units if count and rate is not None else Decimal(0)
            for count, rate in segments
        )
        total = regular + cached + output
    return CostStatus.KNOWN, CostEstimate(
        currency=pricing.currency,
        input_cost=regular,
        cached_input_cost=cached,
        output_cost=output,
        total=total,
        pricing_source=pricing.source,
        effective_date=pricing.effective_date,
        unit=pricing.unit,
    )
