"""Generate Orvane's synthetic monthly flow history and payroll register (ORDER PERMUTATIO-10).

Deterministic: the same seed always writes the same files, so the forecasts built on them
replay exactly. Every number is synthetic; nothing here is market or company data.

Each series is built from parts the forecasting model can learn and a person can read:
trend, an annual season, a quarter-end push, the number of business days in the month
(weekends and public holidays), payroll raises and bonuses, and noise.

    uv run python scripts/generate_fx_history.py      # writes data/fx_history_orvane.json
                                                      # and data/payroll_orvane.json
    uv run python scripts/generate_fx_history.py --months 48 --out OUT_DIR   # longer history

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import argparse
import json
import math
import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from permutatio.refdata import DEFAULT_DATA_DIR

DATA = DEFAULT_DATA_DIR
LAST_ACTUAL = (2027, 2)
"""History runs to February 2027, the month closed before the simulated morning of 3 March."""
FUTURE_MONTHS = 13
SEED = 20270303

CALENDAR_OF = {
    "SIM-CLI-ORVANE-US": "USD_FED",
    "SIM-CLI-ORVANE-DE": "EUR_TARGET",
    "SIM-CLI-ORVANE-UK": "GBP_UK",
    "SIM-CLI-ORVANE-JP": "JPY_JP",
    "SIM-CLI-ORVANE-CH": "CHF_CH",
}
FIXED_HOLIDAYS = {
    "USD_FED": ("01-01", "07-04", "12-25"),
    "EUR_TARGET": ("01-01", "05-01", "12-25", "12-26"),
    "GBP_UK": ("01-01", "12-25", "12-26"),
    "JPY_JP": ("01-01", "01-02", "01-03", "05-03", "05-04", "05-05"),
    "CHF_CH": ("01-01", "08-01", "12-25", "12-26"),
}
"""A synthetic fixed-date rule for months the sourced calendars do not cover."""


@dataclass(frozen=True)
class Spec:
    key: str
    entity: str
    currency: str
    kind: str
    """FLOW (forecast sales and purchases, net) or PAYROLL."""
    item: str
    base: float
    sign: int
    growth: float
    season: float
    peak: int
    quarter_end: float
    noise: float
    raise_month: int = 0
    raise_pct: float = 0.0
    bonus_month: int = 0
    bonus_pct: float = 0.0
    seed: int = 0
    lumps: tuple[tuple[int, float], ...] = ()
    """ORDER 11: scheduled lump sums by month of year (installments under a contract). They
    are known in advance, so they are recorded apart from the routine flow (the Amtrak case)."""
    lump_item: str = ""
    bonus_scheduled: bool = False
    """ORDER 11: the bonus is set by an HR plan, so it is a scheduled amount, not a forecast."""


SPECS = (
    Spec("US-EUR", "SIM-CLI-ORVANE-US", "EUR", "FLOW", "Euro sales, net of euro returns",
         5_600_000, 1, 0.06, 0.08, 11, 0.06, 0.025, seed=1,
         lumps=((2, 3_000_000), (6, 3_000_000), (10, 3_000_000)),
         lump_item="Installment under a public-sector supply contract (fictional SIM-CTR-ORV-001)"),
    Spec("DE-USD", "SIM-CLI-ORVANE-DE", "USD", "FLOW", "US component purchases",
         3_900_000, -1, 0.02, 0.05, 3, 0.0, 0.22, seed=2),
    Spec("UK-EUR", "SIM-CLI-ORVANE-UK", "EUR", "FLOW",
         "Euro sales less euro supplier payments", 600_000, 1, 0.03, 0.15, 6, 0.08, 0.06, seed=3),
    Spec("JP-USD", "SIM-CLI-ORVANE-JP", "USD", "FLOW", "Dollar-priced imports",
         2_400_000, -1, 0.01, 0.05, 9, 0.0, 0.04, seed=4),
    Spec("CH-EUR", "SIM-CLI-ORVANE-CH", "EUR", "FLOW", "Euro rent and services",
         1_200_000, -1, 0.02, 0.0, 1, 0.0, 0.01, seed=5),
    Spec("US-GBP-PAY", "SIM-CLI-ORVANE-US", "GBP", "PAYROLL",
         "Payroll of the London branch (paid in sterling)", 1_050_000, -1, 0.0, 0.0, 1, 0.0,
         0.005, raise_month=4, raise_pct=0.04, bonus_month=12, bonus_pct=0.6, seed=6,
         bonus_scheduled=True),
    Spec("UK-USD-PAY", "SIM-CLI-ORVANE-UK", "USD", "PAYROLL",
         "Payroll of the US sales team (paid in dollars)", 780_000, -1, 0.0, 0.0, 1, 0.12, 0.01,
         raise_month=1, raise_pct=0.03, seed=7),
)  # fmt: skip
"""Synthetic series. Payroll uses fixed pay dates and known amounts; flows are forecasts."""


def _months(start: tuple[int, int], n: int) -> list[tuple[int, int]]:
    y, m = start
    out = []
    for _ in range(n):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _closed(calendar_id: str) -> tuple[set[date], date | None, date | None]:
    doc = json.loads((DATA / "calendars" / f"{calendar_id}.json").read_text(encoding="utf-8"))
    cov = doc.get("coverage") or {}
    lo = date.fromisoformat(cov["from"]) if cov.get("from") else None
    hi = date.fromisoformat(cov["to"]) if cov.get("to") else None
    return {date.fromisoformat(c["date"]) for c in doc.get("closed_dates", [])}, lo, hi


def business_days(year: int, month: int, calendar_id: str) -> int:
    """Weekdays less public holidays: the sourced calendar where it covers the month, else the
    synthetic fixed-date rule."""
    closed, lo, hi = _closed(calendar_id)
    first = date(year, month, 1)
    last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    sourced = lo is not None and hi is not None and lo <= first and last <= hi
    fixed = {date(year, int(md[:2]), int(md[3:])) for md in FIXED_HOLIDAYS[calendar_id]}
    holidays = closed if sourced else fixed
    d, n = first, 0
    while d <= last:
        if d.weekday() < 5 and d not in holidays:
            n += 1
        d += timedelta(days=1)
    return n


def pay_date(year: int, month: int, calendar_id: str) -> date:
    """The 25th, or the business day before it."""
    closed, _, _ = _closed(calendar_id)
    fixed = {date(year, int(md[:2]), int(md[3:])) for md in FIXED_HOLIDAYS[calendar_id]}
    d = date(year, month, 25)
    while d.weekday() >= 5 or d in closed or d in fixed:
        d -= timedelta(days=1)
    return d


def _level(s: Spec, t: int, year: int, month: int, start: tuple[int, int],
           bonus: bool = True) -> float:  # fmt: skip
    v: float = s.base * math.pow(1 + s.growth, t / 12)
    v = s.base * (1 + s.growth) ** (t / 12)
    v *= 1 + s.season * math.cos(2 * math.pi * (month - s.peak) / 12)
    if month in (3, 6, 9, 12):
        v *= 1 + s.quarter_end
    if s.kind == "FLOW":
        v *= business_days(year, month, CALENDAR_OF[s.entity]) / 21
    if s.raise_month:
        raises = sum(1 for y in range(start[0], year + 1)
                     if start < (y, s.raise_month) <= (year, month))  # fmt: skip
        v *= float((1 + s.raise_pct) ** raises)
    if bonus and s.bonus_month and month == s.bonus_month:
        v *= 1 + s.bonus_pct
    return v


def _scheduled(s: Spec, t: int, y: int, m: int,
               start: tuple[int, int]) -> tuple[float, str] | None:  # fmt: skip
    """The known amount scheduled in a month, and what it is, or None."""
    amt, items = 0.0, []
    for moy, lump in s.lumps:
        if m == moy:
            amt += lump
            items.append(s.lump_item)
    if s.bonus_scheduled and m == s.bonus_month:
        amt += _level(s, t, y, m, start, bonus=False) * s.bonus_pct
        items.append("Annual bonus under the approved HR plan")
    return (amt, "; ".join(items)) if amt else None


def _q(x: float) -> str:
    return str(Decimal(round(x / 1000) * 1000).quantize(Decimal("0.01")))


def generate(months: int = 36, seed: int = SEED) -> tuple[dict[str, Any], dict[str, Any]]:
    hist = _months(_first(months), months)
    fut = _months(_next(LAST_ACTUAL), FUTURE_MONTHS)
    start = hist[0]
    series = []
    for s in SPECS:
        rng = random.Random(seed * 100 + s.seed)  # noqa: S311 - synthetic data, not security
        obs, sched = [], []
        for t, (y, m) in enumerate(hist + fut):
            plan = _scheduled(s, t, y, m, start)
            if plan:
                sched.append({"month": f"{y}-{m:02d}", "amount": _q(s.sign * plan[0]),
                              "item": plan[1]})  # fmt: skip
            if t >= len(hist):
                continue
            routine = _level(s, t, y, m, start, bonus=not s.bonus_scheduled)
            v = routine * (1 + rng.gauss(0, s.noise)) + (plan[0] if plan else 0.0)
            obs.append({"month": f"{y}-{m:02d}", "actual": _q(s.sign * v)})
        series.append(
            {
                "key": s.key,
                "entity": s.entity,
                "currency": s.currency,
                "kind": s.kind,
                "item": s.item,
                "calendar": CALENDAR_OF[s.entity],
                "history": obs,
                "scheduled": sched,
            }
        )
    calendars = sorted(set(CALENDAR_OF.values()))
    features = {
        cal: {f"{y}-{m:02d}": business_days(y, m, cal) for (y, m) in hist + fut}
        for cal in calendars
    }
    history: dict[str, Any] = {
        "version": f"FXH-ORVANE-{months}M-{seed}",
        "source_type": "synthetic",
        "note": ("Monthly flow and payroll history for the fictional Orvane group, generated by "
                 "permutatio/fx_history.py (ORDER PERMUTATIO-10). Business days come from "
                 "the "
                 "sourced calendars where they cover a month and from a synthetic fixed-date "
                 "holiday rule otherwise. Not company or market data."),
        "first_month": f"{hist[0][0]}-{hist[0][1]:02d}",
        "last_actual_month": f"{hist[-1][0]}-{hist[-1][1]:02d}",
        "sources": {
            "erp_actuals": {"as_of": "2027-03-03T06:00:00+00:00", "through": "2027-02",
                            "what": "Monthly actuals by entity and currency from the ERP close"},
        },
        "business_days": features,
        "series": series,
    }  # fmt: skip
    runs = []
    for s in SPECS:
        if s.kind != "PAYROLL":
            continue
        cal = CALENDAR_OF[s.entity]
        for i, (y, m) in enumerate(fut[:3]):
            t = months + i
            pd = pay_date(y, m, cal)
            cutoff = pd - timedelta(days=1)
            while cutoff.weekday() >= 5:
                cutoff -= timedelta(days=1)
            runs.append({
                "run_id": f"SIM-PAY-{s.key}-{y}{m:02d}", "entity": s.entity,
                "currency": s.currency, "month": f"{y}-{m:02d}", "pay_date": pd.isoformat(),
                "funding_cutoff": f"{cutoff.isoformat()}T12:00:00",
                "funding_cutoff_tz": "Europe/London" if s.currency == "GBP" else "America/New_York",
                "amount": _q(s.sign * _level(s, t, y, m, start)),
                "status": "APPROVED", "approved_by": "Payroll provider file, signed by HR",
                "item": s.item,
            })  # fmt: skip
    payroll: dict[str, Any] = {
        "version": f"PAYROLL-ORVANE-{seed}",
        "source_type": "synthetic",
        "note": ("The payroll register as delivered by the (fictional) payroll provider: the next "
                 "three approved runs per entity, with pay date, amount and funding cut-off. A "
                 "critical source (rule B16): if it is missing or stale, the payroll chain stops."),
        "as_of": "2027-03-03T11:30:00+00:00",
        "runs": runs,
    }  # fmt: skip
    return history, payroll


def _first(months: int) -> tuple[int, int]:
    y, m = LAST_ACTUAL
    for _ in range(months - 1):
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return y, m


def _next(ym: tuple[int, int]) -> tuple[int, int]:
    y, m = ym
    return (y + 1, 1) if m == 12 else (y, m + 1)


def main() -> None:  # pragma: no cover - exercised through scripts/generate_fx_history.py
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--months", type=int, default=36)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--out", type=Path, default=DATA)
    a = ap.parse_args()
    history, payroll = generate(a.months, a.seed)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "fx_history_orvane.json").write_text(json.dumps(history, indent=1) + "\n",
                                                  encoding="utf-8")  # fmt: skip
    (a.out / "payroll_orvane.json").write_text(json.dumps(payroll, indent=1) + "\n",
                                               encoding="utf-8")  # fmt: skip
    print(f"wrote {a.months} months of history and {len(payroll['runs'])} payroll runs to {a.out}")
