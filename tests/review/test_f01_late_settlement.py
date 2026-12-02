"""Review CTRL-1, F01: a Fed receipt after resolution must show on the location.

Supplied by the reviewer (OpenAI Daybreak, 2 Dec 2026), unchanged apart from this note.
It failed on the reviewed archive and passes since PR #24. SIMULATOR, NO REAL MONEY.
"""

from permutatio.messages.lab import MessageLab


def test_f01_location_displays_late_settlement_while_cash_is_held() -> None:
    lab = MessageLab.fresh()
    payment = lab.unresolved_payment()
    lab.clearer.confirm_not_released(payment)
    lab.resolve_not_executed(payment, "ops.a", "risk.b")
    receipt = lab.clearer.settle_at_fed(payment)
    location = lab.where(payment)
    assert location.fed == receipt, location.place
