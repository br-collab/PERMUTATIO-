"""Hour-by-hour positions within the day (ORDER PERMUTATIO-13).

The daily model (ORDER 12) sizes the cash Orvane keeps in its dollar operating account at
the end of the day. A day can end in credit and still go into overdraft at noon: supplier
payments leave in the morning, card settlement arrives in the afternoon. This module
forecasts the position at each hour of the New York business day, finds the lowest point,
and says whether the cash is there in time.

* **Receipts and payments forecast apart.** Each has its own hourly profile, learned from the
  last 20 business days (champion) or spread evenly (the challenger). The day's net total
  comes from the daily model, so the two models never disagree on the day.
* **Known amounts at their hour.** Payroll is debited at 10:00, quarterly tax at 13:00 and FX
  funding at 09:00, in full, never forecast.
* **A low path, not a single line.** Each hour gets its own one-sided 99% bound on how far
  the cumulative outflow ran ahead of the forecast on past days. At the close this is the
  daily buffer's own question; at noon it is the one the daily buffer cannot see.
* **Money that lands after the trough does not count.** A same-day redemption from the
  money market fund is counted only from 18:00, the Fedwire close, which is the latest time an
  institutional government fund's prospectus promises it (ORDER 14B). If the low path goes below
  zero before then, the cash has to be kept overnight or covered by the intraday facility.
* **The same model risk rules as every other model**: an inventory record, an independent
  validator, promotion only on held-out stress days, and a stop on a missing critical file.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from permutatio import daily
from permutatio.forecast import BacktestPoint, Promotion, UnitScore, implementation_digest, promote

D = Decimal
SEED = 20270313
HOURS = (9, 10, 11, 12, 13, 14, 15, 16, 17, 18)
"""Checkpoints: the position at the end of each hour, New York time."""
OPEN_HOURS = (9, 10, 11, 12, 13, 14, 15, 16)
"""Hours in which routine receipts and payments post."""
KNOWN_HOUR = {"payroll": 10, "tax": 13, "fx funding": 9}
REDEMPTION_HOUR = 18
"""Same-day redemption proceeds are counted only from 18:00 New York: the close of the Fedwire
system, the latest time an institutional government fund's prospectus promises them (First
American Government Obligations Fund: "normally paid by the close of the Federal Reserve wire
system", normally 5:00 p.m. Central). ORDER 14B replaced the unsourced 15:00 used before."""
WINDOW = 20
UPPER = D("0.99")
MIN_DAYS = 120
FACILITY_RATE = D("0.06")
FUND_YIELD = D("0.04")
"""Synthetic annual rate on intraday facility use, charged per hour used."""

RECEIPT_SHAPE = (0.20, 0.10, 0.05, 0.05, 0.05, 0.30, 0.15, 0.10)
PAYMENT_SHAPE = (0.05, 0.20, 0.25, 0.15, 0.10, 0.10, 0.10, 0.05)

INTRADAY_SPEC = {
    "profile": "receipts and payments each spread over 09:00 to 16:00 by the average hourly "
    "share of the last 20 business days (champion) or evenly (challenger)",
    "total": "the day's net routine flow from SIM-MDL-DLY-001; gross receipts the average of "
    "the last 20 days",
    "known": "payroll at 10:00, tax at 13:00, FX funding at 09:00, in full",
    "band": "a one-sided 99% conformal bound, hour by hour, on how far the cumulative outflow "
    "ran ahead of the forecast on past days; from the last posting hour, the daily model's "
    "own bound",
    "promotion": "the last 6 stress days held out; champion only if no worse on them",
    "redemption": "same-day fund redemption counted from 18:00 New York, the Fedwire close",
}


def intraday_digest() -> str:
    return implementation_digest(INTRADAY_SPEC, "forecast.py", "daily.py", "intraday.py")


def _q(x: float) -> Decimal:
    return D(round(x / 1000) * 1000).quantize(D("0.01"))


def _known_hour(name: str) -> int:
    low = name.lower()
    return next((h for k, h in KNOWN_HOUR.items() if low.startswith(k)), 12)


