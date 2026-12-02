"""Review CTRL-1, F03: one spendable-cash rule in every view.

Supplied by the reviewer (OpenAI Daybreak, 2 Dec 2026), unchanged apart from this note.
The first test failed on the reviewed archive and passes since PR #24. SIMULATOR, NO REAL MONEY.
"""

from datetime import date
from decimal import Decimal

from permutatio.ledger import Ledger, PositionState, Posting
from permutatio.rails import Funding, funding
from permutatio.reservations import ReservationEngine
from permutatio.sweeps import position
from tests.conftest import NOW, RequestFactory, usd_rate

ACCOUNT = "SIM-DDA-ANA-USD"
SETTLEMENT = "SIM-CB-NA-USD"
CASH = PositionState.SETTLED_CASH


def test_f03_committed_outflow_reduces_todays_funding(ledger: Ledger) -> None:
    today = date(2027, 3, 3)
    tomorrow = date(2027, 3, 4)
    opening = ledger.available(ACCOUNT, as_of=today)
    committed = Decimal("250.00")
    ledger.post(
        [Posting(ACCOUNT, CASH, committed), Posting(SETTLEMENT, CASH, -committed)],
        "review-commit",
        "Tomorrow's committed disbursement",
        value_date=tomorrow,
    )
    assert ledger.available(ACCOUNT) == opening - committed
    result, detail = funding(position(ledger, ACCOUNT, today), opening)
    assert result is not Funding.FUNDED, detail


def test_f03_spendable_cash_includes_matured_inflow(ledger: Ledger) -> None:
    day = date(2027, 3, 3)
    opening = ledger.available(ACCOUNT, as_of=day)
    credit = Decimal("125.00")
    ledger.post(
        [Posting(ACCOUNT, CASH, -credit), Posting(SETTLEMENT, CASH, credit)],
        "review-inflow",
        "Settled incoming cash",
        value_date=day,
    )
    assert ledger.available(ACCOUNT, as_of=day) == opening + credit


def test_f03_reservation_counts_matured_credit(
    engine: ReservationEngine,
    make_request: RequestFactory,
) -> None:
    credit = Decimal("125.00")
    ledger = engine.ledger
    ledger.post(
        [Posting(ACCOUNT, CASH, -credit), Posting(SETTLEMENT, CASH, credit)],
        "matured-credit",
        "Incoming settled cash",
        value_date=NOW.date(),
    )
    expected = ledger.available(ACCOUNT, as_of=NOW.date())
    request = make_request("maturity", "SIM-CLI-ANA", ACCOUNT, "100.00")
    engine.reserve(request, usd_rate(), NOW)
    inputs = engine.store.events("DECISION")[-1].payload["inputs"]
    assert Decimal(inputs["available_funds"]) == expected
