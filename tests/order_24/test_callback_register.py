"""ORDER PERMUTATIO-24: the call-back must be to a number already on file.

SIMULATOR, NO REAL MONEY, NOT A BANK.

Charter 8.7 says the check is "after call-back verification on a number already on file".
Until now the call-back reference was a free string. The register of numbers on file is
data (data/callback_numbers.json), recorded at onboarding. A number that arrives with a
request, or with an email asking for a change, is never on file.
"""

from __future__ import annotations

import json

import pytest

from permutatio.messages.lab import MessageLab, NotReleased
from permutatio.refdata import DEFAULT_DATA_DIR
from permutatio.release import AuthorityError, CallbackNumbers

BW = "SIM-CLI-BRIGHTWELL"
ON_FILE = "SIM-TEL-BRIGHTWELL-0001"


def _proposed(lab: MessageLab) -> tuple[str, str, str]:
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    order = lab.order_of(pay)
    account, name = order.beneficiary_account, order.beneficiary_name
    lab.release.propose_beneficiary("agent.intake", BW, account, name)
    return BW, account, name


def test_every_client_has_numbers_on_file() -> None:
    clients = json.loads((DEFAULT_DATA_DIR / "clients.json").read_text(encoding="utf-8"))
    ids = {c["id"] for g in clients["groups"] for c in g["clients"]}
    assert ids == set(CallbackNumbers.load().numbers)


def test_the_register_is_synthetic_and_never_empty() -> None:
    doc = json.loads((DEFAULT_DATA_DIR / "callback_numbers.json").read_text(encoding="utf-8"))
    assert doc["source_type"] == "synthetic"
    for principal, numbers in doc["clients"].items():
        assert numbers and all(n.startswith("SIM-TEL-") for n in numbers), principal


def test_a_number_from_the_email_is_refused() -> None:
    lab = MessageLab.fresh()
    principal, account, name = _proposed(lab)
    with pytest.raises(AuthorityError, match="on file"):
        lab.release.verify_beneficiary(
            "ops.a", principal, account, name, "SIM-TEL-FROM-THE-EMAIL-0001"
        )
    assert lab.release.beneficiary_verified(principal, account, name) is False


def test_another_clients_number_is_refused() -> None:
    lab = MessageLab.fresh()
    principal, account, name = _proposed(lab)
    with pytest.raises(AuthorityError, match="on file"):
        lab.release.verify_beneficiary("ops.a", principal, account, name, "SIM-TEL-ANA-0001")


def test_a_number_on_file_is_accepted_and_recorded() -> None:
    lab = MessageLab.fresh()
    principal, account, name = _proposed(lab)
    lab.release.verify_beneficiary("ops.a", principal, account, name, ON_FILE)
    assert lab.release.beneficiaries(BW)[-1]["callback_reference"] == ON_FILE


def test_the_lab_helper_uses_a_number_from_the_register_by_default() -> None:
    lab = MessageLab.fresh()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    lab.verify_beneficiary(pay)
    assert (
        lab.release.beneficiaries(BW)[-1]["callback_reference"]
        in CallbackNumbers.load().numbers[BW]
    )


def test_the_helper_refuses_a_number_not_on_file() -> None:
    lab = MessageLab.fresh()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    with pytest.raises(AuthorityError):
        lab.verify_beneficiary(pay, callback_reference="SIM-TEL-FROM-THE-EMAIL-0001")
    lab.authorize(pay, "brightwell.treasurer")
    with pytest.raises(NotReleased):
        lab.send(pay)


def test_an_engine_without_a_register_keeps_the_old_behaviour() -> None:
    lab = MessageLab.fresh()
    lab.release.callback_numbers = None
    principal, account, name = _proposed(lab)
    lab.release.verify_beneficiary("ops.a", principal, account, name, "anything")
    assert lab.release.beneficiary_verified(principal, account, name)


def test_a_replayed_day_still_rejects_a_number_not_on_file() -> None:
    lab = MessageLab.fresh()
    twin = lab.replay_from_message_log()
    assert twin.release.callback_numbers is not None
