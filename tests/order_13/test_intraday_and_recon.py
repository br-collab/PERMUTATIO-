"""ORDER PERMUTATIO-13: Orvane's dollar account hour by hour, and reconciliation of every
account, not only Orvane's. Must-fail tests, each paired with the valid case.
SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest

from permutatio import daily, intraday, recon
from permutatio.decisions import DecisionRegister
from permutatio.ledger import EventStore
from permutatio.messages.schema import schema_errors
from permutatio.model_risk import ModelRecord, ModelRisk, UnitState
from permutatio.release import AuthorityError, Directory

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
FRESH: dict[str, datetime | None] = {
    k: NOW - timedelta(hours=1) for k in ("payroll", "tax", "fx_funding", "erp_actuals")
}
IH = intraday.generate()
RUN = intraday.run(IH)
PLAN = intraday.plan(RUN)


def risk() -> ModelRisk:
    store, people = EventStore(), Directory.load()
    return ModelRisk(
        store,
        people,
        ModelRecord.load("SIM-MDL-IDY-001"),
        DecisionRegister(store, people),
        code_digest=intraday.intraday_digest,
        agent="agent.liquidity",
    )


# ---- hour by hour ---------------------------------------------------------------------------


def test_i1_the_hours_add_up_to_the_daily_history_exactly() -> None:
    h = IH.daily
    for i in range(len(h.days)):
        net = sum(IH.payments[i], D(0)) - sum(IH.receipts[i], D(0))
        assert net == h.routine[i]


def test_i2_known_amounts_post_in_full_at_their_hour() -> None:
    extra = (("FX funding SIM-PAY-X", D("1500000.00")), ("payroll SIM-PAY-Y", D("2200000.00")))
    p = intraday.plan(RUN, extra)
    known = {h.hour: h.known for h in p.hours}
    assert known[9] == D("1500000.00") and known[10] == D("2200000.00")
    assert sum(known.values(), D(0)) == D("3700000.00")
    assert intraday._known_hour("tax Q1") == 13


def test_i3_the_hourly_and_daily_models_agree_at_the_close() -> None:
    nd = daily.next_day(RUN.daily_run)
    assert PLAN.opening == nd.upper
    after = [h for h in PLAN.hours if h.hour >= intraday.OPEN_HOURS[-1]]
    assert after and all(h.low == PLAN.opening - nd.upper == 0 for h in after)
    assert PLAN.hours[-1].expected == PLAN.opening - nd.point


def test_i4_the_noon_gap_the_daily_view_cannot_see_is_found_and_sized() -> None:
    assert PLAN.first_negative is not None and PLAN.first_negative < intraday.REDEMPTION_HOUR
    assert PLAN.needed == -PLAN.trough_low > 0 and PLAN.action == "KEEP_OVERNIGHT"
    covered = intraday.plan(RUN, opening=PLAN.opening + PLAN.needed)
    assert covered.action == "NONE" and covered.trough_low == 0
    assert 0 < RUN.overdraft_days <= RUN.days_tested


def test_i5_money_that_lands_after_the_gap_does_not_count() -> None:
    assert intraday.action_for(None) == "NONE"
    assert intraday.action_for(intraday.REDEMPTION_HOUR) == "REDEEM_SAME_DAY"
    assert intraday.action_for(intraday.REDEMPTION_HOUR - 1) == "KEEP_OVERNIGHT"


def test_i6_the_low_path_is_measured_and_the_champion_passed_its_holdout() -> None:
    s = intraday.summary(RUN)
    assert s["days"] >= 200 and D(s["shortfall_rate_all"]) <= D("0.02")
    p = RUN.promotion
    assert p.decision == RUN.in_use == "champion" and len(p.held_out) == 6
    assert p.metric == "MAE" and p.champion_error < p.challenger_error


def test_i7_each_day_is_forecast_only_from_the_days_before_it() -> None:
    pts = RUN.scores["champion"].points
    day = pts[len(pts) // 2].target
    k = IH.daily.days.index(date.fromisoformat(day))
    moved = (sum(IH.receipts[k], D(0)),) + (D(0),) * (len(intraday.OPEN_HOURS) - 1)
    bumped = tuple(r if i != k else moved for i, r in enumerate(IH.receipts))
    changed = intraday.run(replace(IH, receipts=bumped), RUN.daily_run)

    def upto(run: intraday.IntradayRun) -> list[tuple[str, D, D]]:
        return [
            (p.target, p.point, p.hedge) for p in run.scores["champion"].points if p.target <= day
        ]

    assert any(t == day for t, _, _ in upto(RUN))
    assert upto(RUN) == upto(changed), "a day's own hours must not shape its forecast"
    assert RUN.scores["champion"].points != changed.scores["champion"].points


def test_i8_only_an_independent_validator_signs_and_only_an_active_unit_applies() -> None:
    r = risk()
    with pytest.raises(AuthorityError):
        r.validate("bank.quant", r.record.spec_digest, "I built it", NOW)
    st = r.status(RUN.scores[RUN.in_use], FRESH, NOW)
    assert st.state == UnitState.UNVALIDATED
    assert intraday.apply_plan(PLAN, st)[0] == "ADVISE"
    r.validate("bank.mrm", r.record.spec_digest, "Reviewed.", NOW)
    st = r.status(RUN.scores[RUN.in_use], FRESH, NOW)
    what, why = intraday.apply_plan(PLAN, st)
    assert what == "APPLY" and "overnight" in why
    st = r.status(RUN.scores[RUN.in_use], {**FRESH, "payroll": None}, NOW)
    assert st.state == UnitState.STOPPED and intraday.apply_plan(PLAN, st)[0] == "ADVISE"
    calm = intraday.plan(RUN, opening=PLAN.opening + PLAN.needed)
    assert intraday.apply_plan(calm, st)[0] == "NONE"


def test_i9_the_model_record_matches_the_code() -> None:
    inv = json.loads((ROOT / "data/model_inventory.json").read_text(encoding="utf-8"))
    rec = next(m for m in inv["models"] if m["id"] == "SIM-MDL-IDY-001")
    assert rec["spec_digest"] == intraday.intraday_digest()
    assert rec["developer"] == "P-BANK-QUANT" and rec["validators"] == ["P-BANK-MRM"]


# ---- every account ------------------------------------------------------------------------

RESULTS = recon.reconcile_all()


def test_a1_every_account_is_reconciled_and_finds_exactly_its_planted_breaks() -> None:
    assert len(RESULTS) == len(recon.ACCOUNTS) >= 9
    assert {r.account.account for r in RESULTS} >= {
        "SIM-DDA-ORVANE-US-USD",
        "SIM-DDA-ORVANE-UK-GBP",
        "SIM-DDA-ORVANE-DE-EUR",
        "SIM-DDA-BRIGHTWELL-USD",
        "SIM-DDA-QUILLFERN-USD",
        "SIM-CB-NA-USD",
        "SIM-NOS-EUR",
    }
    for r in RESULTS:
        found = {b.kind.value for b in r.noon.breaks + r.eod.breaks}
        assert found == set(r.account.breaks), r.account.account
        if not r.account.breaks:
            assert r.eod.match_rate == 1


def test_a2_each_statement_is_valid_and_in_the_account_currency() -> None:
    for n, r in enumerate(RESULTS):
        assert r.schema_valid and r.day.currency == r.account.currency
        stmt = recon.statement(
            r.day.account, r.day.day, D("1000.00"), r.day.eod, f"SIM-STMT-T{n}", r.account.currency
        )
        assert stmt.currency.value == r.account.currency
        assert schema_errors(stmt.render()) == []


def test_a3_each_break_goes_to_that_account_s_owner() -> None:
    for r in RESULTS:
        assert all(b.owner == r.account.owner for b in r.noon.breaks + r.eod.breaks)
    bank = {r.account.owner for r in RESULTS if r.account.side == "BANK"}
    client = {r.account.owner for r in RESULTS if r.account.side == "CLIENT"}
    assert bank == {"P-ALICE"} and "P-ALICE" not in client
    assert {"P-ORV-OPS", "P-BW-AP", "P-QF-OFFICER"} <= client


def test_a4_an_unknown_break_kind_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown break"):
        recon.synthetic_day(breaks=("ROUNDING",))


def test_a5_the_overall_rate_is_matched_items_over_all_items() -> None:
    items = sum(r.eod.items for r in RESULTS)
    matched = sum(2 * len(r.eod.matched) for r in RESULTS)
    assert recon.overall_rate(RESULTS) == (D(matched) / items).quantize(D("0.0001"))
    assert D("0.98") < recon.overall_rate(RESULTS) < 1


def test_a6_the_orvane_dollar_day_is_unchanged_by_the_generalization() -> None:
    noon, eod = recon.run_day(recon.synthetic_day())
    assert eod.match_rate == D("0.9750") and len(eod.matched) == 117
    assert RESULTS[0].eod.match_rate == eod.match_rate
    assert recon.synthetic_day().day == date(2027, 3, 2)


def test_c1_both_commands_run_healthy() -> None:
    from permutatio.cli import run_intraday, run_recon

    assert run_intraday()["healthy"] and run_recon()["healthy"]
