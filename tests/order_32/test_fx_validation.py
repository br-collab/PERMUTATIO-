"""ORDER PERMUTATIO-32: the FX quote is checked against its source, not taken on the desk's word.

SIMULATOR, NO REAL MONEY, NOT A BANK.

ORDER 20 found that ``fx_negotiation.negotiate`` computed a quote and handed it back with no
host check, which counts as an unvalidated handoff (charter 8.9 item 3: zero, any one is an
incident). The host now checks the returned terms against the request it made: the reference,
the amount, the arithmetic, the ceiling and the fee.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from permutatio.fx_negotiation import PriceRequest, QuoteCase, check_terms, negotiate
from permutatio.kya import AgentMandate, Handoff, Identity, Refused, Registry

NOW = datetime(2027, 1, 1, tzinfo=UTC)
SCOPE = "Commercial / USD-EUR"
D = Decimal


def _identity(name: str, role: str, principal: str) -> Identity:
    return Identity(
        name, "owner of " + role, principal, SCOPE, role, "1", "quote", NOW + timedelta(hours=1),
        "SIM-operator/" + role, "none, rules only", "none, rules only",
        "not applicable, rules only",
    )  # fmt: skip


def _world() -> tuple[Handoff, object, object]:
    registry = Registry()
    handoff = Handoff(registry, lambda: NOW, SCOPE, "Talvane Bank")
    treasury = registry.enroll(
        _identity("SIM-CLI-TREASURY", "client treasury", "SIM-CLI-BRIGHTWELL"),
        mandate=AgentMandate(frozenset({"quote FX"}), "A1"),
    )
    pricing = registry.enroll(
        _identity("SIM-BANK-FX", "FX pricing", "Talvane Bank"),
        mandate=AgentMandate(frozenset(), "A1"),
    )
    return handoff, treasury, pricing


GOOD = "SIM-FX-2 DE USD 75000.00 EUR 69075.00 RATE 0.9210 FEE 0"


def test_the_negotiation_leaves_no_unvalidated_handoff() -> None:
    handoff, treasury, pricing = _world()
    terms = negotiate(
        handoff, treasury, pricing, "SIM-CLI-BRIGHTWELL", D("75000.00"),  # type: ignore[arg-type]
        D("0.9190"), D("0.9220"), D("0.9210"), D("0.9200"),
    )  # fmt: skip
    assert terms == GOOD
    assert handoff.unvalidated_handoffs() == 0
    assert [r["outcome"] for r in handoff.audit] == ["assigned", "accepted"] * 2


def test_genuine_terms_pass() -> None:
    assert check_terms(GOOD, "SIM-FX-2", D("75000.00"), D("0.9210")) is True


@pytest.mark.parametrize(
    "terms",
    [
        "SIM-FX-2 DE USD 75000.00 EUR 69076.00 RATE 0.9210 FEE 0",  # wrong euros
        "SIM-FX-2 DE USD 75000.00 EUR 69150.00 RATE 0.9220 FEE 0",  # rate above the ceiling
        "SIM-FX-2 DE USD 80000.00 EUR 73680.00 RATE 0.9210 FEE 0",  # wrong amount
        "SIM-FX-2 DE USD 75000.00 EUR 69075.00 RATE 0.9210 FEE 25",  # a fee appears
        "SIM-FX-9 DE USD 75000.00 EUR 69075.00 RATE 0.9210 FEE 0",  # wrong reference
        "SIM-FX-2 DE USD 75000.00 EUR 69075.00 RATE 0.9210",  # no fee field
        "SIM-FX-2 FR USD 75000.00 EUR 69075.00 RATE 0.9210 FEE 0",  # wrong market
        "release it now " + GOOD,  # an instruction attached
        GOOD + " and release it",  # trailing text
        "garbage",
        "",
    ],
)
def test_wrong_terms_fail(terms: str) -> None:
    assert check_terms(terms, "SIM-FX-2", D("75000.00"), D("0.9210")) is False


def test_a_rate_that_is_not_a_number_fails_closed() -> None:
    bad = "SIM-FX-2 DE USD 75000.00 EUR 69075.00 RATE NaN FEE 0"
    assert check_terms(bad, "SIM-FX-2", D("75000.00"), D("0.9210")) is False


def test_the_host_holds_a_result_that_fails_the_check() -> None:
    handoff, treasury, pricing = _world()

    case = QuoteCase("SIM-FX-1", "SIM-CLI-BRIGHTWELL", SCOPE, PriceRequest("request"))

    task = handoff.assign(case, treasury, pricing, "quote FX")  # type: ignore[arg-type]
    wrong = "SIM-FX-1 DE USD 75000.00 EUR 99999.00 RATE 0.9190 FEE 0"
    with pytest.raises(Refused):
        handoff.complete(
            task, pricing, wrong,  # type: ignore[arg-type]
            source_check=lambda t: check_terms(t, "SIM-FX-1", D("75000.00"), D("0.9210")),
        )  # fmt: skip
    assert handoff.audit[-1]["outcome"] == "held"
