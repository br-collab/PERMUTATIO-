"""ORDER PERMUTATIO-3: rails and the rail gate. Written as must-fail tests.

The gate decides which rail may carry a payment, or why none can: the instructed
value date and the required finality first, then the lowest cost to the client,
then the fastest settlement (charter E2.2). It never moves a value date later,
never swaps a rail the client named, and fails closed on anything it cannot read.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from permutatio.clock import Clock
from permutatio.rails import (
    TRANSITIONS,
    Disposition,
    Finality,
    FinalityNeed,
    Funding,
    Position,
    RailError,
    RailRegister,
    RouteRequest,
    check_register,
    decide,
    funding,
    record,
    replay,
    transition,
)

ROOT = Path(__file__).resolve().parents[2]
REG = RailRegister.load()
CLOCK = Clock()
NINE_AM = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)  # Wednesday 09:00 New York
AFTER_FEDWIRE = datetime(2027, 3, 4, 0, 1, tzinfo=UTC)  # 19:01 New York
SATURDAY = datetime(2027, 3, 6, 11, 0, tzinfo=UTC)
TODAY = date(2027, 3, 3)
USD_ALL = frozenset({"FEDWIRE_FUNDS", "CHIPS", "ACH", "FEDNOW", "RTP"})
EUR_ALL = frozenset({"T2", "EURO1", "SEPA_SCT", "SEPA_INST"})
GBP_ALL = frozenset({"CHAPS", "FASTER_PAYMENTS", "BACS"})
RICH = Position(D("1000000000"))


def req(amount: str, ccy: str = "USD", **kw: object) -> RouteRequest:
    reach = {"USD": USD_ALL, "EUR": EUR_ALL, "GBP": GBP_ALL}.get(ccy, frozenset())
    base: dict[str, object] = {
        "payment_id": "PAY-T",
        "currency": ccy,
        "amount": D(amount),
        "value_date": TODAY,
        "reachable": reach,
    }
    base.update(kw)
    return RouteRequest(**base)  # type: ignore[arg-type]


def gate(r: RouteRequest, now: datetime = NINE_AM, pos: Position = RICH):  # type: ignore[no-untyped-def]
    return decide(r, pos, REG, CLOCK, now)


# R1 the register ------------------------------------------------------------------------------
def test_r1_every_rail_traces_to_a_window_and_a_rail_hours_row() -> None:
    assert check_register(REG, CLOCK) == []
    hours = (ROOT / "docs" / "reference" / "RAIL-HOURS.md").read_text(encoding="utf-8")
    for rail in REG.rails.values():
        assert rail.source.split(",")[0] in hours, rail.id


def test_r1_sourced_caps_match_rail_hours() -> None:
    assert REG.rails["FEDNOW"].cap == D("10000000.00")
    assert REG.rails["RTP"].cap == D("10000000.00")
    assert REG.rails["FASTER_PAYMENTS"].cap == D("1000000.00")


def test_r1_disabled_currencies_have_no_enabled_rail() -> None:
    for rail in REG.rails.values():
        if rail.currency in ("JPY", "CHF"):
            assert rail.status == "DISABLED"


def test_r1_the_register_check_catches_an_inconsistent_file(tmp_path: Path) -> None:
    import shutil

    for name in ("windows.json", "rails.json"):
        shutil.copy(ROOT / "data" / name, tmp_path / name)
    shutil.copytree(ROOT / "data" / "calendars", tmp_path / "calendars")
    doc = json.loads((tmp_path / "rails.json").read_text())
    doc["rails"][0]["window"] = "NO_SUCH_WINDOW"
    (tmp_path / "rails.json").write_text(json.dumps(doc))
    assert check_register(RailRegister.load(tmp_path), Clock(tmp_path)) != []


# R2 choosing ------------------------------------------------------------------------------------
def test_r2_finality_and_value_date_first_then_cost_then_speed() -> None:
    d = gate(req("250000.00"))
    assert d.disposition is Disposition.PASS and d.rail == "FEDNOW"
    lost = {a.rail: a.lost_because for a in d.alternatives}
    assert lost["FEDWIRE_FUNDS"].startswith("costs")
    assert lost["RTP"] == "tie broken by rail name"
    assert lost["ACH"] == "not eligible"


def test_r2_every_alternative_is_recorded_with_its_reason() -> None:
    d = gate(req("250000.00"))
    assert {a.rail for a in d.alternatives} == {r.id for r in REG.for_currency("USD")}
    for a in d.alternatives:
        assert a.eligible or a.reasons, a.rail


def test_r2_above_the_instant_cap_goes_high_value() -> None:
    d = gate(req("25000000.00"))
    assert d.rail == "CHIPS"
    fednow = next(a for a in d.alternatives if a.rail == "FEDNOW")
    assert any("scheme cap (SOURCED)" in r for r in fednow.reasons)


def test_r2_deferred_net_never_meets_same_day_finality() -> None:
    d = gate(req("500.00", "GBP"))
    fps = next(a for a in d.alternatives if a.rail == "FASTER_PAYMENTS")
    assert not fps.eligible and any("DEFERRED_NET" in r for r in fps.reasons)
    assert d.rail == "CHAPS"
    assert gate(req("500.00", "GBP", need=FinalityNeed.ANY)).rail == "FASTER_PAYMENTS"


def test_r2_unreachable_beneficiary_bank_is_respected() -> None:
    d = gate(req("250000.00", reachable=frozenset({"FEDWIRE_FUNDS"})))
    assert d.rail == "FEDWIRE_FUNDS"


# R3 time --------------------------------------------------------------------------------------
def test_r3_after_fedwire_closes_a_large_payment_is_blocked_not_rolled() -> None:
    d = gate(req("25000000.00"), AFTER_FEDWIRE)
    assert d.disposition is Disposition.BLOCK and d.rail is None
    assert "never moves a value date later" in d.reasons[0]


def test_r3_after_fedwire_closes_instant_rails_still_carry_small_payments() -> None:
    d = gate(req("250000.00"), AFTER_FEDWIRE)
    assert d.rail in ("FEDNOW", "RTP") and d.disposition is Disposition.PASS


def test_r3_weekend_instant_works_rtgs_does_not() -> None:
    sat = date(2027, 3, 6)
    d = gate(req("5000.00", "EUR", value_date=sat), SATURDAY)
    assert d.rail == "SEPA_INST"
    t2 = next(a for a in d.alternatives if a.rail == "T2")
    assert not t2.eligible and any("weekend" in r for r in t2.reasons)


def test_r3_lead_days_for_batch_rails() -> None:
    same_day = gate(req("5000.00", "GBP", need=FinalityNeed.ANY))
    bacs = next(a for a in same_day.alternatives if a.rail == "BACS")
    assert not bacs.eligible  # Bacs needs two business days before the value date
    later = gate(req("5000.00", "GBP", need=FinalityNeed.ANY, value_date=date(2027, 3, 8)))
    assert next(a for a in later.alternatives if a.rail == "BACS").eligible
    assert later.rail == "BACS"  # cheapest once it can make the date


# R4 fail closed and client instructions ---------------------------------------------------------
def test_r4_an_unverified_window_is_indeterminate_never_pass() -> None:
    d = gate(req("5000000.00", "EUR", named_rail="EURO1"))
    assert d.disposition is Disposition.INDETERMINATE and d.rail is None


def test_r4_only_unresolved_candidates_is_indeterminate() -> None:
    d = gate(req("5000000.00", "EUR", reachable=frozenset({"EURO1"})))
    assert d.disposition is Disposition.INDETERMINATE


def test_r4_a_named_rail_is_never_swapped() -> None:
    d = gate(req("25000000.00", named_rail="FEDNOW"))
    assert d.disposition is Disposition.BLOCK and d.rail is None
    assert "does not swap" in d.reasons[1]
    ok = gate(req("250000.00", named_rail="FEDWIRE_FUNDS"))
    assert ok.rail == "FEDWIRE_FUNDS" and ok.disposition is Disposition.PASS


def test_r4_disabled_currencies_are_blocked() -> None:
    d = gate(req("1000", "JPY"))
    assert d.disposition is Disposition.BLOCK and "disabled" in d.reasons[0]


def test_r4_on_us_goes_on_the_book_every_day() -> None:
    d = gate(req("5000.00", beneficiary_on_us=True, value_date=date(2027, 3, 6)), SATURDAY)
    assert d.rail == "ON_US_BOOK" and d.disposition is Disposition.PASS


# R5 funding (six answers) ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("pos", "expected"),
    [
        (Position(D("1000")), Funding.FUNDED),
        (Position(D("100"), facility_headroom=D("900")), Funding.FUNDED),
        (Position(D("100"), expected_credits=D("900")), Funding.WILL_QUEUE),
        (Position(D("100"), redemption_pending=D("900")), Funding.SWEEP_PENDING),
        (Position(D("100"), facility_headroom=D("50")), Funding.CAP_BREACH),
        (Position(D("100")), Funding.WILL_FAIL),
        (Position(None), Funding.INDETERMINATE),
        (Position(D("100"), expected_credits=None), Funding.INDETERMINATE),
    ],
)
def test_r5_funding_has_six_answers(pos: Position, expected: Funding) -> None:
    assert funding(pos, D("1000"))[0] is expected


def test_r5_unfunded_payments_hold_with_the_rail_proposed() -> None:
    d = gate(req("250000.00"), pos=Position(D("1000"), redemption_pending=D("500000")))
    assert d.disposition is Disposition.HOLD and d.rail == "FEDNOW"
    assert d.funding is Funding.SWEEP_PENDING and "redemption" in d.action
    unknown = gate(req("250000.00"), pos=Position(None))
    assert unknown.disposition is Disposition.INDETERMINATE


# R6 replay --------------------------------------------------------------------------------------
def test_r6_a_recorded_decision_replays_and_tampering_is_detected() -> None:
    r, pos = req("250000.00"), Position(D("1000"), expected_credits=D("300000"))
    rec = record(r, pos, gate(r, pos=pos), NINE_AM)
    assert replay(json.loads(json.dumps(rec)), REG, CLOCK)
    rec["decision"]["rail"] = "FEDWIRE_FUNDS"
    assert not replay(rec, REG, CLOCK)


# R7 finality is a fact --------------------------------------------------------------------------
def test_r7_a_settled_gross_final_payment_can_never_be_rejected() -> None:
    assert transition(Finality.GROSS_FINAL, "SUBMITTED", "SETTLED") == "SETTLED"
    with pytest.raises(RailError):
        transition(Finality.GROSS_FINAL, "SETTLED", "REJECTED")
    with pytest.raises(RailError):
        transition(Finality.LEDGER_FINAL, "POSTED", "REJECTED")


def test_r7_a_queued_payment_is_not_a_failed_payment() -> None:
    assert "QUEUED" in TRANSITIONS[Finality.GROSS_FINAL]["SUBMITTED"]
    assert "REJECTED" not in TRANSITIONS[Finality.GROSS_FINAL]["SETTLED"]


def test_r7_deferred_net_can_be_returned_after_settlement() -> None:
    assert transition(Finality.DEFERRED_NET, "SETTLED_NET", "RETURNED") == "RETURNED"


# R8 property: the chosen rail always satisfies every hard rule ---------------------------------
@settings(max_examples=300, deadline=None)
@given(
    ccy=st.sampled_from(["USD", "EUR", "GBP"]),
    cents=st.integers(1, 5_000_000_000),
    need=st.sampled_from(list(FinalityNeed)),
    minutes=st.integers(0, 60 * 24 * 4),
    on_us=st.booleans(),
)
def test_r8_the_chosen_rail_always_satisfies_the_hard_rules(
    ccy: str, cents: int, need: FinalityNeed, minutes: int, on_us: bool
) -> None:
    from datetime import timedelta

    now = NINE_AM + timedelta(minutes=minutes)
    r = req(f"{cents / 100:.2f}", ccy, need=need, beneficiary_on_us=on_us)
    d = gate(r, now)
    if d.rail is None:
        assert d.disposition in (Disposition.BLOCK, Disposition.INDETERMINATE)
        assert not any(a.eligible for a in d.alternatives)
        return
    rail = REG.rails[d.rail]
    chosen = next(a for a in d.alternatives if a.rail == d.rail)
    assert chosen.eligible and rail.status == "ENABLED"
    assert rail.currency in (ccy, "ANY")
    cap, _ = rail.effective_cap()
    assert cap is None or r.amount <= cap
    assert rail.finality.value in {f.value for f in Finality}
    cheaper = [a for a in d.alternatives if a.eligible and D(a.fee) < D(chosen.fee)]
    assert cheaper == []


# R9 the command line --------------------------------------------------------------------------
def test_r9_route_command_prints_the_decision_and_every_alternative(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from permutatio.cli import main

    assert (
        main(["route", "--currency", "USD", "--amount", "25000000", "--value-date", "2027-03-03"])
        == 0
    )
    out = capsys.readouterr().out
    assert "Decision: PASS on CHIPS" in out and "FEDNOW" in out and "scheme cap" in out
    assert "SIMULATOR, NO REAL MONEY, NOT A BANK" in out
