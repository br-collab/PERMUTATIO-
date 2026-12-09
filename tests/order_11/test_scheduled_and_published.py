"""ORDER PERMUTATIO-11: scheduled amounts apart, two interval methods, stress months scored
apart, accuracy published, the cash an interval releases, and sterling payroll funded.

Grounded in the Amtrak and J.P. Morgan Cash Flow Intelligence case studies (the order's
section 1). Must-fail tests, each paired with the valid case.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from permutatio.forecast import (
    BacktestPoint,
    History,
    PayrollRegister,
    QuantileBand,
    UnitScore,
    is_stress,
    model_digest,
)
from permutatio.fx import FxBook, FxDesk
from permutatio.fx_forecast import ForecastRun, apply, build_run, publication, reserves
from permutatio.ledger import EventStore
from permutatio.model_risk import ModelRecord, ModelRisk, ModelRiskError, UnitState
from permutatio.payroll_chain import orvane_fundings, payroll_chain
from permutatio.release import Directory

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
BOOK = FxBook.load()
HISTORY = History.load()
PAYROLL = PayrollRegister.load()
MODEL = "SIM-MDL-FXF-001"
FRESH = {"erp_actuals": NOW - timedelta(hours=1), "payroll_register": NOW}


def risk() -> ModelRisk:
    r = ModelRisk(EventStore(), Directory.load(), ModelRecord.load(MODEL))
    r.validate("orvane.mrm", r.record.spec_digest, "Reviewed.", NOW)
    return r


def run_now(payroll: PayrollRegister | None = PAYROLL) -> tuple[ModelRisk, ForecastRun]:
    r = risk()
    return r, build_run(BOOK, HISTORY, payroll, r, NOW)


def series(key: str) -> Any:
    return next(s for s in HISTORY.series if s.key == key)


# ---- the Amtrak lesson: scheduled amounts apart from the routine flow ----------------------


def test_s1_known_amounts_are_recorded_for_past_and_coming_months() -> None:
    eur = series("US-EUR")
    months = {m for m, _, _ in eur.scheduled}
    assert {"2026-02", "2026-06", "2026-10", "2027-06", "2027-10"} <= months
    assert all("SIM-CTR-ORV-001" in item for _, _, item in eur.scheduled)
    pay = series("US-GBP-PAY")
    assert {m for m, _, _ in pay.scheduled} >= {"2025-12", "2026-12", "2027-12"}


def test_s2_the_models_learn_the_routine_flow_with_the_installments_taken_out() -> None:
    eur = series("US-EUR")
    routine = eur.routine()
    assert not routine.scheduled
    spiky = max(abs(a) for a in eur.actuals) / min(abs(a) for a in eur.actuals)
    calm = max(abs(a) for a in routine.actuals) / min(abs(a) for a in routine.actuals)
    assert spiky - calm > D("0.3"), (spiky, calm)
    for m, a, r in zip(eur.months, eur.actuals, routine.actuals, strict=True):
        assert abs(a) - abs(r) == eur.known(m)


def test_s3_separating_them_is_measured_not_asserted() -> None:
    _, run = run_now()
    sep = publication(run)["separation"]
    assert {x["series"] for x in sep} == {"US-EUR", "US-GBP-PAY"}
    for x in sep:
        assert D(x["mape_separated"]) < D(x["mape_blended"]), x
    eur3 = next(x for x in sep if x["series"] == "US-EUR" and x["horizon"] == 3)
    assert D(eur3["mape_blended"]) > 5 * D(eur3["mape_separated"])


def test_s4_a_known_amount_is_added_back_with_no_forecast_error() -> None:
    _, run = run_now()
    f = next(x for x in run.forecasts if x.series == "US-EUR" and x.month == "2027-06")
    assert f.scheduled == D("3000000.00")
    assert ("scheduled", D("3000000.00")) in f.drivers
    assert f.low is not None and f.high is not None
    assert abs(f.low) >= f.scheduled and abs(f.high) > abs(f.point) > f.scheduled
    plain = next(x for x in run.forecasts if x.series == "US-EUR" and x.month == "2027-05")
    assert plain.scheduled == 0 and not [d for d in plain.drivers if d[0] == "scheduled"]
    assert abs(f.point) > abs(plain.point) + D("2000000"), "June carries the installment"
    assert sum((v for _, v in f.drivers), D(0)) == pytest.approx(abs(f.point), abs=D("1000"))


# ---- a second interval method, and the hedge takes the conservative one --------------------


def test_s5_the_hedge_uses_the_more_conservative_low_end_of_two_methods() -> None:
    _, run = run_now()
    seen = 0
    for f in run.forecasts:
        if f.low is None or f.conformal is None or f.quantile is None:
            continue
        seen += 1
        assert abs(f.low) == min(f.conformal[0], f.quantile[0]), f
        assert abs(f.high or 0) == max(f.conformal[1], f.quantile[1]), f
    assert seen > 20


def test_s6_quantile_regression_brackets_most_of_its_own_history() -> None:
    s = series("CH-EUR").routine()
    days = HISTORY.business_days[s.calendar]
    q = QuantileBand.fit(s, len(s.months) - 1, days)
    inside = 0
    for m, a in zip(s.months, s.actuals, strict=True):
        lo, hi = q.predict(m)
        assert lo <= hi
        inside += lo <= float(abs(a)) <= hi
    assert 0.75 <= inside / len(s.months) <= 1.0


# ---- stress months scored apart (rule B16) -------------------------------------------------


def _pt(stress: bool, short: bool) -> BacktestPoint:
    actual = D("40") if short else D("100")
    return BacktestPoint("o", "t", 1, D("100"), actual, D("65"), None, None, D(0), stress)


def test_s7_stress_months_are_quarter_ends_december_and_short_months() -> None:
    days = HISTORY.business_days["USD_FED"]
    assert is_stress("2026-03", days) and is_stress("2026-12", days)
    assert not is_stress("2026-04", days)
    assert is_stress("2027-01", days), "19 business days"


def test_s8_a_breach_under_stress_alone_stops_the_unit() -> None:
    pts = [_pt(False, False)] * 48 + [_pt(True, False)] * 11 + [_pt(True, True)]
    score = UnitScore("US-EUR", 1, "champion", tuple(pts))
    assert score.shortfall_rate(60) <= D("0.02") < score.stress_rate()
    r = risk()
    st = r.status(score, FRESH, NOW)
    assert st.state is UnitState.STOPPED and "stress" in st.reason
    few = UnitScore("UK-EUR", 1, "champion", tuple([_pt(False, False)] * 52 + [_pt(True, False)] * 8
                                                   + [_pt(True, True)]))  # fmt: skip
    assert r.status(few, FRESH, NOW).state is UnitState.ACTIVE, "below the stress minimum sample"


# ---- accuracy published ---------------------------------------------------------------------


def test_s9_every_unit_publishes_its_measured_accuracy() -> None:
    _, run = run_now()
    pub = publication(run)
    assert len(pub["units"]) == 4 * len(HISTORY.series)
    for u in pub["units"]:
        assert u["deadlines"] > 0 and "coverage" in u and u["state"]
        assert D(u["over_hedge_rate"]) >= 0 and D(u["mape"]) >= 0
    assert pub["model"].startswith("SIM-MDL-FXF-001 v1.2.1")


# ---- the cash an interval releases, and where a rule of thumb holds too little --------------


def test_s10_buffers_from_the_range_release_cash_and_expose_a_rule_that_is_too_low() -> None:
    _, run = run_now()
    rows = reserves(run, BOOK.policy.naive_buffer_ratio)
    known = [r for r in rows if r["basis"] == "payroll register"]
    assert known and all(r["interval_buffer"] == "0" and r["state"] == "KNOWN" for r in known)
    assert any(D(r["naive_short"]) > 0 for r in rows if r["series"] == "DE-USD")
    assert any(D(r["released"]) > 0 for r in rows if r["series"] == "CH-EUR")
    for r in rows:
        if r["state"] not in ("ACTIVE", "KNOWN"):
            assert r["may_release"] is False


# ---- sterling payroll funded through a sterling sweep -----------------------------------------


def test_s11_the_uk_dollar_payroll_is_funded_from_the_sterling_sweep() -> None:
    r, run = run_now()
    desk = FxDesk(r.store, r.directory, apply(BOOK, run))
    desk.propose_all("agent.fx")
    rid = "SIM-PAY-UK-USD-PAY-202703"
    ok = payroll_chain(desk, run, rid, orvane_fundings(), NOW)
    assert ok.status == "PASS" and "SIM-FUND-TGLF" in ok.steps[-1].detail
    us_only = payroll_chain(desk, run, rid, orvane_fundings()[:1], NOW)
    assert us_only.steps[-1].status == "HOLD"


# ---- a new model version needs its own validation -----------------------------------------------


def test_s12_version_1_1_0_is_a_new_version_and_an_old_signature_does_not_carry_over() -> None:
    doc = json.loads((ROOT / "data" / "model_inventory.json").read_text())
    rec = doc["models"][0]
    assert rec["version"] == "1.2.1" and rec["spec_digest"] == model_digest()
    assert [c["version"] for c in rec["changes"]] == ["1.0.0", "1.1.0", "1.2.0", "1.2.1"]
    r = ModelRisk(EventStore(), Directory.load(), ModelRecord.load(MODEL))
    with pytest.raises(ModelRiskError, match="different version"):
        r.validate("orvane.mrm", "sha256:fb7c7e4abcf4804f", "the 1.0.0 review", NOW)
    assert not r.validated()


# ---- the client sees its own forecasts, and nobody else's ---------------------------------------


def _export() -> Any:
    path = ROOT / "scripts" / "export_snapshot.py"
    spec = importlib.util.spec_from_file_location("export_snapshot_o11", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_s13_atrium_shows_orvane_its_forecasts_and_no_other_client_gets_them() -> None:
    snap = {"marker": "SIM", "engine_version": "x", "as_of_utc": "x", "event_seq": 0,
            "balances": [], "decisions": [], "reservations": [], "cases": [], "people": [],
            "dictionary": [], "routes": [], "forecasting": {"model": {"id": MODEL}},
            "groups": {"SIM-GRP-ORVANE": {"name": "O"},
                       "SIM-GRP-BRIGHTWELL": {"name": "B"}}}  # fmt: skip
    mod = _export()
    assert mod.client_view(snap, "SIM-GRP-ORVANE")["forecasting"] == {"model": {"id": MODEL}}
    assert mod.client_view(snap, "SIM-GRP-BRIGHTWELL")["forecasting"] is None
    page = (ROOT / "ui" / "atrium.html").read_text()
    assert 'id="fc-sec"' in page and 'href="#fc-sec"' in page
    data = (ROOT / "ui" / "data" / "client-orvane.js").read_text()
    assert '"forecasting"' in data and '"separation"' in data


def test_s14_a_stale_register_means_no_known_payroll_in_the_buffers() -> None:
    stale = replace(PAYROLL, as_of=NOW - timedelta(hours=30)) if PAYROLL else None
    _, run = run_now(stale)
    rows = reserves(run, BOOK.policy.naive_buffer_ratio)
    assert not [r for r in rows if r["basis"] == "payroll register"]
