"""Synthetic advisory USD/EUR negotiation for a cross-border payment funding leg."""

from dataclasses import dataclass
from decimal import Decimal

from permutatio.kya import Credential, Handoff


@dataclass(frozen=True)
class PriceRequest:
    value: str


@dataclass(frozen=True)
class QuoteCase:
    reference: str
    client: str
    scope: str
    evidence: PriceRequest


def negotiate(
    control: Handoff,
    treasury: Credential,
    pricing: Credential,
    client: str,
    amount: Decimal,
    first_offer: Decimal,
    counter_bid: Decimal,
    bank_ceiling: Decimal,
    client_floor: Decimal,
) -> str:
    """Two recorded requests. EUR per USD, fixed synthetic prices, zero fee."""
    if not all(
        x.is_finite() and x > 0
        for x in (amount, first_offer, counter_bid, bank_ceiling, client_floor)
    ):
        raise ValueError("amount and FX rates must be finite and positive")
    requests = ("request indicative EUR per USD", f"counter at {counter_bid} EUR per USD")
    for number, request_text in enumerate(requests, start=1):
        reference = f"SIM-FX-{number}"
        request = f"DE supplier; sell USD {amount}; {request_text}"
        case = QuoteCase(reference, client, control.scope, PriceRequest(request))
        task = control.assign(case, treasury, pricing, "quote FX")
        rate = min(first_offer if number == 1 else counter_bid, bank_ceiling)
        euros = (amount * rate).quantize(Decimal("0.01"))
        terms = f"{reference} DE USD {amount} EUR {euros} RATE {rate} FEE 0"
        control.complete(task, pricing, terms)
        if rate >= client_floor:
            return terms
    raise ValueError("no mutually acceptable indicative quote")
