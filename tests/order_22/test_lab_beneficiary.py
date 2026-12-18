"""ORDER PERMUTATIO-22: the message lab pays a new beneficiary only after a call-back.

SIMULATOR, NO REAL MONEY, NOT A BANK.

Charter 8.7 (New beneficiary row) and 8.8 rule 3, switched on for the lab, which is the
simulator's real intake path. The engine setting itself is tested in tests/order_21.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from permutatio.messages.lab import STREET_PARTY, MessageLab, NotReleased
from permutatio.rails import Disposition
from permutatio.release import AuthorityError

BW = "SIM-CLI-BRIGHTWELL"


def test_the_lab_engine_requires_a_verified_beneficiary() -> None:
    assert MessageLab.fresh().release.require_verified_beneficiary is True


def test_a_new_supplier_approved_by_the_client_is_held_until_the_call_back() -> None:
    lab = MessageLab.fresh()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    lab.authorize(pay, "brightwell.treasurer")
    with pytest.raises(NotReleased) as err:
        lab.send(pay)
    result = err.value.result
    assert (result.disposition, result.code) == (Disposition.HOLD, "BENE")
    assert len(lab.store.events("MESSAGE_OUT")) == 0 and lab.status(pay) == "RESERVED"
    lab.verify_beneficiary(pay)
    lab.send(pay)
    assert len(lab.store.events("MESSAGE_OUT")) == 1


def test_the_second_payment_to_the_same_supplier_needs_no_new_call_back() -> None:
    lab = MessageLab.fresh()
    lab.authorized_send(lab.instruct_and_reserve(BW, "1000.00", "USD"))
    again = lab.instruct_and_reserve(BW, "2000.00", "USD")
    lab.authorize(again, "brightwell.treasurer")
    lab.send(again)
    assert len(lab.store.events("MESSAGE_OUT")) == 2


def test_the_same_name_on_a_different_account_is_a_new_supplier() -> None:
    lab = MessageLab.fresh()
    lab.authorized_send(lab.instruct_and_reserve(BW, "1000.00", "USD"))
    diverted = STREET_PARTY.__class__(**{**vars(STREET_PARTY), "account": "SIM-EXT-DIVERTED"})
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD", creditor=diverted)
    lab.authorize(pay, "brightwell.treasurer")
    with pytest.raises(NotReleased) as err:
        lab.send(pay)
    assert err.value.result.code == "BENE"


def test_the_call_back_is_proposed_by_the_agent_and_made_by_a_different_human() -> None:
    lab = MessageLab.fresh()
    lab.authorized_send(lab.instruct_and_reserve(BW, "1000.00", "USD"))
    (entry,) = lab.release.beneficiaries(BW)
    assert entry["maker"] == "agent.intake" and entry["maker_is_agent"] is True
    assert entry["checker"] == "P-ALICE"
    assert entry["callback_reference"].startswith("SIM-CALLBACK-ON-FILE")


def test_an_agent_cannot_make_the_call_back() -> None:
    lab = MessageLab.fresh()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    with pytest.raises(AuthorityError):
        lab.verify_beneficiary(pay, by="agent.intake")


def test_a_replayed_day_keeps_the_call_back() -> None:
    """The replay copies people's recorded facts. A call-back is one, so it must be copied."""
    lab = MessageLab.fresh()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    lab.verify_beneficiary(pay)
    lab.authorize(pay, "brightwell.treasurer")
    twin = lab.replay_from_message_log()
    assert twin.release.beneficiaries(BW) == lab.release.beneficiaries(BW)
    twin.send(pay)
    assert len(twin.store.events("MESSAGE_OUT")) == 1


def test_a_reopened_lab_keeps_the_call_back(tmp_path: Path) -> None:
    path = str(tmp_path / "lab.db")
    lab = MessageLab.fresh(path=path)
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    lab.verify_beneficiary(pay)
    lab.authorize(pay, "brightwell.treasurer")
    lab.store.conn.close()
    again = MessageLab.open(path)
    again.send(pay)
    assert len(again.store.events("MESSAGE_OUT")) == 1
    again.store.conn.close()
