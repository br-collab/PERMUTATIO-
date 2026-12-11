"""ORDER PERMUTATIO-14: the hour-by-hour position carried across a weekend. Must-fail tests,
each paired with the valid case. SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

from permutatio import weekend as W
from permutatio.clock import Clock
from permutatio.rails import RailRegister
from permutatio.sweeps import FundRegister

NY = ZoneInfo("America/New_York")
CASE = W.WeekendCase.load()
SHAPE = W.business_shape()
PLAN = W.plan(CASE, SHAPE)
HYP = replace(CASE, allow_hypothetical=True)
"""The labelled what-if: the on-chain fund's continuous redemption counted (ORDER 14B)."""
PLAN_H = W.plan(HYP, SHAPE)
CLOCK, RAILS, FUNDS = Clock(), RailRegister.load(), FundRegister.load()


def at(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=NY)


def run(case: W.WeekendCase) -> W.WeekendPlan:
    return W.plan(case, SHAPE)


def test_w1_a_token_class_is_not_weekend_money_the_fund_s_settlement_hours_decide() -> None:
    assert FUNDS.funds["SIM-FUND-TGMF"].tokenized_class
    when, _ = W.fund_credit("SIM-FUND-TGMF", at("2027-03-06T10:00"), CASE, CLOCK, FUNDS)
    assert when == at("2027-03-08T18:00")
    when, why = W.fund_credit("SIM-FUND-TOCF", at("2027-03-06T10:00"), CASE, CLOCK, FUNDS)
    assert when == at("2027-03-06T11:00") and "finality" in why
    assert PLAN.locked_until == at("2027-03-08T18:00")


def test_w2_a_redemption_before_friday_s_cut_off_lands_friday_and_after_it_on_monday() -> None:
    before, _ = W.fund_credit("SIM-FUND-TGMF", at("2027-03-05T09:00"), CASE, CLOCK, FUNDS)
    after, _ = W.fund_credit("SIM-FUND-TGMF", at("2027-03-05T17:30"), CASE, CLOCK, FUNDS)
    assert before == at("2027-03-05T18:00") and after == at("2027-03-08T18:00")


def test_w3_a_payment_above_the_instant_cap_waits_for_fedwire_and_is_never_split() -> None:
    big = next(s for s in PLAN.scheduled if s.obligation.id == "SIM-WKD-002")
    assert not big.on_time and big.rail == "FEDWIRE_FUNDS"
    assert big.at == at("2027-03-07T21:00") and "never split" in big.reason
    paid = [h.payments for h in PLAN.hours]
    steps = {b - a for a, b in zip(paid, paid[1:], strict=False) if b != a}
    assert D("12000000.00") in steps
    small = next(s for s in PLAN.scheduled if s.obligation.id == "SIM-WKD-001")
    assert small.on_time and small.rail == "RTP"


def test_w4_fedwire_opens_the_evening_before_a_business_day_and_not_on_a_saturday() -> None:
    assert W.rail_open("FEDWIRE_FUNDS", at("2027-03-07T21:00"), CLOCK, RAILS)[0]
    assert not W.rail_open("FEDWIRE_FUNDS", at("2027-03-07T20:00"), CLOCK, RAILS)[0]
    assert not W.rail_open("FEDWIRE_FUNDS", at("2027-03-05T21:00"), CLOCK, RAILS)[0]
    assert not W.rail_open("FEDWIRE_FUNDS", at("2027-03-05T19:30"), CLOCK, RAILS)[0]
    assert W.rail_open("RTP", at("2027-03-06T03:00"), CLOCK, RAILS)[0]


def test_w5_the_friday_plan_covers_every_hour_and_without_it_the_account_goes_short() -> None:
    assert PLAN.status == "COVERED" and PLAN.lowest_with >= 0
    assert PLAN.lowest_without < 0
    assert all(h.with_plan >= 0 for h in PLAN.hours)
    first = PLAN.instructions[0]
    assert first.action == "REDEEM" and first.fund == "SIM-FUND-TGMF"
    assert first.amount == PLAN.gap and first.lands == at("2027-03-05T18:00")


def test_w6_after_friday_s_cut_off_the_gap_goes_to_the_treasurer_not_to_the_facility() -> None:
    late = run(W.with_plan_at(CASE, at("2027-03-05T18:00")))
    assert late.status == "GAP_UNCOVERED" and late.lowest_with < 0
    assert not any(i.fund == "SIM-FUND-TGMF" for i in late.instructions)
    assert all(i.action in ("REDEEM", "SUBSCRIBE") for i in late.instructions)


