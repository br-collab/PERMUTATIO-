"""ORDER PERMUTATIO-2: where did it stop?

Bill's lesson from a real incident: "We didn't get a Fedwire number and that is when we
realized that the issue was with the USD clearer." Fedwire's reference (IMAD and OMAD) is
the receipt that the Fed accepted, and Fedwire settlement is final. Its presence or absence
tells operations which side of the Fed a silent payment is on, and the two sides need
opposite actions.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from permutatio.cli import main, run_live
from permutatio.ledger import PositionState
from permutatio.messages.lab import CB_ACCOUNT, SUSPENSE, MessageLab, Payment

DDA = "SIM-DDA-BRIGHTWELL-USD"
AMOUNT = D("1000.00")


def _sent(lab: MessageLab) -> Payment:
    pay = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", str(AMOUNT), "USD")
    lab.authorized_send(pay)
    return pay


def _cb(lab: MessageLab) -> D:
    return lab.ledger.balance(CB_ACCOUNT, PositionState.SETTLED_CASH)


# P1 --------------------------------------------------------------------------------------
def test_p1_hops_are_recorded_in_order() -> None:
    lab = MessageLab.fresh()
    pay = _sent(lab)
    assert lab.hops(pay) == ["SENT"]
    lab.clearer.accept(pay)
    assert lab.hops(pay) == ["SENT", "CLEARER_ACCEPTED"]
    lab.clearer.settle_at_fed(pay)
    lab.street.reply(pay, "ACSC")
    assert lab.hops(pay) == ["SENT", "CLEARER_ACCEPTED", "FED_SETTLED", "BENEFICIARY_CREDITED"]
    assert lab.where(pay).place == "Credited to the supplier"


def test_p1_nothing_reaches_a_hop_before_it_is_sent() -> None:
    lab = MessageLab.fresh()
    pay = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "10.00", "USD")
    with pytest.raises(lab.errors.TransitionRefused):
        lab.clearer.settle_at_fed(pay)
    with pytest.raises(lab.errors.TransitionRefused):
        lab.clearer.accept(pay)


# P2 --------------------------------------------------------------------------------------
def test_p2_no_fed_reference_means_chase_the_clearer() -> None:
    lab = MessageLab.fresh()
    pay = _sent(lab)
    lab.clearer.accept(pay)
    lab.clock.advance_past_deadline(pay)
    here = lab.where(pay)
    assert lab.status(pay) == "UNRESOLVED"
    assert here.fed is None
    assert "Last confirmed at our USD clearer" in here.place
    assert "Fedwire settlement unconfirmed" in here.place
    assert "whether it released" in here.action and "do not resend" in here.action
    # UX-01: a missing receipt is evidence, not proof; the client is told only what is known.
    assert "no confirmation from the Federal Reserve" in here.client_text
    assert "never" not in here.client_text.lower().replace("will not be sent twice", "")
    assert "held, not lost" in here.client_text
    retry = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", str(AMOUNT), "USD", replaces=pay)
    assert retry.outcome == "REFUSED_ORIGINAL_UNRESOLVED"


# P3 --------------------------------------------------------------------------------------
def test_p3_only_the_clearers_confirmation_lets_two_people_return_the_cash() -> None:
    lab = MessageLab.fresh()
    pay = _sent(lab)
    lab.clock.advance_past_deadline(pay)
    with pytest.raises(lab.errors.TransitionRefused):
        lab.resolve_not_executed(pay, "ops.a", "risk.b")  # silence is not evidence
    lab.clearer.confirm_not_released(pay)
    with pytest.raises(lab.errors.TransitionRefused):
        lab.resolve_not_executed(pay, "ops.a", "ops.a")  # one person alone
    before = lab.available(DDA)
    lab.resolve_not_executed(pay, "ops.a", "risk.b")
    lab.release_resolved(pay)
    assert lab.status(pay) == "RELEASED"
    assert lab.available(DDA) == before + AMOUNT
    retry = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", str(AMOUNT), "USD", replaces=pay)
    assert retry.outcome == "RESERVED"  # now, and only now, a resend is safe


# P4 --------------------------------------------------------------------------------------
def test_p4_a_fed_reference_settles_finally_and_points_at_the_beneficiary_bank() -> None:
    lab = MessageLab.fresh()
    pay = _sent(lab)
    cb_before, client_before = _cb(lab), lab.ledger_balance(DDA)
    fed = lab.clearer.settle_at_fed(pay)
    assert lab.status(pay) == "SETTLED"
    assert _cb(lab) == cb_before - AMOUNT
    assert lab.ledger_balance(DDA) == client_before - AMOUNT  # the client is debited once
    lab.clock.advance_past_deadline(pay)
    here = lab.where(pay)
    assert lab.status(pay) == "SETTLED"  # silence after the Fed is not UNRESOLVED
    assert here.fed == fed
    assert here.place == "Settled at Fedwire; credit to the supplier unconfirmed"
    assert fed.imad in here.action and "do not resend" in here.action
    assert "settled at the Federal Reserve" in here.client_text and fed.imad in here.client_text
    retry = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", str(AMOUNT), "USD", replaces=pay)
    assert retry.outcome == "REFUSED_ORIGINAL_EXECUTED"  # the Fed's receipt proves it went
    lab.street.reply(pay, "ACSC")
    assert lab.where(pay).place == "Credited to the supplier"
    assert lab.all_entity_trial_balances_zero()


def test_p4_a_fed_settled_payment_can_never_be_resolved_as_not_executed() -> None:
    lab = MessageLab.fresh()
    pay = _sent(lab)
    lab.clock.advance_past_deadline(pay)
    lab.request_cancellation(pay)
    lab.street.answer_cancellation(pay, "CNCL")  # the street's evidence says not executed
    lab.clearer.settle_at_fed(pay)  # but the Fed's receipt says it went
    with pytest.raises(lab.errors.TransitionRefused, match="IMAD"):
        lab.resolve_not_executed(pay, "ops.a", "risk.b")
    assert lab.status(pay) == "SETTLED"


def test_p4_settling_at_the_fed_twice_records_one_settlement() -> None:
    lab = MessageLab.fresh()
    pay = _sent(lab)
    first = lab.clearer.settle_at_fed(pay)
    assert lab.clearer.settle_at_fed(pay) == first
    assert lab.postings_for(pay.uetr, distinct=True) == lab.postings_for(pay.uetr)
    assert sum(1 for e in lab.store.events("HOP") if e.payload["hop"] == "FED_SETTLED") == 1


# P5 --------------------------------------------------------------------------------------
def test_p5_a_rejection_after_fed_settlement_is_an_exception_not_a_release() -> None:
    lab = MessageLab.fresh()
    pay = _sent(lab)
    lab.clearer.settle_at_fed(pay)
    lab.street.reply(pay, "RJCT", "AC04")
    assert lab.status(pay) == "SETTLED"
    assert lab.exceptions()[-1].kind == "REJECTED_AFTER_FED_SETTLEMENT"
    assert lab.evidence(pay.uetr) is None


# P6 --------------------------------------------------------------------------------------
def test_p6_the_feds_receipt_outranks_a_contradicting_clearer() -> None:
    lab = MessageLab.fresh()
    pay = _sent(lab)
    lab.clearer.settle_at_fed(pay)
    lab.clearer.confirm_not_released(pay)
    assert lab.exceptions()[-1].kind == "CONTRADICTORY_EVIDENCE"
    assert lab.evidence(pay.uetr) is None


# P7 --------------------------------------------------------------------------------------
def test_p7_a_fed_settlement_after_the_cash_was_returned_goes_to_suspense() -> None:
    lab = MessageLab.fresh()
    pay = _sent(lab)
    lab.clock.advance_past_deadline(pay)
    lab.clearer.confirm_not_released(pay)
    lab.resolve_not_executed(pay, "ops.a", "risk.b")
    lab.release_resolved(pay)
    client_after_release, cb_before = lab.available(DDA), _cb(lab)
    fed = lab.clearer.settle_at_fed(pay)
    assert lab.status(pay) == "RELEASED"
    assert lab.available(DDA) == client_after_release  # the client is never debited twice
    assert _cb(lab) == cb_before - AMOUNT
    assert lab.ledger.balance(SUSPENSE, PositionState.SETTLED_CASH) == AMOUNT
    exc = lab.exceptions()[-1]
    assert exc.kind == "FED_SETTLED_AFTER_RESOLUTION" and fed.imad in exc.detail
    assert "Recover" in lab.where(pay).action
    assert lab.all_entity_trial_balances_zero()


# P8 --------------------------------------------------------------------------------------
def test_p8_hops_survive_a_restart_and_a_replay(tmp_path: Path) -> None:
    db = str(tmp_path / "day.sqlite")
    lab = MessageLab.fresh(path=db)
    a, b = _sent(lab), _sent(lab)
    lab.clearer.accept(a)
    fed = lab.clearer.settle_at_fed(b)
    lab.clock.advance_past_deadline(a)
    again = MessageLab.open(db)
    assert again.hops(again.payment(a.uetr)) == ["SENT", "CLEARER_ACCEPTED"]
    assert again.fed_reference(again.payment(b.uetr)) == fed
    assert again.where(again.payment(a.uetr)) == lab.where(a)
    twin = lab.replay_from_message_log()
    assert twin.reservations() == lab.reservations()
    assert twin.postings() == lab.postings()
    assert twin.fed_reference(twin.payment(b.uetr)) == fed


# P9 --------------------------------------------------------------------------------------
@settings(max_examples=25, deadline=None)
@given(
    break_at=st.sampled_from(["beneficiary-bank", "clearer"]),
    cents=st.integers(min_value=1, max_value=49_999_999),
)
def test_p9_live_demo_pays_once_wherever_it_breaks(break_at: str, cents: int) -> None:
    summary = run_live("Corbel Packaging", f"{cents / 100:.2f}", break_at=break_at)
    assert summary["healthy"] is True
    assert summary["settled_count"] == 1
    assert summary["status"] == "SETTLED"
    assert summary["fed_imad"]


def test_p9_the_two_break_points_stop_in_different_places() -> None:
    late = run_live("Corbel Packaging", "75000", break_at="beneficiary-bank")
    early = run_live("Corbel Packaging", "75000", break_at="clearer")
    assert "Settled at Fedwire" in str(late["stopped_at"])
    assert "Fedwire settlement unconfirmed" in str(early["stopped_at"])


def test_p9_an_unknown_break_point_is_refused() -> None:
    assert "refused" in run_live("Corbel Packaging", "100", break_at="moon")
    with pytest.raises(SystemExit):
        main(["live", "--beneficiary", "X Co", "--amount", "1", "--break-at", "moon"])


def test_p9_value_date_of_a_fed_settlement_is_new_york_date() -> None:
    lab = MessageLab.fresh()
    pay = _sent(lab)
    lab.clock.advance_to(lab.clock.now + timedelta(hours=1))
    lab.clearer.settle_at_fed(pay)
    dates = {vd for memo, vd, _ in lab.postings() if memo == f"settle {pay.reservation_id}"}
    assert dates == {"2027-03-03"}


# P10 (screens) ---------------------------------------------------------------------------
def test_p10_the_operator_picture_shows_both_sides_of_the_fed_and_the_client_file_does_not() -> (
    None
):
    import importlib.util
    import json

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("x", root / "scripts" / "export_snapshot.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    snapshot = module.build()
    rows = snapshot["where"]["payments"]
    assert [r["fed"] is None for r in rows] == [True, False]
    assert "unconfirmed" in rows[0]["place"] and rows[0]["status"] == "UNRESOLVED"
    assert "Settled at Fedwire" in rows[1]["place"] and rows[1]["status"] == "SETTLED"
    assert rows[1]["fed"]["imad"] in rows[1]["client_text"]
    client = json.dumps(module.client_view(snapshot))
    assert "where" not in json.loads(client) and "IMAD" not in client
    page = (root / "ui" / "praetorium.html").read_text(encoding="utf-8")
    assert "S.where" in page and 'id="where"' in page
