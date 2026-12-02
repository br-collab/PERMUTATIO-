from dataclasses import replace
from decimal import Decimal as D

import pytest

from permutatio.ledger import PositionState, Posting
from permutatio.sweeps import SweepError
from tests.order_4.test_sweeps import AGREEMENT, DDA, NOW, decide
from tests.order_7.test_one_release_path import _book


def test_f17_sweep_rechecks_combined_cash_after_intervening_debit() -> None:
    ledger, book = _book(register=False)
    agreement = replace(
        AGREEMENT,
        eligible_funds=("SIM-FUND-TGMF", "SIM-FUND-TPIF"),
        prime_election=True,
        max_per_fund=D("2000000.00"),
        segment="INSTITUTIONAL",
    )
    book.register(agreement, "head.c")
    planned = decide(agreement)
    assert planned.total == D("3500000.00") and len(planned.legs) == 2
    cash = PositionState.SETTLED_CASH
    ledger.post(
        [Posting(DDA, cash, D("3000000")), Posting("SIM-CB-NA-USD", cash, D("-3000000"))],
        "other-settled-payment",
        "Payment settled after sweep planning",
    )
    assert ledger.available(DDA, NOW.date()) == D("2000000")
    with pytest.raises(SweepError, match="not released"):
        book.execute(planned, agreement, NOW, "day-sweep")
    assert ledger.available(DDA, NOW.date()) == D("2000000")
    assert not ledger.store.events("RELEASE_INTENT")
    assert not ledger.store.events("SWEEP")