@dataclass(frozen=True)
class IntradayHistory:
    daily: daily.DailyHistory
    receipts: tuple[tuple[Decimal, ...], ...]
    """Per day, receipts posted in each of ``OPEN_HOURS``."""
    payments: tuple[tuple[Decimal, ...], ...]

    def gross_receipts(self, i: int) -> Decimal:
        return sum(self.receipts[i], D(0))


def _shares(rng: random.Random, base: tuple[float, ...], late: bool) -> list[float]:
    s = [max(b * (1 + rng.gauss(0, 0.25)), 0.0) for b in base]
    if late:
        s[5], s[6] = s[5] * 0.3, s[6] + s[5] * 0.7
    tot = sum(s)
    return [x / tot for x in s]


def _split(total: float, shares: list[float]) -> tuple[Decimal, ...]:
    parts = [_q(total * w) for w in shares]
    parts[-1] += _q(total) - sum(parts, D(0))
    return tuple(parts)


def generate(h: daily.DailyHistory | None = None, seed: int = SEED) -> IntradayHistory:
    """Hourly receipts and payments for every day of the daily history. Each day's net
    equals the daily history's routine flow exactly. Same seed, same hours."""
    h = h or daily.generate()
    rng = random.Random(seed)  # noqa: S311 - synthetic data, not security
    rec, pay = [], []
    for t in range(len(h.days)):
        gross_in = 1_800_000 * 1.05 ** (t / 250) * (1 + rng.gauss(0, 0.08))
        late = rng.random() < 0.08
        r = _split(gross_in, _shares(rng, RECEIPT_SHAPE, late))
        p = _split(float(h.routine[t]) + float(sum(r, D(0))), _shares(rng, PAYMENT_SHAPE, False))
        rec.append(r)
        pay.append(p)
    return IntradayHistory(h, tuple(rec), tuple(pay))


def _profile(rows: tuple[tuple[Decimal, ...], ...], model: str) -> list[float]:
    if model == "challenger" or not rows:
        return [1 / len(OPEN_HOURS)] * len(OPEN_HOURS)
    acc = [0.0] * len(OPEN_HOURS)
    for row in rows:
        tot = float(sum(row, D(0))) or 1.0
        for k, v in enumerate(row):
            acc[k] += float(v) / tot
    return [a / len(rows) for a in acc]


def _path(
    net_point: Decimal,
    gross_in: Decimal,
    rp: list[float],
    pp: list[float],
    known: tuple[tuple[str, Decimal], ...],
) -> list[Decimal]:
    """Cumulative net outflow at the end of each checkpoint hour."""
    gross_out = float(net_point + gross_in)
    out, cum = [], D(0)
    for hr in HOURS:
        if hr in OPEN_HOURS:
            k = OPEN_HOURS.index(hr)
            cum += _q(gross_out * pp[k]) - _q(float(gross_in) * rp[k])
        cum += sum((a for n, a in known if _known_hour(n) == hr), D(0))
        out.append(cum)
    return out


def _actual_path(ih: IntradayHistory, i: int) -> list[Decimal]:
    d = ih.daily.days[i]
    known = ih.daily.scheduled.get(d, ())
    out, cum = [], D(0)
    for hr in HOURS:
        if hr in OPEN_HOURS:
            k = OPEN_HOURS.index(hr)
            cum += ih.payments[i][k] - ih.receipts[i][k]
        cum += sum((a for n, a in known if _known_hour(n) == hr), D(0))
        out.append(cum)
    return out


def hour_miss(pred: list[Decimal], act: list[Decimal]) -> list[Decimal]:
    """At each checkpoint, how far the actual cumulative outflow ran ahead of the forecast."""
    return [a - p for a, p in zip(act, pred, strict=True)]


def upper_miss(misses: list[list[Decimal]]) -> list[Decimal] | None:
    """The one-sided 99% conformal bound of past timing misses, hour by hour."""
    n = len(misses)
    k = math.ceil((n + 1) * float(UPPER))
    if k > n:
        return None
    return [sorted(m[h] for m in misses)[k - 1] for h in range(len(HOURS))]


