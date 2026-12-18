"""ORDER PERMUTATIO-28: a verified beneficiary can be revoked.

SIMULATOR, NO REAL MONEY, NOT A BANK.

A supplier found to be fraudulent, or a bank account found to be compromised, must stop being
payable at once, including for payments already approved and waiting to be sent. Revoking
reduces risk, so one bank human can do it, with a reason. Reinstating is not that easy: it
needs a new proposal and a new call-back.
"""

from __future__ import annotations

import pytest

from permutatio.messages.lab import STREET_PARTY, MessageLab, NotReleased
from permutatio.release import BENEFICIARY_REVOKED, AuthorityError, PermutatioError

BW = "SIM-CLI-BRIGHTWELL"


def _key(lab: MessageLab) -> tuple[str, str, str]:
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    order = lab.order_of(pay)
    return BW, order.beneficiary_account, order.beneficiary_name


def test_a_revoked_beneficiary_is_no_longer_verified() -> None:
    lab = MessageLab.fresh()
    lab.authorized_send(lab.instruct_and_reserve(BW, "1000.00", "USD"))
    principal, account, name = _key(lab)
    assert lab.release.beneficiary_verified(principal, account, name)
    lab.release.revoke_beneficiary("risk.b", principal, account, name, "account compromised")
    assert not lab.release.beneficiary_verified(principal, account, name)
    assert lab.release.beneficiaries(BW) == []


def test_a_payment_approved_before_the_revocation_is_held_not_sent() -> None:
    lab = MessageLab.fresh()
    lab.authorized_send(lab.instruct_and_reserve(BW, "1000.00", "USD"))
    pay = lab.instruct_and_reserve(BW, "2000.00", "USD")
    lab.authorize(pay, "brightwell.treasurer")
    lab.release.revoke_beneficiary("risk.b", *_key(lab), "supplier reported as a fraud")
    with pytest.raises(NotReleased) as err:
        lab.send(pay)
    assert err.value.result.code == "BENE"
    assert len(lab.store.events("MESSAGE_OUT")) == 1


def test_one_bank_human_can_revoke_but_a_client_or_an_agent_cannot() -> None:
    lab = MessageLab.fresh()
    lab.authorized_send(lab.instruct_and_reserve(BW, "1000.00", "USD"))
    key = _key(lab)
    with pytest.raises(AuthorityError, match="bank"):
        lab.release.revoke_beneficiary("brightwell.treasurer", *key, "we changed our mind")
    with pytest.raises(AuthorityError):
        lab.release.revoke_beneficiary("agent.intake", *key, "agent request")
    assert lab.release.beneficiary_verified(*key)


def test_a_reason_is_required_and_the_beneficiary_must_be_verified() -> None:
    lab = MessageLab.fresh()
    key = _key(lab)
    with pytest.raises(PermutatioError, match="not verified"):
        lab.release.revoke_beneficiary("risk.b", *key, "reason")
    lab.authorized_send(lab.instruct_and_reserve(BW, "1000.00", "USD"))
    with pytest.raises(PermutatioError, match="reason"):
        lab.release.revoke_beneficiary("risk.b", *key, "  ")


def test_reinstating_needs_a_new_proposal_and_a_new_call_back() -> None:
    lab = MessageLab.fresh()
    lab.authorized_send(lab.instruct_and_reserve(BW, "1000.00", "USD"))
    key = _key(lab)
    lab.release.revoke_beneficiary("risk.b", *key, "account compromised")
    number = sorted(lab.release.numbers_on_file(BW))[0]
    with pytest.raises(AuthorityError, match="never proposed"):
        lab.release.verify_beneficiary("ops.a", *key, number)
    again = lab.instruct_and_reserve(BW, "3000.00", "USD")
    lab.verify_beneficiary(again)
    assert lab.release.beneficiary_verified(*key)


def test_the_record_names_who_revoked_and_why() -> None:
    lab = MessageLab.fresh()
    lab.authorized_send(lab.instruct_and_reserve(BW, "1000.00", "USD"))
    lab.release.revoke_beneficiary("risk.b", *_key(lab), "account compromised")
    done = lab.store.events(BENEFICIARY_REVOKED)[-1].payload
    assert (done["by"], done["reason"]) == ("P-BOB", "account compromised")


def test_a_replayed_day_keeps_the_revocation() -> None:
    lab = MessageLab.fresh()
    lab.authorized_send(lab.instruct_and_reserve(BW, "1000.00", "USD"))
    key = _key(lab)
    lab.release.revoke_beneficiary("risk.b", *key, "account compromised")
    twin = lab.replay_from_message_log()
    assert not twin.release.beneficiary_verified(*key)


def test_other_beneficiaries_are_unaffected() -> None:
    lab = MessageLab.fresh()
    lab.authorized_send(lab.instruct_and_reserve(BW, "1000.00", "USD"))
    other = STREET_PARTY.__class__(**{**vars(STREET_PARTY), "account": "SIM-EXT-OTHER"})
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD", creditor=other)
    lab.authorized_send(pay)
    lab.release.revoke_beneficiary("risk.b", *_key(lab), "account compromised")
    order = lab.order_of(pay)
    assert lab.release.beneficiary_verified(BW, order.beneficiary_account, order.beneficiary_name)
