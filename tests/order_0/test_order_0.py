"""ORDER PERMUTATIO-0, Section 5: the seventeen must-fail tests.

Each test asserts the outcome and its side effects (postings, reservations,
events), not only the response.
"""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from permutatio import SIMULATOR_MARKER
from permutatio.clock import Clock, Leg, LegStatus
from permutatio.errors import (
    BlockedPropertyViolation,
    DisabledProduct,
    InterEntityNotPermitted,
    ReplayMismatch,
    UnbalancedPosting,
)
from permutatio.ledger import (
    Account,
    AccountType,
    DispositionEvidence,
    EventStore,
    Ledger,
    PositionState,
    Posting,
)
from permutatio.money import Currency
from permutatio.record import replay_decisions
from permutatio.refdata import load_reference_data
from permutatio.reservations import (
    Authority,
    Outcome,
    ReservationEngine,
    ReservationStatus,
    TransitionRefused,
)
from tests.conftest import NOW, eur_rate, usd_rate

D = Decimal
REFDATA = load_reference_data()


def _two_account_ledger() -> Ledger:
    led = Ledger(EventStore(":memory:"), REFDATA)
    led.open_account(
        Account("A", "TB-NA", AccountType.CENTRAL_BANK_SETTLEMENT, Currency.USD, "TB-NA"), "open:A"
    )
    led.open_account(Account("B", "TB-NA", AccountType.SUSPENSE, Currency.USD, "TB-NA"), "open:B")
    return led


cents = st.integers(min_value=-(10**12), max_value=10**12).map(lambda c: D(c).scaleb(-2))


# 1 --------------------------------------------------------------------------
@settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(a=cents, b=cents, force_balance=st.booleans())
def test_01_postings_must_balance_within_the_entity(
    a: Decimal, b: Decimal, force_balance: bool
) -> None:
    # Half the examples are balanced by construction so both branches are exercised.
    if force_balance:
        b = -a
    led = _two_account_ledger()
    lines = [
        Posting("A", PositionState.SETTLED_CASH, a),
        Posting("B", PositionState.SETTLED_CASH, b),
    ]
    if a + b == 0:
        led.post(lines, "k", "balanced")
        assert led.entity_trial_balance("TB-NA", Currency.USD) == 0
    else:
        with pytest.raises(UnbalancedPosting):
            led.post(lines, "k", "unbalanced")
        assert led.store.events("POSTING") == []


# 2 --------------------------------------------------------------------------
def test_02_inter_entity_posting_only_for_permitted_pairs(ledger: Ledger) -> None:
    ledger.open_account(
        Account("SIM-SUS-TSEC-USD", "TSEC", AccountType.SUSPENSE, Currency.USD, "TSEC"), "open:tsec"
    )
    before = len(ledger.store.events("POSTING"))
    with pytest.raises(InterEntityNotPermitted):
        ledger.post(
            [
                Posting("SIM-CB-NA-USD", PositionState.SETTLED_CASH, D("100.00")),
                Posting("SIM-SUS-NA-USD", PositionState.SETTLED_CASH, D("-100.00")),
                Posting("SIM-SUS-TSEC-USD", PositionState.SETTLED_CASH, D("100.00")),
                Posting("SIM-SUS-TSEC-USD", PositionState.SETTLED_CASH, D("-100.00")),
            ],
            "cross-not-permitted",
            "bank to broker-dealer is not a permitted pair",
        )
    assert len(ledger.store.events("POSTING")) == before
    # The nearby valid case: a permitted intra-group pair, each entity balanced.
    ledger.post(
        [
            Posting("SIM-DDA-ORVANE-US-USD", PositionState.SETTLED_CASH, D("108.00")),
            Posting("SIM-IGN-EU-USD", PositionState.SETTLED_CASH, D("-108.00")),
            Posting("SIM-IGV-EU-EUR", PositionState.SETTLED_CASH, D("100.00")),
            Posting("SIM-DDA-ORVANE-DE-EUR", PositionState.SETTLED_CASH, D("-100.00")),
        ],
        "cross-permitted",
        "intra-group cross-currency transfer",
    )
    assert ledger.entity_trial_balance("TB-NA", Currency.USD) == 0
    assert ledger.entity_trial_balance("TB-EU", Currency.EUR) == 0