def low_path(
    opening: Decimal, pred: list[Decimal], q: list[Decimal], close_bound: Decimal
) -> list[Decimal]:
    """The position at each checkpoint if that hour's cumulative outflow runs ahead of the
    forecast by its own 99% bound. From the last posting hour on, the question is the day's
    total, so the daily model's own bound decides: the two models agree at the close."""
    return [
        opening - pred[k] - (close_bound if hr >= OPEN_HOURS[-1] else q[k])
        for k, hr in enumerate(HOURS)
    ]


@dataclass(frozen=True)
class IntradayRun:
    history: IntradayHistory
    daily_run: daily.DailyRun
    scores: dict[str, UnitScore]
    misses: dict[str, list[list[Decimal]]]
    in_use: str
    promotion: Promotion
    overdraft_days: int
    """Days that ended with the cash kept but went below zero during the day."""
    days_tested: int


def run(ih: IntradayHistory | None = None, dr: daily.DailyRun | None = None) -> IntradayRun:
    """Backtest both profiles day by day on what was known the evening before. The opening
    balance each day is the cash the daily model kept; the day's net routine flow is the
    daily model's forecast. A shortfall is a day whose actual lowest position fell below
    the low path's lowest point."""
    ih = ih or generate()
    dr = dr or daily.run(ih.daily)
    pts_by_day = {p.target: p for p in dr.scores[dr.in_use].points}
    scores: dict[str, UnitScore] = {}
    misses: dict[str, list[list[Decimal]]] = {}
    overdraft = tested = 0
    for model in ("champion", "challenger"):
        pts: list[BacktestPoint] = []
        miss: list[list[Decimal]] = []
        for i, d in enumerate(ih.daily.days):
            dp = pts_by_day.get(str(d))
            if i < MIN_DAYS or dp is None:
                continue
            lo = max(0, i - WINDOW)
            rp = _profile(ih.receipts[lo:i], model)
            pp = _profile(ih.payments[lo:i], model)
            g_in = sum((ih.gross_receipts(j) for j in range(lo, i)), D(0)) / (i - lo)
            known = ih.daily.scheduled.get(d, ())
            pred = _path(dp.point - dp.scheduled, g_in, rp, pp, known)
            act = _actual_path(ih, i)
            opening = dp.hedge
            q = upper_miss(miss)
            if q is not None:
                trough_pt = min(opening - c for c in pred)
                trough_lo = min(low_path(opening, pred, q, dp.hedge - dp.point))
                trough_act = min(opening - c for c in act)
                stress = bool(known) or daily._month_end(d, list(ih.daily.days))
                pts.append(
                    BacktestPoint(
                        str(ih.daily.days[i - 1]),
                        str(d),
                        1,
                        trough_pt,
                        trough_act,
                        trough_lo,
                        trough_lo,
                        None,
                        D(0),
                        stress,
                    )
                )
                if model == "champion":
                    tested += 1
                    if trough_act < 0 <= opening - act[-1]:
                        overdraft += 1
            miss.append(hour_miss(pred, act))
        scores[model] = UnitScore(
            f"{ih.daily.account}:intraday", 1, model, tuple(pts), intraday_digest()
        )
        misses[model] = miss

    def select(c: UnitScore, b: UnitScore) -> str:
        ok = c.sample > 0 and c.shortfalls <= b.shortfalls
        return "champion" if ok and _mae(c) <= _mae(b) else "challenger"

    p = promote(scores["champion"], scores["challenger"], select, error=_mae, metric="MAE")
    return IntradayRun(ih, dr, scores, misses, p.decision, p, overdraft, tested)


def _mae(u: UnitScore) -> Decimal:
    errs = [abs(p.actual - p.point) for p in u.points]
    return (sum(errs, D(0)) / len(errs)).quantize(D("1")) if errs else D(0)


@dataclass(frozen=True)
class Hour:
    hour: int
    receipts: Decimal
    payments: Decimal
    known: Decimal
    expected: Decimal
    low: Decimal


