"""ORDER PERMUTATIO-7: one release path. Must-fail tests.

Every message-lab payment and every sweep leg is released by the release engine at its
single commit point, under a mandate, with digest-bound authority, authoritative
screening and the emergency halt. Each refusal is paired with the nearby valid case.
SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest

from permutatio.clock import Clock
from permutatio.ledger import Account, AccountType, EventStore, Ledger, PositionState, Posting
from permutatio.messages.lab import STREET_PARTY, MessageLab, NotReleased
from permutatio.messages.model import Party, PostalAddress
from permutatio.money import Currency
from permutatio.rails import Disposition
from permutatio.refdata import load_reference_data
from permutatio.release import AuthorityError, Directory, ReleaseEngine
from permutatio.reservations import TransitionRefused
from permutatio.sweeps import (
    Action,
    Forecast,
    FundRegister,
    SweepAgreement,
    SweepBook,
    SweepDecision,
    SweepError,
    plan,
)

BW = "SIM-CLI-BRIGHTWELL"
ADDRESS = PostalAddress("Quay Street", "3", "00000", "Testtown", "US")


def _lab() -> MessageLab:
    return MessageLab.fresh()


def _out(lab: MessageLab) -> int:
    return len(lab.store.events("MESSAGE_OUT"))


# ---- the message lab ---------------------------------------------------------------------------
def test_r1_an_unauthorized_payment_is_not_sent() -> None:
    lab = _lab()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    with pytest.raises(NotReleased) as err:
        lab.send(pay)
    assert err.value.result.disposition is Disposition.HOLD and err.value.result.code == "AUTH"
    assert _out(lab) == 0 and lab.status(pay) == "RESERVED"
    assert lab.release_decisions(pay)[-1]["disposition"] == "HOLD"
    lab.verify_beneficiary(pay)
    lab.authorize(pay, "brightwell.treasurer")
    lab.send(pay)
    assert _out(lab) == 1


def test_r2_the_intake_agent_that_staged_it_cannot_authorize_it() -> None:
    lab = _lab()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    with pytest.raises(AuthorityError):
        lab.verify_beneficiary(pay)
        lab.authorize(pay, "agent.intake")
    assert lab.order_of(pay).order_id == pay.payment_id


@pytest.mark.parametrize("who", ["ana.r", "brightwell.ap", "bank.coverage"])
def test_r3_only_a_person_entitled_for_the_client_authorizes(who: str) -> None:
    lab = _lab()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    lab.verify_beneficiary(pay)
    lab.authorize(pay, who)
    with pytest.raises(NotReleased, match="entitled"):
        lab.send(pay)
    lab.verify_beneficiary(pay)
    lab.authorize(pay, "risk.b")  # a bank checker under the client's mandate
    lab.send(pay)
    assert _out(lab) == 1


def test_r4_above_the_threshold_a_second_channel_is_required() -> None:
    lab = _lab()
    pay = lab.instruct_and_reserve(BW, "300000.00", "USD")
    lab.verify_beneficiary(pay)
    lab.authorize(pay, "brightwell.treasurer")
    with pytest.raises(NotReleased, match="second channel"):
        lab.send(pay)
    lab.verify_beneficiary(pay)
    lab.authorize(pay, "brightwell.treasurer", second_channel=True)
    lab.send(pay)
    assert _out(lab) == 1


def test_r5_the_halt_stops_every_send_and_only_a_person_lifts_it() -> None:
    lab = _lab()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    lab.verify_beneficiary(pay)
    lab.authorize(pay, "brightwell.treasurer")
    with pytest.raises(AuthorityError):
        lab.halt("agent.intake")
    lab.halt("head.c")
    with pytest.raises(TransitionRefused, match="halt"):
        lab.send(pay)
    with pytest.raises(AuthorityError):
        lab.halt("agent.intake", on=False)
    lab.halt("head.c", on=False)
    lab.send(pay)
    assert _out(lab) == 1


@pytest.mark.parametrize(
    "creditor",
    [
        Party("Voskar Trading FZE", ADDRESS, "SIM-EXT-VOSKAR"),
        Party("KASPAR ULRIC DORN", ADDRESS, "SIM-EXT-ANYWHERE"),
        Party("Meridian Holdings, Ltd.", ADDRESS, "SIM-EXT-OTHER"),
    ],
)
def test_r6_a_listed_beneficiary_is_held_for_a_person(creditor: Party) -> None:
    lab = _lab()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD", creditor=creditor)
    lab.verify_beneficiary(pay)
    lab.authorize(pay, "brightwell.treasurer")
    with pytest.raises(NotReleased) as err:
        lab.send(pay)
    assert err.value.result.code == "SCRN" and err.value.result.disposition is Disposition.HOLD
    assert _out(lab) == 0
    clean = lab.instruct_and_reserve(BW, "1000.00", "USD", creditor=STREET_PARTY)
    lab.authorized_send(clean)
    assert _out(lab) == 1


def test_r7_a_revoked_mandate_blocks_the_send() -> None:
    lab = _lab()
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    lab.verify_beneficiary(pay)
    lab.authorize(pay, "brightwell.treasurer")
    lab.release.revoke_mandate("head.c", "SIM-MND-BRIGHTWELL")
    with pytest.raises(NotReleased, match="REVOKED"):
        lab.send(pay)
    assert _out(lab) == 0


def test_r8_every_sent_payment_has_one_intent_bound_to_its_staged_order() -> None:
    lab = _lab()
    lab.run_scenario("busy_day")
    intents = {i["order_id"]: i for i in lab.release.intents()}
    sent = lab.sent()
    assert len(sent) == 4 and len(intents) == 4
    for uetr, msg in sent.items():
        pay = lab.payment(uetr)
        intent = intents[pay.payment_id]
        assert intent["digest"] == lab.digest_of(pay)
        assert D(intent["amount"]) == msg.amount and intent["rail"] == "FEDWIRE_FUNDS"


def test_r9_an_authorization_survives_a_restart(tmp_path: Path) -> None:
    path = str(tmp_path / "lab.sqlite")
    lab = MessageLab.fresh(path=path)
    pay = lab.instruct_and_reserve(BW, "1000.00", "USD")
    lab.verify_beneficiary(pay)
    lab.authorize(pay, "brightwell.treasurer")
    again = MessageLab.open(path)
    again.send(again.payment(pay.uetr))
    assert len(again.sent()) == 1


def test_r10_a_refused_reservation_is_never_staged() -> None:
    lab = _lab()
    pay = lab.instruct_and_reserve("SIM-CLI-ANA", "300000.00", "USD")
    assert pay.outcome != "RESERVED"
    assert not [
        e for e in lab.store.events("ORDER_STAGED") if e.payload["order_id"] == pay.payment_id
    ]
    with pytest.raises(TransitionRefused):
        lab.send(pay)


def test_r11_replay_carries_the_same_intents() -> None:
    lab = _lab()
    lab.run_scenario("busy_day")
    twin = lab.replay_from_message_log()
    assert [i["digest"] for i in twin.release.intents()] == [
        i["digest"] for i in lab.release.intents()
    ]


# ---- sweeps --------------------------------------------------------------------------------------
NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
FUNDS = FundRegister.load()
DDA = "SIM-DDA-BRIGHTWELL-USD"
AGREEMENT = SweepAgreement(
    "SIM-SWP-BW-7", "v1", BW, "COMMERCIAL", DDA, "TB-NA", "USD", D("1000000.00"),
    ("SIM-FUND-TGMF",), D("10000000.00"), "client.treasurer", "bank.coverage",
)  # fmt: skip
FORECAST = Forecast(NOW - timedelta(minutes=5), D("300000"), D("200000"), D("500000"), D("0.90"))


def _book(with_release: bool = True, register: bool = True) -> tuple[Ledger, SweepBook]:
    ledger = Ledger(EventStore(), load_reference_data())
    for acct in (
        Account("SIM-CB-NA-USD", "TB-NA", AccountType.CENTRAL_BANK_SETTLEMENT, Currency.USD,
                "TB-NA"),
        Account("SIM-SUS-NA-USD", "TB-NA", AccountType.SUSPENSE, Currency.USD, "TB-NA"),
        Account(DDA, "TB-NA", AccountType.CLIENT_DDA, Currency.USD, BW),
    ):  # fmt: skip
        ledger.open_account(acct, f"open:{acct.id}")
    ledger.post(
        [Posting("SIM-CB-NA-USD", PositionState.SETTLED_CASH, D("5000000.00")),
         Posting(DDA, PositionState.SETTLED_CASH, D("-5000000.00"))], "fund", "opening deposit",
    )  # fmt: skip
    release = ReleaseEngine(ledger.store, Directory.load()) if with_release else None
    book = SweepBook(ledger, FUNDS, {"TB-NA": "SIM-CB-NA-USD"}, {"TB-NA": "SIM-SUS-NA-USD"},
                     release=release)  # fmt: skip
    if register:
        book.register(AGREEMENT, "head.c")
    return ledger, book


def _invest() -> SweepDecision:
    return plan(AGREEMENT, FUNDS, D("5000000.00"), {}, FORECAST, NOW, Clock())


def _cash(ledger: Ledger) -> D:
    return ledger.balance(DDA, PositionState.SETTLED_CASH)


def test_s1_a_book_without_the_release_engine_executes_nothing() -> None:
    ledger, book = _book(with_release=False, register=False)
    with pytest.raises(SweepError, match="release engine"):
        book.execute(_invest(), AGREEMENT, NOW, "k")
    assert _cash(ledger) == D("5000000.00")


def test_s2_an_unregistered_agreement_executes_nothing() -> None:
    ledger, book = _book(register=False)
    with pytest.raises(SweepError, match="not released"):
        book.execute(_invest(), AGREEMENT, NOW, "k")
    assert _cash(ledger) == D("5000000.00")
    assert ledger.store.events("SWEEP_REFUSED")


def test_s3_a_leg_outside_the_standing_instruction_is_refused_and_nothing_posts() -> None:
    ledger, book = _book()
    d = _invest()
    too_big = replace(d, legs=(replace(d.legs[0], amount=D("20000000.00")),))
    with pytest.raises(SweepError, match="per-payment limit"):
        book.execute(too_big, AGREEMENT, NOW, "big")
    assert _cash(ledger) == D("5000000.00")
    elsewhere = replace(d, legs=(replace(d.legs[0], fund="SIM-FUND-TPIF"),))
    with pytest.raises(SweepError, match="destination"):
        book.execute(elsewhere, AGREEMENT, NOW, "other")
    assert _cash(ledger) == D("5000000.00")
    book.execute(d, AGREEMENT, NOW, "ok")
    assert _cash(ledger) == D("5000000.00") - d.total


def test_s4_the_halt_stops_sweeps() -> None:
    ledger, book = _book()
    assert book.release is not None
    book.release.halt("head.c", True)
    with pytest.raises(SweepError, match="halt"):
        book.execute(_invest(), AGREEMENT, NOW, "k")
    assert _cash(ledger) == D("5000000.00")
    book.release.halt("head.c", False)
    book.execute(_invest(), AGREEMENT, NOW, "k")
    assert _cash(ledger) < D("5000000.00")


def test_s5_registration_needs_two_different_people() -> None:
    _, book = _book(register=False)
    alias = replace(AGREEMENT, approved_by_bank="client.treasurer.mobile")
    with pytest.raises(SweepError, match="two different people"):
        book.register(alias, "head.c")
    with pytest.raises(AuthorityError):
        book.register(AGREEMENT, "agent.sweep")  # an agent cannot set a mandate


def test_s6_every_executed_leg_has_an_intent_under_the_standing_instruction() -> None:
    ledger, book = _book()
    d = _invest()
    book.execute(d, AGREEMENT, NOW, "k")
    book.execute(d, AGREEMENT, NOW, "k")  # a retry returns the committed release
    assert book.release is not None
    intents = book.release.intents()
    assert len(intents) == len(d.legs) == 1
    assert intents[0]["standing_id"] == AGREEMENT.id and D(intents[0]["amount"]) == d.total
    assert _cash(ledger) == D("5000000.00") - d.total


def test_s7_a_redemption_releases_from_the_holding_back_to_the_account() -> None:
    ledger, book = _book()
    book.execute(_invest(), AGREEMENT, NOW, "inv")
    spend = D("1300000.00")
    ledger.post(
        [Posting(DDA, PositionState.SETTLED_CASH, spend),
         Posting("SIM-CB-NA-USD", PositionState.SETTLED_CASH, -spend)], "spend", "payments",
    )  # fmt: skip
    r = plan(AGREEMENT, FUNDS, _cash(ledger), book.holdings(AGREEMENT), FORECAST, NOW, Clock())
    assert r.action is Action.REDEEM
    book.execute(r, AGREEMENT, NOW, "red")
    assert book.release is not None
    red = [i for i in book.release.intents() if i["order_id"].endswith("-red-0")]
    assert len(red) == 1 and date.fromisoformat(red[0]["value_date"]) >= NOW.date()


def test_r12_the_live_demo_explains_a_screening_hold_instead_of_failing(tmp_path: Path) -> None:
    from permutatio.cli import run_live

    result = run_live("Voskar Trading FZE", "1000", tmp_path)
    assert result == {"outcome": "HOLD", "code": "SCRN", "healthy": True}
