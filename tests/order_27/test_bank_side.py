"""ORDER PERMUTATIO-27: the call-back is the bank's, not the client's.

SIMULATOR, NO REAL MONEY, NOT A BANK.

A call-back only proves anything if the person who makes it is independent of the party being
verified. So verifying a beneficiary, and changing the numbers on file, are done by bank staff.
A client's own people (even entitled ones) can approve a payment, but not its call-back.
"""

from __future__ import annotations

import json

import pytest

from permutatio.messages.lab import MessageLab
from permutatio.refdata import DEFAULT_DATA_DIR
from permutatio.release import BANK_ORG, AuthorityError, Directory

BW = "SIM-CLI-BRIGHTWELL"
NEW = "SIM-TEL-BRIGHTWELL-0009"


def test_the_bank_organisation_is_in_the_people_register() -> None:
    doc = json.loads((DEFAULT_DATA_DIR / "people.json").read_text(encoding="utf-8"))
    assert BANK_ORG in {p["org"] for p in doc["people"]}


def test_bank_staff_are_recognised_and_clients_are_not() -> None:
    d = Directory.load()
    assert d.is_bank_staff("P-ALICE") and d.is_bank_staff("P-BOB")
    assert not d.is_bank_staff("P-CLIENT-TREASURER") and not d.is_bank_staff("P-ANA")
    assert not d.is_bank_staff("P-UNKNOWN")


def test_a_clients_treasurer_cannot_verify_a_beneficiary() -> None:
    lab = MessageLab.fresh()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    with pytest.raises(AuthorityError, match="bank"):
        lab.verify_beneficiary(pay, by="brightwell.treasurer")
    assert lab.release.beneficiaries(BW) == []


def test_a_clients_treasurer_cannot_propose_or_approve_a_number_change() -> None:
    lab = MessageLab.fresh()
    with pytest.raises(AuthorityError, match="bank"):
        lab.release.propose_callback_change("brightwell.treasurer", BW, NEW, "add", "we moved")
    lab.release.propose_callback_change("ops.a", BW, NEW, "add", "client moved offices")
    with pytest.raises(AuthorityError, match="bank"):
        lab.release.approve_callback_change("brightwell.treasurer", BW, NEW, "add")
    assert NEW not in lab.release.numbers_on_file(BW)


def test_two_bank_people_can_still_change_a_number() -> None:
    lab = MessageLab.fresh()
    lab.release.propose_callback_change("ops.a", BW, NEW, "add", "client moved offices")
    lab.release.approve_callback_change("risk.b", BW, NEW, "add")
    assert NEW in lab.release.numbers_on_file(BW)


def test_the_client_can_still_approve_the_payment() -> None:
    lab = MessageLab.fresh()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    lab.verify_beneficiary(pay)
    lab.authorize(pay, "brightwell.treasurer")
    lab.send(pay)
    assert len(lab.store.events("MESSAGE_OUT")) == 1