@dataclass(frozen=True)
class DayPlan:
    day: date
    opening: Decimal
    hours: tuple[Hour, ...]
    trough_hour: int
    trough_low: Decimal
    first_negative: int | None
    """The first hour the low path goes below zero, or None."""
    needed: Decimal
    action: str
    """NONE, REDEEM_SAME_DAY (proceeds land before the first negative hour), or
    KEEP_OVERNIGHT (they would land too late: keep the cash in the account or use the
    intraday facility)."""
    facility_cost: Decimal
    """What covering the gap on the intraday facility would cost, at the synthetic rate."""
    keep_cost: Decimal
    """The fund yield forgone by keeping the gap in the account overnight instead (one night,
    synthetic 4%). Shown so the choice between the two is visible; the plan never draws on
    credit by itself."""
    model: str


def action_for(first_negative: int | None) -> str:
    """Money that lands after the gap does not count: a same-day redemption only if its
    proceeds are credited by the first hour the low path goes below zero."""
    if first_negative is None:
        return "NONE"
    return "REDEEM_SAME_DAY" if first_negative >= REDEMPTION_HOUR else "KEEP_OVERNIGHT"


def plan(
    r: IntradayRun, extra: tuple[tuple[str, Decimal], ...] = (), opening: Decimal | None = None
) -> DayPlan:
    """The coming business day hour by hour, from the daily model's next day."""
    ih = r.history
    nd = daily.next_day(r.daily_run, extra)
    i = len(ih.daily.days)
    lo = i - WINDOW
    rp = _profile(ih.receipts[lo:i], r.in_use)
    pp = _profile(ih.payments[lo:i], r.in_use)
    g_in = sum((ih.gross_receipts(j) for j in range(lo, i)), D(0)) / WINDOW
    pred = _path(nd.routine_point, g_in, rp, pp, nd.known)
    q = upper_miss(r.misses[r.in_use]) or [D(0)] * len(HOURS)
    op = nd.upper if opening is None else opening
    lows = low_path(op, pred, q, nd.upper - nd.point)
    gross_out = float(nd.routine_point + g_in)
    rows = []
    for k, hr in enumerate(HOURS):
        j = OPEN_HOURS.index(hr) if hr in OPEN_HOURS else None
        rows.append(
            Hour(
                hr,
                _q(float(g_in) * rp[j]) if j is not None else D(0),
                _q(gross_out * pp[j]) if j is not None else D(0),
                sum((a for n, a in nd.known if _known_hour(n) == hr), D(0)),
                op - pred[k],
                lows[k],
            )
        )
    trough = min(rows, key=lambda x: (x.low, x.hour))
    neg = next((x.hour for x in rows if x.low < 0), None)
    needed = max(-trough.low, D(0))
    action = action_for(neg)
    hours_short = sum(1 for x in rows if x.low < 0)
    cost = (needed * FACILITY_RATE * hours_short / (24 * 360)).quantize(D("0.01"))
    keep = (needed * FUND_YIELD / 360).quantize(D("0.01"))
    return DayPlan(
        nd.day, op, tuple(rows), trough.hour, trough.low, neg, needed, action, cost, keep, r.in_use
    )


def summary(r: IntradayRun) -> dict[str, Any]:
    sc = r.scores[r.in_use]
    return {
        "unit": sc.series,
        "model": r.in_use,
        "days": sc.sample,
        "shortfall_rate": str(sc.shortfall_rate(60)),
        "shortfall_rate_all": str(sc.shortfall_rate()),
        "stress_days": len(sc.stress_points),
        "stress_rate": str(sc.stress_rate()),
        "overdraft_days": r.overdraft_days,
        "days_tested": r.days_tested,
    }


def apply_plan(p: DayPlan, status: Any) -> tuple[str, str]:
    """What happens to the plan. Only an active unit changes the sweep by itself; anything
    else goes to treasury operations as advice."""
    if p.action == "NONE":
        return "NONE", "the low path stays above zero all day"
    if not status.sizes:
        return "ADVISE", f"unit {status.state.value}: sent to treasury operations, not applied"
    if p.action == "KEEP_OVERNIGHT":
        return "APPLY", (
            f"keep {p.needed:,.0f} more in the account overnight: a same-day "
            f"redemption lands at {REDEMPTION_HOUR}:00, after the gap at "
            f"{p.first_negative}:00"
        )
    return "APPLY", f"redeem {p.needed:,.0f} same day, credited by {REDEMPTION_HOUR}:00"
