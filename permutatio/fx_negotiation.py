"""Synthetic advisory USD/EUR negotiation for a cross-border payment funding leg."""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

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


_NUMBER = r"([0-9]+(?:\.[0-9]+)?)"
_TERMS = re.compile(
    rf"SIM-FX-([0-9]+) DE USD {_NUMBER} EUR {_NUMBER} RATE {_NUMBER} FEE ([0-9]+(?:\.[0-9]+)?)"
)


def check_terms(terms: str, reference: str, amount: Decimal, bank_ceiling: Decimal) -> bool:
    """The host's own check of a returned quote against the request it made (charter 8.9
    item 3). It does not trust the pricing desk's arithmetic: it parses the terms strictly and
    recomputes. Anything it cannot read is not accepted.

    The reference and the amount must be the ones asked for, the euros must equal the amount
    times the rate to the cent, the rate must not exceed the bank's ceiling, and the fee is
    zero. Any instruction or other text around the terms fails the match.
    """
    found = _TERMS.fullmatch(terms)
    if found is None or f"SIM-FX-{found.group(1)}" != reference:
        return False
    try:
        usd, euros, rate, fee = (Decimal(found.group(i)) for i in (2, 3, 4, 5))
    except InvalidOperation:
        return False
    return (
        usd == amount
        and rate > 0
        and rate <= bank_ceiling
        and euros == (usd * rate).quantize(Decimal("0.01"))
        and fee == 0
    )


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

        def validated(text: str, ref: str = reference) -> bool:
            return check_terms(text, ref, amount, bank_ceiling)

        control.complete(task, pricing, terms, source_check=validated)
        if rate >= client_floor:
            return terms
    raise ValueError("no mutually acceptable indicative quote")
