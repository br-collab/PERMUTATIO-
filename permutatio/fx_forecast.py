"""From forecast to FX book: the run that feeds order 8's controls (ORDER PERMUTATIO-10).

A forecast run takes the synthetic history and the payroll register, backtests and
forecasts every series, judges each monitoring unit under the model's record (validation,
sample, tolerance, sources), and writes the result into the FX book as forecast rows. The
order 8 desk then does what it always did: the agent proposes, the treasurer approves,
technical accounting designates, the trader executes and operations confirms. This module
changes what the proposals are sized from, never who may act on them.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any

from permutatio.forecast import (
    FxForecast,
    History,
    PayrollRegister,
    SeriesRun,
    month_add,
    run_series,
    top_drivers,
)
from permutatio.fx import FxBook, Kind
from permutatio.model_risk import ModelRisk, UnitStatus

D = Decimal


@dataclass(frozen=True)
class ForecastRun:
    as_of: datetime
    history_version: str
    model_version: str
    series: dict[str, SeriesRun]
    status: dict[str, UnitStatus]
    """Unit (``series:hN``) -> its state under the model's monitoring rules."""
    forecasts: tuple[FxForecast, ...]
    payroll: PayrollRegister | None
    payroll_problem: str | None
    """Why the payroll register cannot be used (missing or stale), or None."""

    def unit(self, f: FxForecast) -> UnitStatus:
        return self.status[f"{f.series}:h{f.horizon}"]


def _sources(history: History, payroll: PayrollRegister | None) -> dict[str, datetime | None]:
    erp = history.sources.get("erp_actuals")
    return {
        "erp_actuals": datetime.fromisoformat(erp["as_of"]) if erp else None,
        "payroll_register": payroll.as_of if payroll else None,
    }


def build_run(
    book: FxBook,
    history: History,
    payroll: PayrollRegister | None,
    risk: ModelRisk,
    now: datetime,
    overrides: dict[str, dict[str, Any]] | None = None,
) -> ForecastRun:
    """Backtest, forecast and judge every series. ``overrides`` maps a series key to a
    what-if change (see ``forecast.run_series``)."""
    pol = book.policy

    def mid_ratio(months_out: int) -> Decimal:
        band = pol.band(Kind.FORECAST, months_out)
        return ((band.min + band.max) / 2).quantize(D("0.01")) if band else D(0)

    srcs = _sources(history, payroll)
    series: dict[str, SeriesRun] = {}
    status: dict[str, UnitStatus] = {}
    forecasts: list[FxForecast] = []
    for s in history.series:
        sr = run_series(s, history.business_days[s.calendar], mid_ratio,
                        overrides=(overrides or {}).get(s.key))  # fmt: skip
        series[s.key] = sr
        needed = {"erp_actuals": srcs["erp_actuals"]}
        if s.kind == "PAYROLL":
            needed["payroll_register"] = srcs["payroll_register"]
        for h, model in sr.in_use.items():
            status[f"{s.key}:h{h}"] = risk.status(sr.scores[(model, h)], needed, now)
        forecasts.extend(sr.forecasts)
    problem = None
    max_age = risk.record.monitoring.source_max_age
    if payroll is None:
        problem = "the payroll register has not landed; the payroll chain stops (B16)"
    elif now - payroll.as_of > max_age or payroll.as_of > now:
        problem = f"the payroll register is {now - payroll.as_of} old; the limit is {max_age}"
    return ForecastRun(now, history.version, risk.record.version_id, series, status,
                       tuple(forecasts), payroll, problem)  # fmt: skip


def rows(run: ForecastRun) -> list[dict[str, Any]]:
    """Forecast rows for the FX book: register amounts where payroll is approved and fresh,
    model forecasts everywhere else."""
    out: list[dict[str, Any]] = []
    covered: set[tuple[str, str, str]] = set()
    if run.payroll is not None and run.payroll_problem is None:
        for r in run.payroll.runs:
            if r.status != "APPROVED":
                continue
            covered.add((r.entity, r.currency, r.month))
            out.append({
                "entity": r.entity, "currency": r.currency, "month": r.month,
                "amount": str(r.amount), "item": f"{r.item}, run {r.run_id}",
                "basis": "PAYROLL_REGISTER", "run_id": r.run_id,
                "pay_date": r.pay_date.isoformat(),
                "funding_cutoff": r.funding_cutoff.isoformat(),
                "value_date": r.funding_cutoff.date().isoformat(),
                "forecast_as_of": run.payroll.as_of.isoformat(),
            })  # fmt: skip
    for f in run.forecasts:
        if (f.entity, f.currency, f.month) in covered:
            continue
        u = run.unit(f)
        out.append({
            "entity": f.entity, "currency": f.currency, "month": f.month,
            "amount": str(f.point), "item": f"{f.item} (forecast)", "basis": "MODEL",
            "low": None if f.low is None else str(f.low),
            "high": None if f.high is None else str(f.high), "level": str(f.level),
            "model": run.model_version.split(" ")[0], "model_version": run.model_version,
            "model_in_use": f.model, "unit": u.unit, "unit_status": u.state.value,
            "unit_reason": u.reason,
            "drivers": [[n, str(v)] for n, v in top_drivers(f)],
            "forecast_as_of": run.as_of.isoformat(),
        })  # fmt: skip
    return out