def test_w7_a_holiday_monday_keeps_business_day_money_locked_until_tuesday() -> None:
    hol = replace(
        CASE,
        plan_at=at("2027-05-28T09:00"),
        start=at("2027-05-28T09:00"),
        end=at("2027-06-01T18:00"),
        obligations=(
            W.Obligation(
                "SIM-HOL-1",
                "holiday payment",
                D("12000000.00"),
                at("2027-05-30T14:00"),
                ("RTP", "FEDWIRE_FUNDS"),
            ),
        ),
    )
    p = run(hol)
    assert p.locked_until == at("2027-06-01T18:00")
    s = p.scheduled[0]
    assert s.at == at("2027-05-31T21:00") and s.rail == "FEDWIRE_FUNDS"
    assert not W.rail_open("FEDWIRE_FUNDS", at("2027-05-30T21:00"), CLOCK, RAILS)[0]


def test_w8_without_tokenized_consent_the_money_waits_in_the_account() -> None:
    no = replace(HYP, agreement={**CASE.agreement, "tokenized_allowed": False})
    p = run(no)
    assert p.park == "account" and "does not allow tokenized funds" in p.park_why
    assert not any(i.fund == "SIM-FUND-TOCF" for i in p.instructions)
    assert p.status == "COVERED" and p.lowest_with >= 0
    assert p.gap > PLAN_H.gap


def test_w9_every_instruction_is_a_proposal_for_the_treasurer_and_the_plan_is_pure() -> None:
    before = W.WeekendCase.load()
    again = run(before)
    assert all(i.approver == "P-ORV-TREAS" for i in PLAN.instructions)
    assert [(i.at, i.amount) for i in again.instructions] == [
        (i.at, i.amount) for i in PLAN.instructions
    ]
    assert not any(i.action == "FACILITY" for i in PLAN.instructions)


def test_w10_on_chain_redemptions_are_requested_one_finality_lag_ahead() -> None:
    lag = timedelta(hours=CASE.finality_lag_hours)
    onchain = [i for i in PLAN_H.instructions if i.action == "REDEEM" and i.fund == "SIM-FUND-TOCF"]
    assert onchain and all(i.lands == i.at + lag for i in onchain)
    total = sum((i.amount for i in onchain), D(0))
    assert total <= HYP.holdings["SIM-FUND-TOCF"] + PLAN_H.gap


def test_w11_waiting_in_the_on_chain_fund_costs_less_than_in_the_account() -> None:
    c = PLAN_H.costs
    assert D(0) < c["park_in_onchain_fund"] < c["park_in_account"] < c["facility_if_approved"]


def test_w12_business_days_follow_the_hourly_model_and_closed_days_the_allowance() -> None:
    sat = next(h for h in PLAN.hours if h.at == at("2027-03-06T12:00"))
    fri = next(h for h in PLAN.hours if h.at == at("2027-03-05T13:00"))
    assert not sat.business_day and fri.business_day
    assert fri.routine == SHAPE[13]
    assert sat.routine == SHAPE[max(SHAPE)] + CASE.unscheduled_per_closed_day
    assert min(SHAPE) == 9 and max(SHAPE) == 18


def test_c1_the_weekend_command_runs_healthy() -> None:
    from permutatio.cli import run_weekend

    assert run_weekend()["healthy"]


def test_w13_a_fund_missing_from_the_signed_list_is_not_used_even_with_consent() -> None:
    off = replace(HYP, agreement={**CASE.agreement, "eligible_funds": ["SIM-FUND-TGMF"]})
    p = run(off)
    assert p.park == "account" and "fund list" in p.park_why
    assert not any(i.fund == "SIM-FUND-TOCF" for i in p.instructions)


def test_w14_the_on_chain_fund_cannot_cover_an_hour_its_finality_lag_has_not_reached() -> None:
    now = replace(
        CASE,
        unscheduled_per_closed_day=D(0),
        holdings={"SIM-FUND-TGMF": D("20000000.00"), "SIM-FUND-TOCF": D("5000000.00")},
        obligations=(
            W.Obligation(
                "SIM-NOW-1",
                "payment due at once",
                D("2500000.00"),
                at("2027-03-05T09:00"),
                ("RTP",),
            ),
        ),
    )
    p = run(now)
    first = p.hours[0]
    assert first.with_plan < 0, "nothing can land in the plan's first hour"
    assert first.without_plan == HYP.opening - D("2500000.00") - first.routine
    assert p.gap >= -first.without_plan
    assert p.status == "GAP_UNCOVERED"
