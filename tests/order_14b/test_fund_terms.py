"""ORDER PERMUTATIO-14B: fund cash terms come from a prospectus that was read, or they are not
counted. Must-fail tests, each paired with the valid case. SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

from permutatio import intraday
from permutatio import weekend as W
from permutatio.clock import Clock
from permutatio.sweeps import FundRegister

NY = ZoneInfo("America/New_York")
CASE = W.WeekendCase.load()
SHAPE = W.business_shape()
FUNDS = FundRegister.load()


def at(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=NY)


def test_t1_a_hypothetical_fund_is_not_counted_by_default() -> None:
    p = W.plan(CASE, SHAPE)
    assert p.park == "account" and "hypothetical" in p.park_why
    assert not any(i.fund == CASE.weekend_fund for i in p.instructions)
    assert p.status == "COVERED" and p.lowest_with >= 0


def test_t2_the_what_if_counts_it_only_when_asked_and_is_cheaper() -> None:
    h = W.plan(replace(CASE, allow_hypothetical=True), SHAPE)
    p = W.plan(CASE, SHAPE)
    assert h.park == CASE.weekend_fund and h.gap < p.gap
    assert h.costs["park_in_onchain_fund"] < p.costs["park_in_account"]


def test_t3_unsourced_terms_are_treated_like_hypothetical_ones() -> None:
    funds = FUNDS.with_terms(CASE.weekend_fund, terms_basis=None, terms_source=None)
    p = W.plan(CASE, SHAPE, funds=funds)
    assert p.park == "account" and "unsourced" in p.park_why
    missing = FUNDS.with_terms(CASE.weekend_fund, terms_basis="PROSPECTUS", terms_source=" ")
    assert W.plan(CASE, SHAPE, funds=missing).park == "account"
    ok = FUNDS.with_terms(CASE.weekend_fund, terms_basis="PROSPECTUS")
    assert W.plan(CASE, SHAPE, funds=ok).park == CASE.weekend_fund


def test_t4_same_day_proceeds_count_from_the_fedwire_close_not_before() -> None:
    assert CASE.redemption_credit_hour == 18
    when, _ = W.fund_credit(CASE.source_fund, at("2027-03-05T09:00"), CASE, Clock(), FUNDS)
    assert when == at("2027-03-05T18:00")
    assert intraday.REDEMPTION_HOUR == 18
    assert intraday.action_for(17) == "KEEP_OVERNIGHT"
    assert intraday.action_for(18) == "REDEEM_SAME_DAY"


def test_t5_every_fund_the_weekend_uses_says_where_its_terms_come_from() -> None:
    src = FUNDS.funds[CASE.source_fund]
    assert src.terms_basis == "PROSPECTUS"
    assert src.terms_source and "firstamericanfunds.com" in src.terms_source
    wk = FUNDS.funds[CASE.weekend_fund]
    assert wk.terms_basis == "HYPOTHETICAL" and wk.terms_source
    assert "FOBXX" in wk.terms_source and "WTGXX" in wk.terms_source


def test_t6_the_hourly_model_changed_so_its_version_and_fingerprint_changed() -> None:
    import json
    from pathlib import Path

    inv = json.loads(Path("data/model_inventory.json").read_text(encoding="utf-8"))
    rec = next(m for m in inv["models"] if m["id"] == "SIM-MDL-IDY-001")
    assert rec["version"] == "1.1.0"
    assert rec["spec_digest"] == intraday.intraday_digest()
    assert "18:00" in intraday.INTRADAY_SPEC["redemption"]


def test_invalid_dealing_terms_do_not_produce_a_settlement_date() -> None:
    from permutatio.sweeps import dealing_settlement

    fund = FUNDS.funds[CASE.source_fund]
    for invalid in [replace(fund, settlement_days=-1), replace(fund, dealing_window="UNKNOWN")]:
        day, reason = dealing_settlement(invalid, Clock(), at("2027-03-05T09:00"))
        assert day is None and reason
