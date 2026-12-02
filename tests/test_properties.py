"""Property tests on the reservation invariants (order acceptance: 1,000 examples).

Whatever sequence of standing-authority requests and releases arrives for one
retail client group, the books must hold:

* nothing reserved above the per-payment ceiling;
* total reserved never above the group outstanding limit;
* available plus reserved always equals what was funded;
* every entity trial balance is zero;
* a refusal or escalation posts nothing and creates no reservation.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from permutatio.ledger import Account, AccountType, EventStore, Ledger, PositionState, Posting
from permutatio.money import Currency, Money
from permutatio.refdata import load_reference_data
from permutatio.reservations import (
    Authority,
    Outcome,
    RateQuote,
    ReservationEngine,
    ReservationRequest,
    ReservationStatus,
)
from tests.conftest import NOW

REFDATA = load_reference_data()
FUNDED = Decimal("200000.00")
CEILING = REFDATA.limits.segments["RETAIL"].per_payment_ceiling_usd
GROUP_LIMIT = REFDATA.limits.segments["RETAIL"].group_outstanding_limit_usd
DDA = "SIM-DDA-ANA-USD"
RATE = RateQuote(Currency.USD, Decimal("1"), NOW, "SYNTHETIC-REF")

amounts = st.integers(min_value=1, max_value=6_000_000).map(lambda c: Decimal(c).scaleb(-2))
steps = st.lists(st.tuples(amounts, st.booleans()), min_size=1, max_size=12)


def _fresh() -> tuple[Ledger, ReservationEngine]:
    store = EventStore(":memory:")
    led = Ledger(store, REFDATA)
    led.open_account(
        Account(
            "SIM-CB-NA-USD", "TB-NA", AccountType.CENTRAL_BANK_SETTLEMENT, Currency.USD, "TB-NA"
        ),
        "open:cb",
    )
    led.open_account(
        Account(DDA, "TB-NA", AccountType.CLIENT_DDA, Currency.USD, "SIM-CLI-ANA"), "open:dda"
    )
    led.post(
        [
            Posting("SIM-CB-NA-USD", PositionState.SETTLED_CASH, FUNDED),
            Posting(DDA, PositionState.SETTLED_CASH, -FUNDED),
        ],
        "fund",
        "synthetic opening deposit",
    )
    return led, ReservationEngine(store, led, REFDATA)


@settings(max_examples=1000, deadline=None)
@given(steps=steps)
def test_reservation_invariants_hold_for_any_sequence(steps: list[tuple[Decimal, bool]]) -> None:
    led, engine = _fresh()
    for i, (amount, release_after) in enumerate(steps):
        postings_before = len(led.store.events("POSTING"))
        request = ReservationRequest(
            request_key=f"k{i}",
            payment_id=f"PAY-{i}",
            obligation_id=f"OBL-{i}",
            client_id="SIM-CLI-ANA",
            debit_account_id=DDA,
            beneficiary_id=f"SIM-BEN-{i}",
            underlying_debtor="SIM-CLI-ANA",
            underlying_creditor=f"SIM-CRED-{i}",
            amount=Money(amount, Currency.USD),
            authority=Authority.STANDING,
        )
        decision = engine.reserve(request, RATE, NOW)
        if decision.outcome is Outcome.RESERVED:
            assert amount <= CEILING
            if release_after:
                engine.transition(f"RSV-k{i}", ReservationStatus.RELEASED, f"rel{i}")
        else:
            assert len(led.store.events("POSTING")) == postings_before
            assert engine.status_of_payment(f"PAY-{i}") is None

        reserved = led.balance(DDA, PositionState.RESERVED)
        assert reserved <= GROUP_LIMIT
        assert led.available(DDA) + reserved == FUNDED
        assert led.entity_trial_balance("TB-NA", Currency.USD) == 0
