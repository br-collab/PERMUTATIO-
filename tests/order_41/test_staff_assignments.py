"""ORDER PERMUTATIO-41: bank staff are assigned to clients.

SIMULATOR, NO REAL MONEY, NOT A BANK.

Until now any bank person entitled for "*" could verify a beneficiary or change a call-back
number for any client. The register (data/staff_assignments.json) says which bank staff cover
which client. A bank person who is not assigned to a client may not make the call-back or
change that client's numbers, whatever else they are entitled to.
"""

from __future__ import annotations

import json

import pytest

from permutatio.messages.lab import MessageLab
from permutatio.refdata import DEFAULT_DATA_DIR
from permutatio.release import AuthorityError, Directory, StaffAssignments

BW = "SIM-CLI-BRIGHTWELL"


def _load() -> StaffAssignments:
    return StaffAssignments.load()


def test_every_client_has_two_assigned_staff_so_a_different_human_can_check() -> None:
    clients = json.loads((DEFAULT_DATA_DIR / "clients.json").read_text(encoding="utf-8"))
    ids = {c["id"] for g in clients["groups"] for c in g["clients"]}
    reg = _load()
    assert set(reg.staff) == ids
    assert all(len(v) >= 2 for v in reg.staff.values())


def test_every_assigned_person_is_registered_bank_staff() -> None:
    d = Directory.load()
    for client, people in _load().staff.items():
        for p in people:
            assert d.is_bank_staff(p), f"{p} assigned to {client} is not bank staff"


def test_a_client_with_one_person_is_refused_at_load(tmp_path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "staff_assignments.json").write_text(
        json.dumps({"version": "x", "clients": {"SIM-CLI-X": ["P-ALICE"]}}), encoding="utf-8"
    )
    with pytest.raises(Exception, match="at least two"):
        StaffAssignments.load(tmp_path)


def test_assigned_is_exact_and_unknown_clients_are_nobody() -> None:
    reg = _load()
    assert reg.assigned("P-ALICE", BW)
    assert not reg.assigned("P-HTB", BW)
    assert not reg.assigned("P-ALICE", "SIM-CLI-NOBODY")


def _lab_with_unassigned_callback_person() -> tuple[MessageLab, str, str, str]:
    lab = MessageLab.fresh()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    order = lab.order_of(pay)
    lab.release.propose_beneficiary(
        "agent.intake", BW, order.beneficiary_account, order.beneficiary_name
    )
    return (
        lab,
        order.beneficiary_account,
        order.beneficiary_name,
        lab.release.callback_numbers.first(BW),
    )  # type: ignore[union-attr]


def test_an_unassigned_bank_person_cannot_make_the_call_back() -> None:
    lab, account, name, number = _lab_with_unassigned_callback_person()
    # head.htb is bank staff and entitled for any principal, but is not assigned to Brightwell.
    with pytest.raises(AuthorityError, match="not assigned"):
        lab.release.verify_beneficiary("head.htb", BW, account, name, number)


def test_an_assigned_bank_person_can() -> None:
    lab, account, name, number = _lab_with_unassigned_callback_person()
    lab.release.verify_beneficiary("ops.a", BW, account, name, number)
    assert lab.release.beneficiary_verified(BW, account, name)


def test_unassigned_staff_cannot_propose_or_approve_a_number_change() -> None:
    lab, *_ = _lab_with_unassigned_callback_person()
    with pytest.raises(AuthorityError, match="not assigned"):
        lab.release.propose_callback_change("head.htb", BW, "SIM-TEL-NEW", "add", "client moved")
    lab.release.propose_callback_change("ops.a", BW, "SIM-TEL-NEW", "add", "client moved")
    with pytest.raises(AuthorityError, match="not assigned"):
        lab.release.approve_callback_change("head.htb", BW, "SIM-TEL-NEW", "add")


def test_maker_checker_survives_assignment_the_proposer_still_cannot_approve() -> None:
    lab, *_ = _lab_with_unassigned_callback_person()
    lab.release.propose_callback_change("ops.a", BW, "SIM-TEL-NEW", "add", "client moved")
    with pytest.raises(AuthorityError):
        lab.release.approve_callback_change("ops.a", BW, "SIM-TEL-NEW", "add")
    lab.release.approve_callback_change("risk.b", BW, "SIM-TEL-NEW", "add")


def test_revoking_stays_open_to_any_bank_person_because_it_only_reduces_risk() -> None:
    lab, account, name, number = _lab_with_unassigned_callback_person()
    lab.release.verify_beneficiary("ops.a", BW, account, name, number)
    lab.release.revoke_beneficiary("head.htb", BW, account, name, "client asked")
    assert not lab.release.beneficiary_verified(BW, account, name)


def test_switching_the_register_off_restores_the_old_behaviour() -> None:
    lab, account, name, number = _lab_with_unassigned_callback_person()
    object.__setattr__(lab.release, "staff_assignments", None)
    lab.release.verify_beneficiary("head.htb", BW, account, name, number)
