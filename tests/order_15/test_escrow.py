"""ORDER PERMUTATIO-15: a conditional hold on a tokenized deposit that keeps earning, releases
only on attestation, and is screened again at release. Must-fail tests, each paired with the
valid case. SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal as D

import pytest

from permutatio import escrow as E
from permutatio.ledger import EventStore
from permutatio.release import AuthorityError, Directory
from permutatio.screening import Entry, Watchlist

CASE = E.EscrowCase.load()
T = CASE.terms
DAY45 = T.opens + timedelta(days=45)
EVIDENCE = "sha256:" + "f" * 64


def book(wl: Watchlist | None = None) -> E.EscrowBook:
    return E.EscrowBook(
        EventStore(), Directory.load(), wl or Watchlist.load(), insurance_limit=CASE.insurance_limit
    )


def opened(wl: Watchlist | None = None) -> E.EscrowBook:
    b = book(wl)
    b.open("orvane.moreau", T, T.opens)
    return b


def listed(party: str, name: str) -> Watchlist:
    wl = Watchlist.load()
    return Watchlist(wl.version + "-T", wl.entries + (Entry(party, name, "SIM-LIST-A", "t"),))


def test_e1_only_the_named_attestor_confirms_the_named_condition() -> None:
    b = opened()
    with pytest.raises(E.EscrowError, match="not been attested"):
        b.release("bank.escrow", T.id, DAY45)
    with pytest.raises(AuthorityError):
        b.attest("orvane.moreau", T.id, T.condition_id, EVIDENCE, DAY45)
    with pytest.raises(E.EscrowError, match="the hold needs"):
        b.attest("harbor.title", T.id, "SIM-COND-OTHER", EVIDENCE, DAY45)
    with pytest.raises(E.EscrowError, match="evidence digest"):
        b.attest("harbor.title", T.id, T.condition_id, "trust me", DAY45)
    b.attest("harbor.title", T.id, T.condition_id, EVIDENCE, DAY45)
    out = b.release("bank.escrow", T.id, DAY45)
    assert out.status == "RELEASED" and out.principal_to == T.payee.party


def test_e2_attestation_must_fall_inside_the_hold_s_life() -> None:
    b = opened()
    with pytest.raises(E.EscrowError, match="outside the hold"):
        b.attest("harbor.title", T.id, T.condition_id, EVIDENCE, T.expires + timedelta(hours=1))
    with pytest.raises(E.EscrowError, match="outside the hold"):
        b.attest("harbor.title", T.id, T.condition_id, EVIDENCE, T.opens - timedelta(hours=1))


def test_e3_a_party_designated_during_the_hold_blocks_the_release() -> None:
    b = opened()
    b.attest("harbor.title", T.id, T.condition_id, EVIDENCE, DAY45)
    b.watchlist = listed(T.payee.party, T.payee.name)
    out = b.release("bank.escrow", T.id, DAY45)
    st = b.state(T.id)
    assert out.status == "BLOCKED" and st.status == "BLOCKED" and out.principal == 0
    assert not any(e["event"] == "RELEASED" for e in st.events)
    rec = b.decisions.records()[0]
    assert rec.owner == "P-SANCTIONS" and rec.due_utc is not None and rec.due_utc > DAY45
    with pytest.raises(E.EscrowError, match="BLOCKED"):
        b.release("bank.escrow", T.id, DAY45)


def test_e4_a_refund_is_screened_too_and_a_listed_payer_is_never_paid_back() -> None:
    b = opened()
    b.watchlist = listed(T.payer.party, T.payer.name)
    out = b.refund("bank.escrow", T.id, T.expires + timedelta(days=1))
    assert out.status == "BLOCKED" and b.state(T.id).status == "BLOCKED"
    clean = opened()
    back = clean.refund("bank.escrow", T.id, T.expires + timedelta(days=1))
    assert back.status == "REFUNDED" and back.principal_to == T.payer.party


def test_e5_a_listed_party_cannot_open_a_hold() -> None:
    b = book(listed(T.payee.party, T.payee.name))
    with pytest.raises(E.EscrowError, match="refused at opening"):
        b.open("orvane.moreau", T, T.opens)
    assert not b._events(T.id)


def test_e6_no_attestation_means_no_release_except_a_two_person_override_with_a_reason() -> None:
    b = opened()
    with pytest.raises(E.EscrowError, match="reason"):
        b.release("bank.escrow", T.id, DAY45, override=("head.c", " "))
    with pytest.raises(AuthorityError, match="two different"):
        b.release("bank.escrow", T.id, DAY45, override=("bank.escrow", "same person"))
    with pytest.raises(AuthorityError, match="escrow officer"):
        b.release("head.c", T.id, DAY45, override=("bank.escrow", "wrong order"))
    with pytest.raises(AuthorityError, match="payer's own"):
        b.release("bank.escrow", T.id, DAY45, override=("orvane.moreau", "payer approves"))
    out = b.release("bank.escrow", T.id, DAY45, override=("head.c", "deed recorded, title late"))
    assert out.status == "RELEASED" and out.reason == "two-person override"


def test_e7_an_override_is_screened_like_any_release() -> None:
    b = opened()
    b.watchlist = listed(T.payee.party, T.payee.name)
    out = b.release("bank.escrow", T.id, DAY45, override=("head.c", "late title"))
    assert out.status == "BLOCKED"


def test_e8_a_dispute_freezes_the_hold_until_two_people_resolve_it() -> None:
    b = opened()
    b.attest("harbor.title", T.id, T.condition_id, EVIDENCE, DAY45)
    b.dispute("orvane.moreau", T.id, "deed shows the wrong parcel", DAY45)
    with pytest.raises(E.EscrowError, match="DISPUTED"):
        b.release("bank.escrow", T.id, DAY45)
    with pytest.raises(AuthorityError):
        b.resolve("bank.escrow", "bank.escrow", T.id, "REFUND", "agreed", DAY45)
    out = b.resolve("bank.escrow", "head.c", T.id, "REFUND", "parcel error", DAY45)
    assert out is not None and out.status == "REFUNDED"


def test_e9_an_unexpired_hold_is_not_refunded_and_an_expired_one_is_not_released() -> None:
    b = opened()
    with pytest.raises(E.EscrowError, match="not expired"):
        b.refund("bank.escrow", T.id, DAY45)
    with pytest.raises(AuthorityError):
        b.refund("orvane.moreau", T.id, T.expires + timedelta(days=1))
    b.attest("harbor.title", T.id, T.condition_id, EVIDENCE, DAY45)
    with pytest.raises(E.EscrowError, match="expired"):
        b.release("bank.escrow", T.id, T.expires + timedelta(days=1))


def test_e10_interest_accrues_on_the_stated_day_count_and_goes_where_the_agreement_says() -> None:
    assert E.interest(T.amount, T.rate, T.opens, DAY45, "ACT/360") == D("45000.00")
    assert E.interest(T.amount, T.rate, T.opens, DAY45, "ACT/365") == D("44383.56")
    with pytest.raises(E.EscrowError, match="day count"):
        E.interest(T.amount, T.rate, T.opens, DAY45, "30/360")
    b = opened()
    b.attest("harbor.title", T.id, T.condition_id, EVIDENCE, DAY45)
    out = b.release("bank.escrow", T.id, DAY45)
    assert out.interest == D("45000.00") and out.interest_to == T.payer.party
    payee = replace(T, id="SIM-ESC-0002", interest_to="PAYEE")
    b2 = book()
    b2.open("orvane.moreau", payee, T.opens)
    b2.attest("harbor.title", payee.id, T.condition_id, EVIDENCE, DAY45)
    assert b2.release("bank.escrow", payee.id, DAY45).interest_to == T.payee.party


def test_e11_uninsured_money_above_the_client_s_limit_needs_the_treasurer_s_word() -> None:
    assert E.insurance(T.amount, CASE.insurance_limit) == (D("250000.00"), D("9750000.00"))
    with pytest.raises(E.EscrowError, match="must acknowledge"):
        book().open("orvane.moreau", replace(T, client_ack_by=None), T.opens)
    small = replace(T, amount=D("4000000.00"), client_ack_by=None)
    b = book()
    b.open("orvane.moreau", small, T.opens)
    assert b.state(T.id).status == "HELD"


def test_e12_only_the_payer_s_own_treasurer_commits_its_money() -> None:
    with pytest.raises(AuthorityError):
        book().open("brightwell.treasurer", T, T.opens)
    with pytest.raises(AuthorityError):
        book().open("orvane.ap", T, T.opens)


def test_e13_state_is_replayed_from_the_store_and_one_hold_id_is_one_hold() -> None:
    b = opened()
    with pytest.raises(E.EscrowError, match="already exists"):
        b.open("orvane.moreau", T, T.opens)
    again = E.EscrowBook(b.store, Directory.load(), Watchlist.load())
    assert again.state(T.id).status == "HELD"
    assert again.accrued(T.id, DAY45) == D("45000.00")


def test_e14_the_comparison_uses_one_amount_one_period_and_one_day_count() -> None:
    rows = {r.id: r for r in E.compare(CASE)}
    assert rows["X402_ESCROW"].interest == 0 and rows["X402_ESCROW"].insured == 0
    assert rows["TOKENIZED_DEPOSIT_HOLD"].interest == D("45000.00")
    assert rows["TOKENIZED_MMF"].interest > rows["TOKENIZED_DEPOSIT_HOLD"].interest
    assert rows["BANK_ESCROW_ACCOUNT"].insured == D("250000.00")


def test_c1_the_escrow_command_runs_healthy() -> None:
    from permutatio.cli import run_escrow

    assert run_escrow()["healthy"]


def test_e15_a_release_on_a_weekend_is_allowed_after_attestation() -> None:
    assert DAY45.weekday() == 5
    b = opened()
    b.attest("harbor.title", T.id, T.condition_id, EVIDENCE, DAY45)
    assert b.release("bank.escrow", T.id, DAY45).status == "RELEASED"
    assert isinstance(DAY45, datetime)


def test_e16_a_finished_or_blocked_hold_takes_no_further_action() -> None:
    b = opened()
    b.attest("harbor.title", T.id, T.condition_id, EVIDENCE, DAY45)
    b.release("bank.escrow", T.id, DAY45)
    later = DAY45 + timedelta(days=1)
    with pytest.raises(E.EscrowError, match="RELEASED"):
        b.attest("harbor.title", T.id, T.condition_id, EVIDENCE, later)
    with pytest.raises(E.EscrowError, match="RELEASED"):
        b.dispute("orvane.moreau", T.id, "too late", later)
    with pytest.raises(E.EscrowError, match="RELEASED"):
        b.refund("bank.escrow", T.id, T.expires + timedelta(days=1))
    held = opened()
    held.watchlist = listed(T.payee.party, T.payee.name)
    held.attest("harbor.title", T.id, T.condition_id, EVIDENCE, DAY45)
    held.release("bank.escrow", T.id, DAY45)
    with pytest.raises(E.EscrowError, match="BLOCKED"):
        held.refund("bank.escrow", T.id, T.expires + timedelta(days=1))
    with pytest.raises(E.EscrowError, match="BLOCKED"):
        held.dispute("orvane.moreau", T.id, "unblock it", later)


def test_failed_resolution_preserves_dispute() -> None:
    b = opened()
    b.dispute("bank.escrow", T.id, "review", DAY45)
    for outcome, when in [("INVALID", DAY45), ("RELEASE", T.expires + timedelta(days=1))]:
        with pytest.raises(E.EscrowError):
            b.resolve("bank.escrow", "head.c", T.id, outcome, "reviewed", when)
        assert b.state(T.id).status == "DISPUTED"


def test_override_requires_bank_checker_and_complete_evidence_digest() -> None:
    b = opened()
    with pytest.raises(AuthorityError):
        b.release("bank.escrow", T.id, DAY45, override=("harbor.title", "reviewed"))
    with pytest.raises(E.EscrowError):
        b.attest("harbor.title", T.id, T.condition_id, "sha256:" + "z" * 64, DAY45)
    assert b.state(T.id).attested is None


def test_named_officer_releases_and_only_the_payer_can_fund() -> None:
    with pytest.raises(AuthorityError):
        book().open("head.c", replace(T, client_ack_by="head.c"), T.opens)
    b = opened()
    b.attest("harbor.title", T.id, T.condition_id, EVIDENCE, DAY45)
    with pytest.raises(AuthorityError):
        b.release("orvane.moreau", T.id, DAY45)
    b.release("bank.escrow", T.id, DAY45, override=("head.c", "reviewed"))
    record = b.store.events("ESCROW")[-1].payload
    assert record["checker"] == b.directory.person("head.c")
    assert record["override_reason"] == "reviewed"
