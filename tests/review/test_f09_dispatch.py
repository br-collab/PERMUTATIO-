from pathlib import Path

import pytest

from permutatio.messages.lab import DuplicateUetr, MessageLab
from permutatio.messages.model import Pacs008
from permutatio.reservations import TransitionRefused


def test_f09_halt_between_release_and_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = str(tmp_path / "day.sqlite")
    lab = MessageLab.fresh(path=path)
    operator = MessageLab.open(path)
    pay = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
    lab.verify_beneficiary(pay)
    lab.authorize(pay, "brightwell.treasurer")
    dispatch = lab._apply_send

    def halt_then_dispatch(msg: Pacs008) -> None:
        operator.halt("head.c")
        dispatch(msg)

    monkeypatch.setattr(lab, "_apply_send", halt_then_dispatch)
    with pytest.raises(TransitionRefused, match="halt"):
        lab.send(pay)
    assert len(lab.release.intents()) == 1
    assert not lab.store.events("MESSAGE_OUT")
    assert lab.status(pay) == "RESERVED"


def test_f09_original_settles_between_release_and_replacement_dispatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = str(tmp_path / "replacement.sqlite")
    lab = MessageLab.fresh(path=path)
    original = lab.unresolved_payment()
    lab.clearer.confirm_not_released(original)
    lab.resolve_not_executed(original, "ops.a", "risk.b")
    lab.release_resolved(original)
    replacement = lab.instruct_and_reserve(
        original.client,
        str(original.amount),
        original.currency.value,
        replaces=original,
    )
    lab.verify_beneficiary(replacement)
    lab.authorize(replacement, "brightwell.treasurer")
    clearer_lab = MessageLab.open(path)
    dispatch = lab._apply_send

    def settle_then_dispatch(msg: Pacs008) -> None:
        clearer_lab.clearer.settle_at_fed(original)
        dispatch(msg)

    monkeypatch.setattr(lab, "_apply_send", settle_then_dispatch)
    with pytest.raises(DuplicateUetr, match="original payment settled"):
        lab.send(replacement)
    assert set(lab.sent()) == {original.uetr}
    assert lab.status(replacement) == "RESERVED"
