from datetime import timedelta

import pytest

from permutatio.messages.lab import MANDATES, MessageLab
from permutatio.rails import Disposition, Position
from permutatio.reservations import TransitionRefused


def test_f16_delayed_dispatch_preserves_approved_value_date() -> None:
    lab = MessageLab.fresh()
    pay = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
    lab.verify_beneficiary(pay)
    lab.authorize(pay, "brightwell.treasurer")
    result = lab.release.release(
        "release-engine",
        pay.payment_id,
        MANDATES[pay.client].mandate_id,
        Position(pay.amount),
        lab.clock.now,
    )
    assert result.disposition is Disposition.PASS
    lab.clock.advance_to(lab.clock.now + timedelta(days=1))
    with pytest.raises(TransitionRefused, match="approved value date"):
        lab.send(pay)
    assert not lab.store.events("MESSAGE_OUT")
    assert lab.status(pay) == "RESERVED"
