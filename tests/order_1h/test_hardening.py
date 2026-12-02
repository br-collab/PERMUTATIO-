"""ORDER PERMUTATIO-1H: the reviewer's acceptance tests, one per finding.

Each test is the case the reviewer asked for, and each checks exact movements on the
intended accounts, not only that the books balance.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from permutatio.ledger import EventStore, Ledger
from permutatio.messages import Pacs008, parse
from permutatio.messages.lab import (
    CB_ACCOUNT,
    OPERATIONS,
    SECOND_SUPPLIER,
    STREET_PARTY,
    SUSPENSE,
    MessageLab,
)
from permutatio.refdata import load_reference_data
from permutatio.reservations import (
    IdempotencyConflict,
    Outcome,
    ReservationEngine,
    ReservationStatus,
)
from tests.conftest import NOW, usd_rate

D = Decimal
DDA = "SIM-DDA-BRIGHTWELL-USD"


# H1 --------------------------------------------------------------------------------------
def test_h1_each_payment_goes_to_the_beneficiary_its_client_instructed() -> None:
    lab = MessageLab.fresh()
    first = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "5000.00", "USD", creditor=STREET_PARTY)
    second = lab.instruct_and_reserve(
        "SIM-CLI-BRIGHTWELL", "5000.00", "USD", creditor=SECOND_SUPPLIER
    )
    out_first, out_second = lab.authorized_send(first), lab.authorized_send(second)
    for pay, out, party in (
        (first, out_first, STREET_PARTY),
        (second, out_second, SECOND_SUPPLIER),
    ):
        rendered = parse(out.render())
        assert isinstance(rendered, Pacs008)
        assert rendered.creditor == party
        assert rendered.creditor == lab.instructions()[pay.end_to_end_id].creditor
        trace = lab.trace(pay)
        assert {s["creditor"] for k, s in trace.items() if k != "returned"} == {party.account}
        assert {s["amount"] for k, s in trace.items() if k != "returned"} == {"5000.00"}
    assert out_first.creditor != out_second.creditor


# H2 --------------------------------------------------------------------------------------
def test_h2_returns_cannot_exceed_what_was_paid() -> None:
    lab = MessageLab.fresh()
    pay = lab.settled_payment("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
    before, suspense_before = lab.available(DDA), lab.balance(SUSPENSE, "SETTLED_CASH")
    lab.receive(lab.street.return_funds(pay, "AC03", amount="600.00", return_id="SIM-RTR-A"))
    lab.receive(lab.street.return_funds(pay, "AC03", amount="500.00", return_id="SIM-RTR-B"))
    assert lab.available(DDA) == before + D("600.00")
    assert lab.balance(SUSPENSE, "SETTLED_CASH") == suspense_before - D("500.00")
    assert lab.exceptions()[-1].kind == "EXCESS_RETURN"
    assert lab.returned(pay.uetr) == D("600.00")


def test_h2b_partial_returns_that_fit_close_cleanly() -> None:
    lab = MessageLab.fresh()
    pay = lab.settled_payment("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
    before = lab.available(DDA)
    lab.receive(lab.street.return_funds(pay, "AC03", amount="600.00", return_id="SIM-RTR-A"))
    lab.receive(lab.street.return_funds(pay, "AC03", amount="400.00", return_id="SIM-RTR-B"))
    assert lab.available(DDA) == before + D("1000.00")
    assert lab.returned(pay.uetr) == D("1000.00")
    assert lab.exceptions() == []
    assert lab.all_entity_trial_balances_zero()


# H3 --------------------------------------------------------------------------------------
def test_h3_rejection_after_timeout_opens_an_investigation_and_needs_two_people() -> None:
    lab = MessageLab.fresh()
    pay = lab.unresolved_payment()
    held = lab.balance(DDA, "UNRESOLVED")
    lab.street.reply(pay, "RJCT", "AC04")
    assert lab.status(pay) == "UNRESOLVED"
    assert lab.balance(DDA, "UNRESOLVED") == held
    exc = lab.exceptions()[-1]
    assert (exc.kind, exc.owner, exc.uetr) == ("REJECTED_AFTER_TIMEOUT", OPERATIONS, pay.uetr)
    owner, action = lab.next_action(pay)
    assert owner == OPERATIONS and "do not resend" in action
    with pytest.raises(lab.errors.TransitionRefused):
        lab.resolve_not_executed(pay, "ops.a", "ops.a")
    before = lab.available(DDA)
    lab.resolve_not_executed(pay, "ops.a", "risk.b")
    lab.release_resolved(pay)
    assert lab.status(pay) == "RELEASED"
    assert lab.available(DDA) == before + D("1000.00")


# H4 --------------------------------------------------------------------------------------
def test_h4_lost_acknowledgement_restart_late_settlement(tmp_path: Path) -> None:
    db = str(tmp_path / "day.sqlite")
    lab = MessageLab.fresh(path=db)
    client_before, cb_before = lab.ledger_balance(DDA), lab.ledger.balance(CB_ACCOUNT, _settled())
    pay = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "41250.75", "USD")
    lab.authorized_send(pay)
    lab.clock.advance_past_deadline(pay)
    assert lab.status(pay) == "UNRESOLVED"
    del lab  # the process stops

    again = MessageLab.open(db)  # the next analyst reopens the case
    same = again.payment(pay.uetr)
    assert same == pay
    assert again.status(same) == "UNRESOLVED"
    retry = again.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "41250.75", "USD", replaces=same)
    assert retry.outcome == "REFUSED_ORIGINAL_UNRESOLVED"
    again.clock.advance_to(again.clock.now + timedelta(hours=10))
    again.street.reply(same, "ACSC")
    assert again.status(same) == "SETTLED"
    assert len([u for u in again.sent() if u == pay.uetr]) == 1
    assert len(again.sent()) == 1
    settle = [
        e
        for e in again.store.events("POSTING")
        if e.payload["memo"] == f"settle {pay.reservation_id}"
    ]
    assert len(settle) == 1
    assert again.ledger_balance(DDA) == client_before - D("41250.75")
    assert again.ledger.balance(CB_ACCOUNT, _settled()) == cb_before - D("41250.75")
    assert again.balance(SUSPENSE, "SETTLED_CASH") == 0
    assert again.all_entity_trial_balances_zero()


def _settled():  # type: ignore[no-untyped-def]
    from permutatio.ledger import PositionState

    return PositionState.SETTLED_CASH


# H6 --------------------------------------------------------------------------------------
def test_h6_a_settled_linked_payment_still_counts_in_the_window(
    store: EventStore, ledger: Ledger, make_request
) -> None:  # type: ignore[no-untyped-def]
    engine = ReservationEngine(store, ledger, load_reference_data())
    first = make_request("orv-1", "SIM-CLI-ORVANE-US", "SIM-DDA-ORVANE-US-USD", "15000000.00",
                         beneficiary="SIM-BEN-KESTREL")  # fmt: skip
    assert engine.reserve(first, usd_rate(), NOW).outcome is Outcome.RESERVED
    engine.transition("RSV-orv-1", ReservationStatus.IN_FLIGHT, "s1")
    engine.transition(
        "RSV-orv-1", ReservationStatus.SETTLED, "s2", settlement_account="SIM-CB-NA-USD"
    )
    later = NOW + timedelta(hours=2)
    second = make_request("orv-2", "SIM-CLI-ORVANE-US", "SIM-DDA-ORVANE-US-USD", "6000000.00",
                          beneficiary="SIM-BEN-KESTREL")  # fmt: skip
    decision = engine.reserve(second, usd_rate(later), later)
    assert decision.outcome is Outcome.REQUIRES_CHECKER_AND_SECOND_CHANNEL
    assert decision.measures["linked_total_usd"] == "21000000.00"
    assert D(decision.measures["ceiling_usd"]) == D("20000000")
    assert decision.matched_reservations == ("RSV-orv-1",)


def test_h6b_independent_invoices_to_one_supplier_under_the_ceiling_both_proceed(
    store: EventStore, ledger: Ledger, make_request
) -> None:  # type: ignore[no-untyped-def]
    engine = ReservationEngine(store, ledger, load_reference_data())
    for key in ("inv-1", "inv-2"):
        req = make_request(
            key, "SIM-CLI-BRIGHTWELL", DDA, "120000.00", beneficiary="SIM-BEN-HARTLEY"
        )
        assert engine.reserve(req, usd_rate(), NOW).outcome is Outcome.RESERVED


# H5 --------------------------------------------------------------------------------------
def test_h5_decisions_carry_the_numbers_they_turned_on(
    store: EventStore, ledger: Ledger, make_request
) -> None:  # type: ignore[no-untyped-def]
    engine = ReservationEngine(store, ledger, load_reference_data())
    engine.reserve(
        make_request("a", "SIM-CLI-BRIGHTWELL", DDA, "300000.00", beneficiary="B1"), usd_rate(), NOW
    )
    d = engine.reserve(
        make_request("b", "SIM-CLI-BRIGHTWELL", DDA, "250000.00", beneficiary="B1"), usd_rate(), NOW
    )
    assert d.outcome is Outcome.REQUIRES_CHECKER_AND_SECOND_CHANNEL
    assert D(d.measures["linked_total_usd"]) == D("550000.00")
    assert d.measures["window_hours"] == "24" and d.measures["linked_count"] == "2"
    recorded = store.events("DECISION")[-1].payload["decision"]
    assert recorded["measures"] == d.measures


# H7 --------------------------------------------------------------------------------------
def test_h7_payment_identity_before_dispatch(
    store: EventStore, ledger: Ledger, make_request
) -> None:  # type: ignore[no-untyped-def]
    engine = ReservationEngine(store, ledger, load_reference_data())
    original = make_request("k1", "SIM-CLI-BRIGHTWELL", DDA, "1000.00", beneficiary="B1")
    first = engine.reserve(original, usd_rate(), NOW)
    assert engine.reserve(original, usd_rate(), NOW) == first  # a safe retry
    changed = make_request("k1", "SIM-CLI-BRIGHTWELL", DDA, "9000.00", beneficiary="B1")
    with pytest.raises(IdempotencyConflict):
        engine.reserve(changed, usd_rate(), NOW)
    twice = make_request(
        "k2", "SIM-CLI-BRIGHTWELL", DDA, "1000.00", beneficiary="B1", payment_id="PAY-k1"
    )
    assert engine.reserve(twice, usd_rate(), NOW).outcome is Outcome.REFUSED_DUPLICATE_PAYMENT
    other_invoice = make_request("k3", "SIM-CLI-BRIGHTWELL", DDA, "1000.00", beneficiary="B1")
    assert engine.reserve(other_invoice, usd_rate(), NOW).outcome is Outcome.RESERVED
    assert len([r for r in engine.reservations() if r["status"] == "RESERVED"]) == 2