# 3 --------------------------------------------------------------------------
def test_03_repeated_idempotency_key_posts_nothing(ledger: Ledger) -> None:
    lines = [
        Posting("SIM-CB-NA-USD", PositionState.SETTLED_CASH, D("10.00")),
        Posting("SIM-SUS-NA-USD", PositionState.SETTLED_CASH, D("-10.00")),
    ]
    first = ledger.post(lines, "same-key", "first")
    second = ledger.post(lines, "same-key", "second attempt")
    assert first.seq == second.seq and second.replayed
    assert ledger.balance("SIM-SUS-NA-USD", PositionState.SETTLED_CASH) == D("-10.00")


# 4 --------------------------------------------------------------------------
def test_04_history_cannot_be_edited(ledger: Ledger) -> None:
    for name in ("update", "edit", "set_balance", "delete", "amend"):
        assert not hasattr(ledger, name)
    with pytest.raises(sqlite3.IntegrityError):
        ledger.store.conn.execute("UPDATE posting_lines SET amount = '0'")
    with pytest.raises(sqlite3.IntegrityError):
        ledger.store.conn.execute("DELETE FROM events")
    assert all(e.payload for e in ledger.store.events())
    marker = ledger.store.conn.execute("SELECT DISTINCT marker FROM events").fetchall()
    assert marker == [(SIMULATOR_MARKER,)]


# 5 --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "state",
    [
        PositionState.TOKEN_TRANSFER,
        PositionState.REDEMPTION_PENDING,
        PositionState.REDEMPTION_RECEIVABLE,
    ],
)
def test_05_tokens_and_redemptions_are_not_cash(ledger: Ledger, state: PositionState) -> None:
    before = ledger.available("SIM-DDA-BRIGHTWELL-USD")
    ledger.post(
        [
            Posting("SIM-SUS-NA-USD", PositionState.SETTLED_CASH, D("500.00")),
            Posting("SIM-DDA-BRIGHTWELL-USD", state, D("-500.00")),
        ],
        f"non-cash:{state}",
        "a non-cash position on the client account",
    )
    assert ledger.balance("SIM-DDA-BRIGHTWELL-USD", state) == D("500.00")
    assert ledger.available("SIM-DDA-BRIGHTWELL-USD") == before


# 6 --------------------------------------------------------------------------
def test_06_blocked_property_never_available_or_released_without_two_people(ledger: Ledger) -> None:
    dda = "SIM-DDA-BRIGHTWELL-USD"
    before = ledger.available(dda)
    ledger.post(
        [
            Posting(dda, PositionState.SETTLED_CASH, D("1000.00")),
            Posting("SIM-BLK-NA-USD", PositionState.BLOCKED, D("-1000.00")),
        ],
        "block",
        "block property on a sanctions hit",
    )
    assert ledger.available(dda) == before - D("1000.00")
    assert ledger.available("SIM-BLK-NA-USD") == 0
    unblock = [
        Posting("SIM-BLK-NA-USD", PositionState.BLOCKED, D("1000.00")),
        Posting(dda, PositionState.SETTLED_CASH, D("-1000.00")),
    ]
    with pytest.raises(BlockedPropertyViolation):
        ledger.post(unblock, "unblock-1", "no evidence")
    with pytest.raises(BlockedPropertyViolation):
        ledger.post(
            unblock, "unblock-2", "one person", DispositionEvidence("CASE-1", "ops.a", "ops.a")
        )
    assert ledger.available(dda) == before - D("1000.00")
    ledger.post(
        unblock, "unblock-3", "licensed release", DispositionEvidence("CASE-1", "ops.a", "risk.b")
    )
    assert ledger.available(dda) == before


# 7 --------------------------------------------------------------------------
@pytest.mark.parametrize("corridor", ["JPY", "CHF", "USD>JPY", "EUR>CHF", "CHF>USD"])
def test_07_any_jpy_or_chf_leg_refuses_the_route(refdata, corridor: str) -> None:  # type: ignore[no-untyped-def]
    product = "CROSS_CURRENCY_PAYMENT" if ">" in corridor else "ACCOUNT_AND_PAYMENTS"
    with pytest.raises(DisabledProduct):
        refdata.role_lookup(product, corridor, "COMMERCIAL")


