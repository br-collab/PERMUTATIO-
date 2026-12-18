"""ORDER PERMUTATIO-25: a change to the numbers on file needs two different humans.

SIMULATOR, NO REAL MONEY, NOT A BANK.

ORDER 24 made the call-back check a number on file. Whoever can edit that register can defeat
the check, so a change to it is itself maker-checker (charter 8.7): proposed by one human,
approved by a different human, never by an agent, and recorded.
"""

from __future__ import annotations

import pytest

from permutatio.messages.lab import MessageLab
from permutatio.release import AuthorityError, PermutatioError

BW = "SIM-CLI-BRIGHTWELL"
NEW = "SIM-TEL-BRIGHTWELL-0009"


def _proposed(lab: MessageLab) -> None:
    lab.release.propose_callback_change("ops.a", BW, NEW, "add", "client moved offices")


def test_a_new_number_is_not_on_file_until_a_different_human_approves() -> None:
    lab = MessageLab.fresh()
    _proposed(lab)
    assert NEW not in lab.release.numbers_on_file(BW)
    lab.release.approve_callback_change("risk.b", BW, NEW, "add")
    assert NEW in lab.release.numbers_on_file(BW)


def test_the_proposer_cannot_approve_their_own_change() -> None:
    lab = MessageLab.fresh()
    _proposed(lab)
    with pytest.raises(AuthorityError, match="different"):
        lab.release.approve_callback_change("alice.mobile", BW, NEW, "add")
    assert NEW not in lab.release.numbers_on_file(BW)


def test_an_agent_can_neither_propose_nor_approve() -> None:
    lab = MessageLab.fresh()
    with pytest.raises(AuthorityError):
        lab.release.propose_callback_change("agent.intake", BW, NEW, "add", "agent request")
    _proposed(lab)
    with pytest.raises(AuthorityError):
        lab.release.approve_callback_change("agent.intake", BW, NEW, "add")


def test_an_approval_needs_a_proposal_and_it_is_used_once() -> None:
    lab = MessageLab.fresh()
    with pytest.raises(AuthorityError, match="never proposed"):
        lab.release.approve_callback_change("risk.b", BW, NEW, "add")
    _proposed(lab)
    lab.release.approve_callback_change("risk.b", BW, NEW, "add")
    with pytest.raises(AuthorityError, match="never proposed|already"):
        lab.release.approve_callback_change("head.c", BW, NEW, "add")


def test_a_person_must_be_entitled_for_the_client() -> None:
    lab = MessageLab.fresh()
    with pytest.raises(AuthorityError, match="entitled"):
        lab.release.propose_callback_change("bank.coverage", BW, NEW, "add", "not my client")
    _proposed(lab)
    with pytest.raises(AuthorityError, match="entitled"):
        lab.release.approve_callback_change("bank.coverage", BW, NEW, "add")


def test_a_reason_and_a_real_number_are_required() -> None:
    lab = MessageLab.fresh()
    with pytest.raises(PermutatioError):
        lab.release.propose_callback_change("ops.a", BW, NEW, "add", "  ")
    with pytest.raises(PermutatioError):
        lab.release.propose_callback_change("ops.a", BW, "", "add", "reason")
    with pytest.raises(PermutatioError):
        lab.release.propose_callback_change("ops.a", BW, NEW, "swap", "reason")


def test_a_number_already_on_file_cannot_be_added_again() -> None:
    lab = MessageLab.fresh()
    with pytest.raises(PermutatioError, match="already"):
        lab.release.propose_callback_change(
            "ops.a", BW, "SIM-TEL-BRIGHTWELL-0001", "add", "duplicate"
        )


def test_a_removal_works_but_the_last_number_stays() -> None:
    lab = MessageLab.fresh()
    lab.release.propose_callback_change("ops.a", BW, "SIM-TEL-BRIGHTWELL-0002", "remove", "lost")
    lab.release.approve_callback_change("risk.b", BW, "SIM-TEL-BRIGHTWELL-0002", "remove")
    assert lab.release.numbers_on_file(BW) == frozenset({"SIM-TEL-BRIGHTWELL-0001"})
    with pytest.raises(PermutatioError, match="last"):
        lab.release.propose_callback_change(
            "ops.a", BW, "SIM-TEL-BRIGHTWELL-0001", "remove", "lost"
        )


def test_a_call_back_to_the_new_number_works_only_after_approval() -> None:
    lab = MessageLab.fresh()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    _proposed(lab)
    with pytest.raises(AuthorityError, match="on file"):
        lab.verify_beneficiary(pay, callback_reference=NEW)
    lab.release.approve_callback_change("risk.b", BW, NEW, "add")
    lab.verify_beneficiary(pay, callback_reference=NEW)
    assert lab.release.beneficiaries(BW)[-1]["callback_reference"] == NEW


def test_a_removed_number_can_no_longer_verify() -> None:
    lab = MessageLab.fresh()
    lab.release.propose_callback_change("ops.a", BW, "SIM-TEL-BRIGHTWELL-0002", "remove", "lost")
    lab.release.approve_callback_change("risk.b", BW, "SIM-TEL-BRIGHTWELL-0002", "remove")
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    with pytest.raises(AuthorityError, match="on file"):
        lab.verify_beneficiary(pay, callback_reference="SIM-TEL-BRIGHTWELL-0002")


def test_the_record_names_both_people() -> None:
    lab = MessageLab.fresh()
    _proposed(lab)
    lab.release.approve_callback_change("risk.b", BW, NEW, "add")
    done = lab.store.events("CALLBACK_NUMBER_CHANGED")[-1].payload
    assert (done["maker"], done["checker"], done["change"]) == ("P-ALICE", "P-BOB", "add")


def test_a_replayed_day_keeps_the_changed_register() -> None:
    lab = MessageLab.fresh()
    _proposed(lab)
    lab.release.approve_callback_change("risk.b", BW, NEW, "add")
    twin = lab.replay_from_message_log()
    assert NEW in twin.release.numbers_on_file(BW)