def apply(book: FxBook, run: ForecastRun) -> FxBook:
    """The FX book with its typed-in forecasts replaced by the run's. Balances, intercompany
    positions, counterparties and the policy are untouched."""
    return replace(book, forecasts=tuple(rows(run)), history=())


def what_if_scale(
    book: FxBook,
    history: History,
    payroll: PayrollRegister | None,
    risk: ModelRisk,
    now: datetime,
    series: str,
    scale: Decimal,
) -> ForecastRun:
    """The run if one series' forecast were revised by ``scale`` (0.85 is 15% lower)."""
    return build_run(book, history, payroll, risk, now, {series: {"scale": scale}})


def what_if_holiday(
    book: FxBook,
    history: History,
    payroll: PayrollRegister | None,
    risk: ModelRisk,
    now: datetime,
    series: str,
    month: str,
) -> ForecastRun:
    """The run if one more public holiday fell in ``month`` for that series' calendar."""
    s = next(x for x in history.series if x.key == series)
    days = history.business_days[s.calendar]
    return build_run(book, history, payroll, risk, now,
                     {series: {"business_days": {month: days[month] - 1}}})  # fmt: skip


def next_month(month: str) -> str:
    return month_add(month, 1)


# ---- ORDER 11: accuracy published, and the cash an interval releases -----------------------------


def publication(run: ForecastRun) -> dict[str, Any]:
    """Accuracy as measured, unit by unit, for the client and anyone reviewing the model.

    Nothing here is a claim: every figure is a backtest result at a stated horizon, with its
    sample size, and the unit's state says whether the model may act on it."""
    rows: list[dict[str, Any]] = []
    separation: list[dict[str, Any]] = []
    for key, sr in run.series.items():
        s = sr.series
        for h, model in sr.in_use.items():
            sc = sr.scores[(model, h)]
            u = run.status[f"{key}:h{h}"]
            rows.append({
                "series": key, "entity": s.entity, "currency": s.currency, "kind": s.kind,
                "item": s.item, "horizon": h, "model": model, "deadlines": sc.sample,
                "over_hedge_rate": str(sc.shortfall_rate()), "mape": str(sc.mape),
                "coverage": None if sc.coverage is None else str(sc.coverage),
                "stress_deadlines": len(sc.stress_points),
                "stress_over_hedge_rate": str(sc.stress_rate()),
                "state": u.state.value, "reason": u.reason,
                "promotion": None if not sr.promotion else {
                    "selected": sr.promotion[h].selected, "decision": sr.promotion[h].decision,
                    "held_out": len(sr.promotion[h].held_out), "why": sr.promotion[h].reason,
                },
            })  # fmt: skip
            if sr.blended is not None:
                b = sr.blended[h]
                separation.append({
                    "series": key, "item": s.item, "horizon": h,
                    "scheduled": sorted({i for _, _, i in s.scheduled}),
                    "mape_separated": str(sc.mape), "mape_blended": str(b.mape),
                    "over_hedge_separated": str(sc.shortfall_rate()),
                    "over_hedge_blended": str(b.shortfall_rate()),
                })  # fmt: skip
    return {"model": run.model_version, "as_of": run.as_of.isoformat(),
            "history": run.history_version, "units": rows, "separation": separation}  # fmt: skip


def reserves(run: ForecastRun, naive_ratio: Decimal, months: int = 3) -> list[dict[str, Any]]:
    """For each forecast outflow, the cash held under a flat rule of thumb against the cash
    the interval says to hold (its adverse tail: the high end above the point).

    The comparison runs both ways: where the interval is narrow, the rule holds idle cash the
    interval releases (the Amtrak result); where it is wide, the rule holds too little and the
    shortfall is shown. A payroll run in the approved register is known: no tail at all. Only
    an active unit may act on the release; the others show what it would be."""
    register = {(r.entity, r.currency, r.month): r for r in (run.payroll.runs if run.payroll
                and run.payroll_problem is None else ())}  # fmt: skip
    out: list[dict[str, Any]] = []
    for f in run.forecasts:
        if f.point >= 0 or f.months_out > months or f.high is None:
            continue
        reg = register.get((f.entity, f.currency, f.month))
        point = abs(reg.amount) if reg else abs(f.point)
        tail = D(0) if reg else (abs(f.high) - abs(f.point)).quantize(D("1"))
        naive = (point * naive_ratio).quantize(D("1"))
        u = run.unit(f)
        out.append({
            "series": f.series, "entity": f.entity, "currency": f.currency, "month": f.month,
            "basis": "payroll register" if reg else "forecast", "point": str(point),
            "naive_buffer": str(naive), "interval_buffer": str(tail),
            "released": str(max(naive - tail, D(0))), "naive_short": str(max(tail - naive, D(0))),
            "state": "KNOWN" if reg else u.state.value, "may_release": bool(reg) or u.sizes,
        })  # fmt: skip
    return out