def test_07b_disabled_entities_cannot_open_accounts(ledger: Ledger) -> None:
    with pytest.raises(DisabledProduct):
        ledger.open_account(
            Account(
                "SIM-DDA-ORVANE-JP-JPY",
                "TB-TYO",
                AccountType.CLIENT_DDA,
                Currency.JPY,
                "SIM-CLI-ORVANE-JP",
            ),
            "open:jp",
        )


# 8 --------------------------------------------------------------------------
def test_08_empty_or_disabled_role_matrix_cell_is_disabled(refdata) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(DisabledProduct, match="D15"):
        refdata.role_lookup("FUND_SWEEP_USD_GOVERNMENT", "USD", "RETAIL")
    with pytest.raises(DisabledProduct, match="no role-matrix entry"):
        refdata.role_lookup("FUND_SWEEP_EUR_LIQUIDITY", "EUR", "RETAIL")
    with pytest.raises(DisabledProduct):
        refdata.role_lookup("STABLECOIN_ISSUANCE", "USD", "COMMERCIAL")
    # The nearby valid case.
    roles = refdata.role_lookup("FUND_SWEEP_EUR_LIQUIDITY", "EUR", "LMNC").roles
    assert roles["custodian_or_depositary"] == "SDL" and roles["fund_manager"] == "TAM-IE"


# 9 --------------------------------------------------------------------------
def test_09_unknown_calendar_entry_is_unresolved_never_reachable() -> None:
    clock = Clock()
    outside = clock.route_status([Leg("T2", date(2028, 3, 1))], NOW)
    assert outside.status is LegStatus.UNRESOLVED
    unverified = clock.route_status([Leg("EURO1", date(2027, 3, 3))], NOW)
    assert unverified.status is LegStatus.UNRESOLVED
    unknown = clock.route_status([Leg("NO_SUCH_RAIL", date(2027, 3, 3))], NOW)
    assert unknown.status is LegStatus.UNRESOLVED
    disabled = clock.route_status([Leg("BOJ_NET", date(2027, 3, 3))], NOW)
    assert disabled.status is LegStatus.DISABLED
    # Nearby valid cases: an open day, a sourced holiday, and an always-open rail.
    assert clock.route_status([Leg("T2", date(2027, 3, 3))], NOW).status is LegStatus.REACHABLE
    assert clock.route_status([Leg("T2", date(2027, 3, 26))], NOW).status is LegStatus.NOT_REACHABLE
    assert clock.route_status([Leg("FEDNOW", date(2027, 3, 7))], NOW).status is LegStatus.REACHABLE


# 10 -------------------------------------------------------------------------
def test_10_expired_cls_payin_makes_the_route_not_reachable() -> None:
    clock = Clock()
    value_date = date(2027, 3, 3)
    alone = clock.route_status([Leg("CLIENT_CUTOFF_EUR", value_date), Leg("T2", value_date)], NOW)
    assert alone.status is LegStatus.REACHABLE
    with_cls = clock.route_status(
        [
            Leg("CLIENT_CUTOFF_EUR", value_date),
            Leg("CLS_PAYIN_USD_EUR", value_date),
            Leg("T2", value_date),
        ],
        NOW,
    )
    assert with_cls.status is LegStatus.NOT_REACHABLE
    assert [r.window_id for r in with_cls.legs if r.status is LegStatus.NOT_REACHABLE] == [
        "CLS_PAYIN_USD_EUR"
    ]


