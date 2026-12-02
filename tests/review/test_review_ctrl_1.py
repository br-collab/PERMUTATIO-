"""Control acceptance checks. Copy this file into PERMUTATIO/tests/."""

from datetime import date
from decimal import Decimal

from permutatio.ledger import Ledger, PositionState, Posting
from permutatio.rails import Funding, funding
from permutatio.sweeps import position

ACCOUNT = "SIM-DDA-ANA-USD"
SETTLEMENT = "SIM-CB-NA-USD"
CASH = PositionState.SETTLED_CASH


def test_committed_outflow_reduces_todays_funding(ledger: Ledger) -> None:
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


def test_spendable_cash_includes_matured_inflow(ledger: Ledger) -> None:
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


def test_location_displays_late_settlement_while_cash_is_held() -> None:
    from permutatio.messages.lab import MessageLab

    lab = MessageLab.fresh()
    payment = lab.unresolved_payment()
    lab.clearer.confirm_not_released(payment)
    lab.resolve_not_executed(payment, "ops.a", "risk.b")
    receipt = lab.clearer.settle_at_fed(payment)
    location = lab.where(payment)
    assert location.fed == receipt, location.place
