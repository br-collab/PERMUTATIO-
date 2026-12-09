"""ORDER PERMUTATIO-10: forecasting, intervals, model risk and the payroll chain for FX.

Must-fail tests, each paired with the valid case. Order 8's controls are not changed; these
tests check that the forecast feeds them and that they still apply.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from permutatio.clock import Clock
from permutatio.decisions import DecisionRegister
from permutatio.forecast import (
    BacktestPoint,
    History,
    PayrollRegister,
    UnitScore,
    choose,
    interval_ratios,
    min_errors_for_interval,
    model_digest,
    month_add,
    run_series,
    top_drivers,
)
from permutatio.fx import FxBook, FxDesk, FxError, Kind, exposures, target
from permutatio.fx_forecast import ForecastRun, apply, build_run, what_if_holiday, what_if_scale
from permutatio.fx_history import generate
from permutatio.ledger import EventStore
from permutatio.model_risk import ModelRecord, ModelRisk, ModelRiskError, UnitState
from permutatio.payroll_chain import Funding, payroll_chain
from permutatio.rails import Disposition
from permutatio.release import AuthorityError, Directory
from permutatio.sweeps import FundRegister, SweepAgreement

ROOT = Path(__file__).resolve().parents[2]

NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
BOOK = FxBook.load()
HISTORY = History.load()
PAYROLL = PayrollRegister.load()
H48 = History.from_doc(generate(48)[0])
MODEL = "SIM-MDL-FXF-001"
MID = {1: D("0.65"), 2: D("0.65"), 3: D("0.65"), 4: D("0.425"), 5: D("0.425"), 6: D("0.425")}
APR_PAY = "SIM-PAY-US-GBP-PAY-202704"
MAR_PAY = "SIM-PAY-US-GBP-PAY-202703"


def mid(m: int) -> D:
    return MID.get(m, D("0.20"))


@dataclass
class World:
    store: EventStore
    directory: Directory
    decisions: DecisionRegister
    risk: ModelRisk
    run: ForecastRun
    desk: FxDesk


def world(history: History = HISTORY, payroll: PayrollRegister | None = PAYROLL,
          validate: bool = True, now: datetime = NOW,
          record: ModelRecord | None = None) -> World:  # fmt: skip
    store, directory = EventStore(), Directory.load()
    reg = DecisionRegister(store, directory)
    risk = ModelRisk(store, directory, record or ModelRecord.load(MODEL), reg)
    if validate:
        risk.validate("orvane.mrm", risk.record.spec_digest, "Backtests and limits reviewed.", now)
    run = build_run(BOOK, history, payroll, risk, now)
    return World(store, directory, reg, risk, run, FxDesk(store, directory, apply(BOOK, run)))


def funding(cash: str = "2500000") -> Funding:
    a = SweepAgreement(
        "SIM-SWP-ORVANE-US", "v1", "SIM-CLI-ORVANE-US", "LMNC", "SIM-DDA-ORVANE-US-USD", "TB-NA",
        "USD", D("2000000"), ("SIM-FUND-TGMF",), D("50000000"), "orvane.moreau", "bank.coverage",
    )  # fmt: skip
    return Funding(a, FundRegister.load(), D(cash), {"SIM-FUND-TGMF": D("20000000")}, Clock())


def row(**kw: Any) -> dict[str, Any]:
    base = {"entity": "SIM-CLI-ORVANE-US", "currency": "EUR", "month": "2027-04",
            "amount": "6000000.00", "item": "Euro sales (forecast)", "basis": "MODEL",
            "low": "5400000.00", "high": "6500000.00", "level": "0.90", "model": MODEL,
            "model_version": "SIM-MDL-FXF-001 v1.2.1", "model_in_use": "champion",
            "unit": "US-EUR:h3", "unit_status": "ACTIVE", "unit_reason": "validated",
            "forecast_as_of": NOW.isoformat()}  # fmt: skip
    return {**base, **kw}


def exp_for(r: dict[str, Any]) -> Any:
    book = replace(BOOK, forecasts=(r,), history=())
    eid = f"FC:{r['entity']}:{r['currency']}:{r['month']}"
    return book, next(e for e in exposures(book) if e.exposure_id == eid)


# ---- gap 1: a forecasting engine on enough history -----------------------------------------------


def test_f1_history_is_36_months_per_series_with_business_days_and_is_reproducible() -> None:
    for s in HISTORY.series:
        assert len(s.actuals) == 36, s.key
        for m in s.months:
            assert HISTORY.business_days[s.calendar][m] > 0
    hist, pay = generate(36)
    on_disk = json.loads((ROOT / "data" / "fx_history_orvane.json").read_text())
    assert hist == on_disk, "the data file is exactly what the seeded generator writes"
    assert pay == json.loads((ROOT / "data" / "payroll_orvane.json").read_text())


def test_f2_a_backtest_forecast_uses_only_what_was_known_at_its_deadline() -> None:
    s = HISTORY.series[0]
    days = HISTORY.business_days[s.calendar]
    before = run_series(s, days, mid).scores[("champion", 3)].points
    shocked = replace(s, actuals=(*s.actuals[:-1], s.actuals[-1] * 5))
    after = run_series(shocked, days, mid).scores[("champion", 3)].points
    assert before[:-1] == after[:-1], "changing the last month leaves every earlier test alone"
    assert before[-1] != after[-1]


def test_f3_the_champion_learns_named_drivers_an_extra_holiday_lowers_sales() -> None:
    w = world()
    base = next(f for f in w.run.forecasts if f.series == "US-EUR" and f.month == "2027-05")
    held = what_if_holiday(BOOK, HISTORY, PAYROLL, w.risk, NOW, "US-EUR", "2027-05")
    f = next(x for x in held.forecasts if x.series == "US-EUR" and x.month == "2027-05")
    assert f.point < base.point


# ---- gap 2: every forecast carries an interval, and the interval sizes the hedge ---------------


def test_f4_no_interval_until_enough_errors_exist() -> None:
    assert min_errors_for_interval() == 19
    assert interval_ratios([D("0.01")] * 18) is None
    assert interval_ratios([D(i) / 100 for i in range(19)]) == (D("0"), D("0.18"))
    for f in world().run.forecasts:
        assert (f.low is None) == (f.errors_behind_interval < 19), f


def test_f5_an_active_forecast_hedges_no_more_than_its_interval_low_end() -> None:
    book, e = exp_for(row(low="5400000.00"))
    band, ratio, below = target(book, e)
    assert ratio == D("0.65") and below is None, "a narrow interval allows the band middle"
    book, e = exp_for(row(low="3300000.00"))
    band, ratio, below = target(book, e)
    assert ratio == D("0.55") and below is None, "a wider interval lowers the ratio on its own"
    book, e = exp_for(row(low="2400000.00"))
    band, ratio, below = target(book, e)
    assert ratio == D("0.40") and below and "low end" in below
    assert band is not None and ratio < band.min


def test_f6_below_the_band_the_treasurers_written_exception_is_still_required() -> None:
    book, e = exp_for(row(low="2400000.00"))
    desk = FxDesk(EventStore(), Directory.load(), book)
    p = next(p for p in desk.propose_all("agent.fx") if p.exposure_id == e.exposure_id)
    with pytest.raises(FxError, match="written exception"):
        desk.approve("orvane.moreau", p.proposal_id, p.digest())
    desk.approve("orvane.moreau", p.proposal_id, p.digest(), "Interval wide after a lost order")


def test_f7_an_active_unit_without_an_interval_falls_back_to_the_cap() -> None:
    book, e = exp_for(row(low=None, high=None))
    _, ratio, _ = target(book, e)
    assert ratio == BOOK.policy.unreliable_forecast_max_ratio


# ---- gap 3: accuracy per horizon, on the side that hurts -----------------------------------------


def test_f8_each_horizon_is_backtested_separately_and_forecasts_map_to_one() -> None:
    w = world()
    sr = w.run.series["US-EUR"]
    samples = [sr.scores[("champion", h)].sample for h in (1, 3, 6, 12)]
    assert samples == sorted(samples, reverse=True) and len(set(samples)) == 4
    by = {f.months_out: f.horizon for f in sr.forecasts}
    assert (by[1], by[2], by[3], by[5], by[6], by[11]) == (3, 3, 6, 6, 12, 12)


def test_f9_only_an_over_hedge_counts_as_a_shortfall() -> None:
    over = BacktestPoint("2026-01", "2026-04", 3, D("100"), D("50"), D("65"), None, None)
    under = BacktestPoint("2026-01", "2026-04", 3, D("100"), D("150"), D("65"), None, None)
    assert over.shortfall and not under.shortfall


def test_f10_coverage_is_diagnostic_only_and_never_passes_or_fails_a_unit() -> None:
    pts = tuple(BacktestPoint("o", "t", 1, D("100"), D("130"), D("65"), D("95"), D("105"))
                for _ in range(40))  # fmt: skip
    score = UnitScore("US-EUR", 1, "champion", pts, payroll_series=False)
    assert score.coverage == 0 and score.shortfalls == 0
    w = world()
    st = w.risk.status(score, {"erp_actuals": NOW - timedelta(hours=1)}, NOW)
    assert st.state is UnitState.ACTIVE


def test_f11_each_backtest_interval_uses_only_errors_known_at_that_deadline() -> None:
    s = HISTORY.series[0]
    pts = run_series(s, HISTORY.business_days[s.calendar], mid).scores[("champion", 3)].points
    assert pts[0].low is None, "the first deadlines had no errors to build an interval from"
    for i, p in enumerate(pts):
        known = sum(1 for q in pts[:i] if q.target <= p.origin)
        assert (p.low is not None) == (known >= 19), (p.origin, known)


# ---- gap 4: payroll is an FX exposure ------------------------------------------------------------


def test_f12_an_approved_payroll_run_is_hedged_at_the_top_of_the_band_to_its_cut_off() -> None:
    w = world()
    props = {p.exposure_id: p for p in w.desk.propose_all("agent.fx")}
    p = props["FC:SIM-CLI-ORVANE-US:GBP:2027-04"]
    assert p.forecast_basis == "PAYROLL_REGISTER" and p.target_ratio == D("0.80")
    assert p.value_date.isoformat() == "2027-04-22", "the forward settles by the funding cut-off"
    later = props["FC:SIM-CLI-ORVANE-US:GBP:2027-06"]
    assert later.forecast_basis == "MODEL", "months after the register are forecast"


def test_f13_a_payroll_month_in_the_register_is_never_also_forecast() -> None:
    w = world()
    rows = [r for r in w.desk.book.forecasts if r["entity"] == "SIM-CLI-ORVANE-US"
            and r["currency"] == "GBP" and r["month"] == "2027-04"]  # fmt: skip
    assert len(rows) == 1 and rows[0]["basis"] == "PAYROLL_REGISTER"


# ---- gap 5: one chain from payroll date to funding -----------------------------------------------


def test_f14_the_chain_runs_from_payroll_file_to_funding_before_the_cut_off() -> None:
    w = world()
    w.desk.propose_all("agent.fx")
    march = payroll_chain(w.desk, w.run, MAR_PAY, funding(), NOW, w.decisions)
    assert march.status == "PASS" and [s.name for s in march.steps][-1] == "Funding"
    april = payroll_chain(w.desk, w.run, APR_PAY, funding(), NOW, w.decisions)
    assert april.status == "HOLD"
    assert next(s for s in april.steps if s.name == "Hedge").status == "HOLD"
    eid = "FC:SIM-CLI-ORVANE-US:GBP:2027-04"
    pid = next(e.payload["proposal_id"] for e in w.store.events("FX_PROPOSAL")
               if f'"exposure_id":"{eid}"' in e.payload["canonical"])  # fmt: skip
    p = w.desk.proposal(pid)
    w.desk.approve("orvane.moreau", p.proposal_id, p.digest())
    w.desk.designate("orvane.controller", p.proposal_id, p.digest(), NOW)
    t = w.desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW)
    assert t.disposition is Disposition.PASS
    trade = w.desk.trades()[-1]
    theirs = {k: trade[k] for k in ("counterparty", "direction", "currency", "notional", "rate",
                                    "value_date")}  # fmt: skip
    w.desk.confirm("orvane.ops", t.trade_id or "", theirs, NOW)
    done = payroll_chain(w.desk, w.run, APR_PAY, funding(), NOW, w.decisions)
    assert done.status == "PASS", [(s.name, s.detail) for s in done.steps]


def test_f15_a_missing_payroll_file_stops_the_whole_chain_and_the_payroll_model() -> None:
    w = world(payroll=None)
    res = payroll_chain(w.desk, w.run, APR_PAY, funding(), NOW, w.decisions)
    assert res.status == "STOP" and len(res.steps) == 1, "nothing downstream is built"
    assert res.decision and w.decisions.record(res.decision).owner == "P-ORV-TREAS"
    pay_units = [v for k, v in w.run.status.items() if "PAY" in k]
    assert pay_units and all(u.state is UnitState.STOPPED for u in pay_units)
    assert not [r for r in w.desk.book.forecasts if r.get("basis") == "PAYROLL_REGISTER"]


def test_f16_a_stale_register_or_a_passed_cut_off_stops_the_chain() -> None:
    stale = replace(PAYROLL, as_of=NOW - timedelta(hours=30)) if PAYROLL else None
    w = world(payroll=stale)
    assert payroll_chain(w.desk, w.run, APR_PAY, funding(), NOW).status == "STOP"
    assert not [r for r in w.desk.book.forecasts if r.get("basis") == "PAYROLL_REGISTER"]
    late = datetime(2027, 3, 24, 13, 0, tzinfo=UTC)
    fresh = replace(PAYROLL, as_of=late - timedelta(hours=1)) if PAYROLL else None
    w2 = world(payroll=fresh, now=late)
    res = payroll_chain(w2.desk, w2.run, MAR_PAY, funding(), late)
    assert res.status == "STOP" and res.steps[-1].name == "Cut-off"


def test_f17_funding_in_a_currency_with_no_sweep_is_held_for_operations() -> None:
    w = world()
    res = payroll_chain(w.desk, w.run, "SIM-PAY-UK-USD-PAY-202703", funding(), NOW)
    assert res.steps[-1].name == "Funding" and res.steps[-1].status == "HOLD"
    assert "no sweep agreement in GBP" in res.steps[-1].detail


# ---- gap 6: model risk ---------------------------------------------------------------------------


def test_f18_an_unvalidated_model_sizes_nothing_and_every_model_hedge_is_capped() -> None:
    w = world(validate=False)
    assert {u.state for u in w.run.status.values()} == {UnitState.UNVALIDATED}
    cap = BOOK.policy.unreliable_forecast_max_ratio
    for p in w.desk.propose_all("agent.fx"):
        if p.forecast_basis == "MODEL":
            assert p.target_ratio <= cap


def test_f19_only_an_independent_person_validates_the_exact_version() -> None:
    w = world(validate=False)
    digest = w.risk.record.spec_digest
    with pytest.raises(AuthorityError, match="builder"):
        w.risk.validate("orvane.analyst", digest, "I built it and it is fine", NOW)
    with pytest.raises(AuthorityError, match="agent"):
        w.risk.validate("agent.fx", digest, "looks good", NOW)
    with pytest.raises(AuthorityError, match="not a validator"):
        w.risk.validate("orvane.moreau", digest, "looks good", NOW)
    with pytest.raises(ModelRiskError, match="different version"):
        w.risk.validate("orvane.mrm", "sha256:0000", "reviewed", NOW)
    with pytest.raises(ModelRiskError, match="written findings"):
        w.risk.validate("orvane.mrm", digest, " ", NOW)
    w.risk.validate("orvane.mrm", digest, "Backtests reviewed; limits accepted.", NOW)
    assert w.risk.validated()


def test_f20_a_model_that_changed_since_validation_is_unvalidated_again() -> None:
    rec = replace(ModelRecord.load(MODEL), spec_digest="sha256:feedfacecafebeef")
    w = world(record=rec, validate=True)
    assert rec.spec_digest != model_digest(), "the record was signed, but not for this code"
    assert not w.risk.validated()
    assert all(u.state is UnitState.UNVALIDATED and "model in code" in u.reason
               for u in w.run.status.values())  # fmt: skip


def test_f21_below_the_minimum_sample_the_model_is_advisory_and_hedges_stay_capped() -> None:
    w = world()
    states = {u.state for u in w.run.status.values()}
    assert states == {UnitState.ADVISORY}, "36 months gives at most 24 deadlines per horizon"
    assert all(u.sample < 30 for u in w.run.status.values())


def test_f22_a_breach_stops_the_unit_sends_it_to_a_person_and_the_stop_sticks() -> None:
    w = world(history=H48)
    assert w.run.status["US-EUR:h3"].state is UnitState.ACTIVE
    de = w.run.status["DE-USD:h1"]
    assert de.state is UnitState.STOPPED and de.shortfall_rate > D("0.02")
    assert w.risk.raised and all(w.decisions.record(d).owner == "P-ORV-TREAS"
                                 for d in w.risk.raised)  # fmt: skip
    later = NOW.replace(year=2031)
    pts = tuple(
        BacktestPoint(
            month_add("2027-04", i),
            month_add("2027-05", i),
            1,
            D("100"),
            D("100"),
            D("65"),
            None,
            None,
        )
        for i in range(40)
    )
    clean = UnitScore("DE-USD", 1, "champion", pts, model_digest(), payroll_series=False)
    srcs = {"erp_actuals": later}
    assert w.risk.status(clean, srcs, later).state is UnitState.STOPPED
    for evidence in (
        replace(clean, points=pts[:19]),
        replace(clean, points=pts[:10] + pts[11:23]),
        replace(
            clean,
            points=tuple(
                replace(p, origin=month_add("2021-01", i), target=month_add("2021-02", i))
                for i, p in enumerate(pts)
            ),
        ),
        replace(clean, points=(pts[0],) * 40),
        replace(clean, series="US-EUR"),
        replace(clean, spec_digest="old"),
        replace(clean, points=pts[:20] + (replace(pts[19], actual=D("1")),)),
    ):
        with pytest.raises(ModelRiskError, match="needs 20"):
            w.risk.reinstate("orvane.mrm", "DE-USD:h1", evidence, later)
    for at in (NOW, NOW.replace(year=2028)):
        with pytest.raises(ModelRiskError, match="needs 20"):
            w.risk.reinstate("orvane.mrm", "DE-USD:h1", clean, at)
    with pytest.raises(AuthorityError, match="builder"):
        w.risk.reinstate("orvane.analyst", "DE-USD:h1", clean, later)
    w.risk.reinstate("orvane.mrm", "DE-USD:h1", clean, later)
    assert w.risk.status(clean, srcs, later).state is UnitState.ACTIVE


def test_f23_a_stopped_unit_falls_back_to_the_capped_unreliable_mode() -> None:
    w = world(history=H48)
    cap = BOOK.policy.unreliable_forecast_max_ratio
    de = [p for p in w.desk.propose_all("agent.fx")
          if p.exposure_id == "FC:SIM-CLI-ORVANE-DE:USD:2027-04"]  # fmt: skip
    assert de and de[0].target_ratio == cap
    us = next(e for e in exposures(w.desk.book)
              if e.exposure_id == "FC:SIM-CLI-ORVANE-US:EUR:2027-04")  # fmt: skip
    assert target(w.desk.book, us)[1] > cap, "an active unit sizes from its interval"


def test_f24_every_proposal_records_the_model_and_policy_versions_it_was_decided_under() -> None:
    w = world()
    props = w.desk.propose_all("agent.fx")
    model = [p for p in props if p.forecast_basis == "MODEL"]
    assert model and all(p.model_version.startswith("SIM-MDL-FXF-001 v1.2.1") for p in model)
    assert all(p.policy_version == "SIM-FXP-ORVANE v2" for p in props)
    p = model[0]
    changed = replace(p, model_version="SIM-MDL-FXF-001 v9")
    assert changed.digest() != p.digest(), "an approval binds to the model version too"


def test_f25_the_champion_is_used_only_where_it_beats_the_simple_baseline() -> None:
    def score(model: str, err: str, shortfalls: int) -> UnitScore:
        pts = [BacktestPoint("o", "t", 3, D("100"), D("100") + D(err), D("65"), None, None)
               for _ in range(30)]  # fmt: skip
        for i in range(shortfalls):
            pts[i] = BacktestPoint("o", "t", 3, D("100"), D("10"), D("65"), None, None)
        return UnitScore("S", 3, model, tuple(pts))

    assert choose(score("champion", "2", 0), score("challenger", "5", 0)) == "champion"
    assert choose(score("champion", "6", 0), score("challenger", "5", 0)) == "challenger"
    assert choose(score("champion", "2", 2), score("challenger", "5", 1)) == "challenger"
    assert world().run.series["JP-USD"].in_use[6] == "challenger"


# ---- gap 7: drivers and what-if ------------------------------------------------------------------


def test_f26_drivers_explain_the_champion_forecast_and_the_top_three_are_named() -> None:
    w = world()
    f = next(x for x in w.run.forecasts if x.series == "US-EUR" and x.model == "champion")
    total = sum((v for _, v in f.drivers), D(0))
    assert abs(total - abs(f.point)) <= 1000, "level plus contributions is the forecast"
    top = top_drivers(f)
    assert len(top) == 3 and "level" not in {n for n, _ in top}


def test_f27_a_what_if_revision_moves_the_forecast_and_its_interval() -> None:
    w = world()
    base = next(f for f in w.run.forecasts if f.series == "US-EUR" and f.month == "2027-04")
    low = what_if_scale(BOOK, HISTORY, PAYROLL, w.risk, NOW, "US-EUR", D("0.85"))
    f = next(x for x in low.forecasts if x.series == "US-EUR" and x.month == "2027-04")
    assert f.point < base.point and f.low is not None and base.low is not None
    assert f.low < base.low


# ---- gap 8: data freshness -----------------------------------------------------------------------


def test_f28_a_stale_erp_extract_holds_every_model_forecast() -> None:
    old = replace(HISTORY, sources={"erp_actuals": {"as_of": "2027-03-01T06:00:00+00:00",
                                                     "through": "2027-02"}})  # fmt: skip
    w = world(history=old)
    flows = [u for k, u in w.run.status.items() if "PAY" not in k]
    assert flows and all(u.state is UnitState.HELD for u in flows)
    props = w.desk.propose_all("agent.fx")
    assert not [p for p in props if p.forecast_basis == "MODEL" and "PAY" not in p.exposure_id
                and p.kind is Kind.FORECAST and p.exposure_id.split(":")[2] in ("EUR",)
                and p.entity == "SIM-CLI-ORVANE-US"]  # fmt: skip
    assert [p for p in props if p.kind is Kind.BALANCE_SHEET], "booked balances still hedge"
    rep = w.desk.report(BOOK.market)
    assert any(r["status"] == "HELD" for r in rep["exposures"])


def test_f29_a_proposal_on_an_old_forecast_holds_at_the_trade() -> None:
    w = world()
    p = next(p for p in w.desk.propose_all("agent.fx") if p.forecast_basis == "PAYROLL_REGISTER")
    w.desk.approve("orvane.moreau", p.proposal_id, p.digest())
    w.desk.designate("orvane.controller", p.proposal_id, p.digest(), NOW)
    later = NOW + timedelta(hours=26)
    r = w.desk.execute("orvane.trader", p.proposal_id, BOOK.market.moved({}, 26 * 60), later)
    assert r.disposition is Disposition.HOLD and r.code == "FORECAST"
    ok = w.desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW)
    assert ok.disposition is Disposition.PASS


# ---- order 8 still governs, and the batch survives -----------------------------------------------


def test_f30_order_8_controls_apply_unchanged_to_forecast_sized_proposals() -> None:
    w = world()
    p = next(p for p in w.desk.propose_all("agent.fx") if p.forecast_basis == "PAYROLL_REGISTER")
    assert w.desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW).code == "AUTH"
    w.desk.approve("orvane.moreau", p.proposal_id, p.digest())
    assert w.desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW).code == "DESIGNATE"
    w.desk.designate("orvane.controller", p.proposal_id, p.digest(), NOW)
    assert w.desk.execute("orvane.moreau", p.proposal_id, BOOK.market, NOW).code in {"AUTH", "SOD"}
    with pytest.raises(AuthorityError):
        w.desk.approve("agent.fx", p.proposal_id, p.digest())


def test_f31_an_exposure_with_no_counterparty_room_is_held_not_the_whole_batch() -> None:
    tight = {k: replace(v, limit_usd=D("1000000")) for k, v in BOOK.counterparties.items()}
    w = world()
    w.desk.book = replace(w.desk.book, counterparties=tight)
    props = w.desk.propose_all("agent.fx")
    held = w.store.events("FX_PROPOSAL_HELD")
    assert held and props, "some proposals fit; the rest are held for a person"
    assert {h.payload["exposure_id"] for h in held}.isdisjoint({p.exposure_id for p in props})
    assert w.desk.report(BOOK.market)["held"]


def test_f32_the_narrated_fx_forecast_runs_healthy(capsys: pytest.CaptureFixture[str]) -> None:
    from permutatio.cli import run_fx_forecast

    assert run_fx_forecast()["healthy"] is True
    out = capsys.readouterr().out
    assert "SIMULATOR, NO REAL MONEY" in out