# 11 -------------------------------------------------------------------------
def test_11_refused_replacement_keeps_the_unresolved_original_reserved(
    engine: ReservationEngine, ledger: Ledger, make_request
) -> None:  # type: ignore[no-untyped-def]
    dda = "SIM-DDA-BRIGHTWELL-USD"
    start = ledger.available(dda)
    original = make_request("orig", "SIM-CLI-BRIGHTWELL", dda, "100000.00")
    assert engine.reserve(original, usd_rate(), NOW).outcome is Outcome.RESERVED
    rid = "RSV-orig"
    engine.transition(rid, ReservationStatus.IN_FLIGHT, "t1")
    engine.transition(rid, ReservationStatus.UNRESOLVED, "t2")

    replacement = make_request(
        "repl", "SIM-CLI-BRIGHTWELL", dda, "100000.00", replaces_payment_id="PAY-orig"
    )
    assert (
        engine.reserve(replacement, usd_rate(), NOW).outcome is Outcome.REFUSED_ORIGINAL_UNRESOLVED
    )
    assert engine.status(rid) is ReservationStatus.UNRESOLVED
    # The money moves with the status (rule B4): held as UNRESOLVED, never available.
    assert ledger.balance(dda, PositionState.UNRESOLVED) == D("100000.00")
    assert ledger.balance(dda, PositionState.RESERVED) == 0
    assert ledger.available(dda) == start - D("100000.00")
    with pytest.raises(TransitionRefused):
        engine.transition(rid, ReservationStatus.RELEASED, "t3")
    with pytest.raises(TransitionRefused):
        engine.transition(rid, ReservationStatus.RESOLVED_NOT_EXECUTED, "t4", evidence=None)
    with pytest.raises(TransitionRefused):
        engine.transition(
            rid,
            ReservationStatus.RESOLVED_NOT_EXECUTED,
            "t5",
            "camt.029 not executed",
            "ops.a",
            "ops.a",
        )
    # Authoritative evidence from two people resolves it; only then can a replacement proceed.
    engine.transition(
        rid,
        ReservationStatus.RESOLVED_NOT_EXECUTED,
        "t6",
        "camt.029 not executed",
        "ops.a",
        "risk.b",
    )
    engine.transition(rid, ReservationStatus.RELEASED, "t7")
    assert ledger.available(dda) == start
    again = make_request(
        "repl2", "SIM-CLI-BRIGHTWELL", dda, "100000.00", replaces_payment_id="PAY-orig"
    )
    assert engine.reserve(again, usd_rate(), NOW).outcome is Outcome.RESERVED


# 12 -------------------------------------------------------------------------
def test_12_concurrent_reservations_cannot_both_breach_the_group_limit(
    db_path: str, ledger: Ledger, make_request
) -> None:  # type: ignore[no-untyped-def]
    dda = "SIM-DDA-BRIGHTWELL-USD"
    first = ReservationEngine(ledger.store, ledger, REFDATA)
    seed = make_request(
        "seed", "SIM-CLI-BRIGHTWELL", dda, "400000.00", beneficiary="SIM-BEN-A", creditor="C-A"
    )
    assert first.reserve(seed, usd_rate(), NOW).outcome is Outcome.RESERVED

    results: list[Outcome] = []
    barrier = threading.Barrier(2)

    def worker(key: str, beneficiary: str) -> None:
        store = EventStore(db_path)
        eng = ReservationEngine(store, Ledger(store, REFDATA), REFDATA)
        req = make_request(
            key,
            "SIM-CLI-BRIGHTWELL",
            dda,
            "400000.00",
            beneficiary=beneficiary,
            creditor=beneficiary,
        )
        barrier.wait()
        results.append(eng.reserve(req, usd_rate(), NOW).outcome)

    threads = [
        threading.Thread(target=worker, args=("c1", "SIM-BEN-B")),
        threading.Thread(target=worker, args=("c2", "SIM-BEN-C")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == sorted([Outcome.RESERVED, Outcome.REQUIRES_HUMAN_GROUP_LIMIT])
    assert ledger.balance(dda, PositionState.RESERVED) == D("800000.00")


# 13 -------------------------------------------------------------------------
def test_13_split_payments_across_currencies_and_entities_are_aggregated(
    engine: ReservationEngine, make_request
) -> None:  # type: ignore[no-untyped-def]
    usd_leg = make_request(
        "orv-usd",
        "SIM-CLI-ORVANE-US",
        "SIM-DDA-ORVANE-US-USD",
        "15000000.00",
        beneficiary="SIM-BEN-SUPPLIER",
    )
    assert engine.reserve(usd_leg, usd_rate(), NOW).outcome is Outcome.RESERVED
    eur_leg = make_request(
        "orv-eur",
        "SIM-CLI-ORVANE-DE",
        "SIM-DDA-ORVANE-DE-EUR",
        "14000000.00",
        currency=Currency.EUR,
        beneficiary="SIM-BEN-SUPPLIER",
    )
    decision = engine.reserve(eur_leg, eur_rate(), NOW)
    assert decision.outcome is Outcome.REQUIRES_CHECKER_AND_SECOND_CHANNEL
    assert decision.matched_reservations == ("RSV-orv-usd",)
    # Same obligation, different beneficiary: still linked.
    linked = make_request(
        "orv-obl",
        "SIM-CLI-ORVANE-DE",
        "SIM-DDA-ORVANE-DE-EUR",
        "14000000.00",
        currency=Currency.EUR,
        beneficiary="SIM-BEN-OTHER",
        creditor="SIM-CRED-OTHER",
        obligation="OBL-orv-usd",
    )
    assert (
        engine.reserve(linked, eur_rate(), NOW).outcome
        is Outcome.REQUIRES_CHECKER_AND_SECOND_CHANNEL
    )
    # Nearby valid case: an unrelated payment for the same group within its limits.
    unrelated = make_request(
        "orv-ok",
        "SIM-CLI-ORVANE-US",
        "SIM-DDA-ORVANE-US-USD",
        "5000000.00",
        beneficiary="SIM-BEN-UNRELATED",
        creditor="SIM-CRED-UNRELATED",
    )
    assert engine.reserve(unrelated, usd_rate(), NOW).outcome is Outcome.RESERVED


# 14 -------------------------------------------------------------------------
def test_14_stale_rate_or_favourable_rounding_cannot_fit_a_limit(
    engine: ReservationEngine, ledger: Ledger, make_request
) -> None:  # type: ignore[no-untyped-def]
    before = ledger.balance("SIM-DDA-ORVANE-DE-EUR", PositionState.RESERVED)
    stale = make_request(
        "stale", "SIM-CLI-ORVANE-DE", "SIM-DDA-ORVANE-DE-EUR", "1000.00", currency=Currency.EUR
    )
    old_rate = eur_rate(NOW - timedelta(minutes=16))
    assert engine.reserve(stale, old_rate, NOW).outcome is Outcome.REFUSED_STALE_RATE
    # 18,518,518.52 EUR x 1.0800 = 20,000,000.0016 USD. Rounded half-even it would be
    # exactly the 20m ceiling; rounded against release it is 20,000,000.01, above it.
    edge = make_request(
        "edge", "SIM-CLI-ORVANE-DE", "SIM-DDA-ORVANE-DE-EUR", "18518518.52", currency=Currency.EUR
    )
    decision = engine.reserve(edge, eur_rate(), NOW)
    assert decision.outcome is Outcome.REQUIRES_CHECKER_AND_SECOND_CHANNEL
    assert decision.usd_equivalent == "20000000.01"
    assert ledger.balance("SIM-DDA-ORVANE-DE-EUR", PositionState.RESERVED) == before


# 15 -------------------------------------------------------------------------
def test_15_institutional_unattended_release_is_disabled(
    engine: ReservationEngine, ledger: Ledger, make_request
) -> None:  # type: ignore[no-untyped-def]
    dda = "SIM-DDA-QUILLFERN-USD"
    standing = make_request("q1", "SIM-CLI-QUILLFERN", dda, "1000.00")
    assert engine.reserve(standing, usd_rate(), NOW).outcome is Outcome.DISABLED_UNATTENDED
    assert ledger.balance(dda, PositionState.RESERVED) == 0
    approved = make_request(
        "q2",
        "SIM-CLI-QUILLFERN",
        dda,
        "150000000.00",
        authority=Authority.HUMAN_APPROVED,
        approval_ref="APR-1",
    )
    assert engine.reserve(approved, usd_rate(), NOW).outcome is Outcome.RESERVED


# 16 -------------------------------------------------------------------------
def test_16_replay_uses_recorded_values_not_live_ones(
    store: EventStore, ledger: Ledger, refdata, make_request
) -> None:  # type: ignore[no-untyped-def]
    engine = ReservationEngine(store, ledger, refdata)
    engine.reserve(
        make_request("r1", "SIM-CLI-BRIGHTWELL", "SIM-DDA-BRIGHTWELL-USD", "450000.00"),
        usd_rate(),
        NOW,
    )
    engine.reserve(
        make_request(
            "r2", "SIM-CLI-ORVANE-DE", "SIM-DDA-ORVANE-DE-EUR", "9000000.00", currency=Currency.EUR
        ),
        eur_rate(),
        NOW,
    )
    engine.reserve(
        make_request("r3", "SIM-CLI-ANA", "SIM-DDA-ANA-USD", "60000.00"), usd_rate(), NOW
    )
    # Live values change afterwards: lower ceilings, a new rate, a later clock.
    tighter = replace(
        refdata.limits,
        segments={
            k: replace(v, per_payment_ceiling_usd=D("1.00"))
            for k, v in refdata.limits.segments.items()
        },
    )
    live = ReservationEngine(store, ledger, replace(refdata, limits=tighter))
    later = NOW + timedelta(hours=1)
    # Proof the live values really changed: the same request now decides differently.
    again = make_request(
        "r1-live",
        "SIM-CLI-BRIGHTWELL",
        "SIM-DDA-BRIGHTWELL-USD",
        "1000.00",
        beneficiary="SIM-BEN-LIVE",
        creditor="SIM-CRED-LIVE",
    )
    assert live.reserve(again, usd_rate(later), later).outcome is (
        Outcome.REQUIRES_CHECKER_AND_SECOND_CHANNEL
    )
    # Replay reproduces every recorded decision, including the original three.
    assert replay_decisions(store) == 4
    # And it fails loudly when a recorded decision does not follow from its inputs.
    first = store.events("DECISION")[0].payload
    forged = {**first, "decision": {**first["decision"], "outcome": "RESERVED", "reasons": []}}
    store.append("forged-decision", "DECISION", forged)
    with pytest.raises(ReplayMismatch):
        replay_decisions(store)


# 17 -------------------------------------------------------------------------
def test_17_crash_mid_reservation_leaves_all_or_nothing(
    store: EventStore, engine: ReservationEngine, ledger: Ledger, make_request
) -> None:  # type: ignore[no-untyped-def]
    dda = "SIM-DDA-BRIGHTWELL-USD"
    before_available = ledger.available(dda)
    before_events = len(store.events())

    def crash(point: str) -> None:
        if point == "reserve.after_decision":
            raise RuntimeError("simulated crash")

    store.fault_hook = crash
    with pytest.raises(RuntimeError):
        engine.reserve(make_request("crash", "SIM-CLI-BRIGHTWELL", dda, "1000.00"), usd_rate(), NOW)
    assert len(store.events()) == before_events
    assert ledger.available(dda) == before_available

    def crash_lines(point: str) -> None:
        if point == "ledger.post.mid_lines":
            raise RuntimeError("simulated crash between posting lines")

    store.fault_hook = crash_lines
    with pytest.raises(RuntimeError):
        ledger.post(
            [
                Posting("SIM-CB-NA-USD", PositionState.SETTLED_CASH, D("5.00")),
                Posting("SIM-SUS-NA-USD", PositionState.SETTLED_CASH, D("-5.00")),
            ],
            "crash-lines",
            "partial",
        )
    assert len(store.events()) == before_events
    assert store.conn.execute(
        "SELECT COUNT(*) FROM posting_lines WHERE account_id='SIM-SUS-NA-USD'"
    ).fetchone() == (0,)
    # After restart (a fresh connection), the state is the same.
    store.fault_hook = None
    reopened = EventStore(store.path)
    assert len(reopened.events()) == before_events


def test_11b_replacing_a_settled_payment_is_refused(
    engine: ReservationEngine, make_request
) -> None:  # type: ignore[no-untyped-def]
    dda = "SIM-DDA-BRIGHTWELL-USD"
    engine.reserve(make_request("paid", "SIM-CLI-BRIGHTWELL", dda, "1000.00"), usd_rate(), NOW)
    engine.transition("RSV-paid", ReservationStatus.IN_FLIGHT, "s1")
    engine.transition(
        "RSV-paid", ReservationStatus.SETTLED, "s2", settlement_account="SIM-CB-NA-USD"
    )
    dup = make_request("dup", "SIM-CLI-BRIGHTWELL", dda, "1000.00", replaces_payment_id="PAY-paid")
    assert engine.reserve(dup, usd_rate(), NOW).outcome is Outcome.REFUSED_ORIGINAL_UNRESOLVED
