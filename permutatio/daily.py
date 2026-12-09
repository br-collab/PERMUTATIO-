"""Daily cash forecasting that sizes a sweep (ORDER PERMUTATIO-12).

Amtrak's lesson at daily grain: daily receipts follow a pattern, while payroll, tax and
foreign exchange funding are scheduled. The routine net outflow is forecast; the scheduled
amounts are added back as known. The forecast then sizes the sweep's buffer, which is the
capital lever of charter Section 0 and the use D13 and D14 were written for.

* **History.** About two years of synthetic business days for Orvane US's dollar account:
  customer receipts with a weekday pattern, month-end and after-holiday surges and growth;
  supplier payments with a Thursday payment run; payroll on the 15th and the last business
  day and quarterly tax, both known in advance. Seeded and reproducible.
* **Two models.** The champion is a regression on the weekday, month end, month start,
  the day after a holiday and trend, refitted monthly on what was known then. The
  challenger is the same weekday last week. The champion must beat it to be used.
* **The buffer is set at the quantile the tolerance demands.** D13 tolerates shortfalls on
  no more than 2% of deadlines, so the sweep keeps cash up to the forecast's one-sided 99%
  upper bound, from the model's own past errors (split conformal). A 90% interval would
  miss on about one deadline in twenty and be stopped by its own monitoring.
* **D13 as code.** One unit per account, currency and decision deadline (the daily sweep).
  Shortfall: the day's actual need exceeded the cash the forecast left available. Sixty
  deadline window, thirty minimum, immediate stop on a missing critical source.
* **D14 as code.** Over the backtest, the cost of covering shortfalls on the intraday
  facility must stay below 25% of the extra yield the smaller buffer earned.

SIMULATOR, NO REAL MONEY, NOT A BANK. Rates and flows are synthetic.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from permutatio.forecast import HOLDOUT_STRESS, BacktestPoint, Promotion, UnitScore, _solve, promote
from permutatio.sweeps import Forecast

D = Decimal
SEED = 20270303
FIRST_DAY = date(2025, 1, 2)
LAST_ACTUAL = date(2027, 3, 2)
"""Actuals run to the business day before the simulated morning of 3 March 2027."""
UPPER = D("0.99")
"""One-sided level of the buffer: the tolerance is 2%, so the miss rate must sit below it."""
MIN_TRAIN = 120
REFIT_EVERY = 20
ACCOUNT = "SIM-DDA-ORVANE-US-USD"
HOLIDAYS = {(1, 1), (7, 4), (12, 25), (11, 11)}
"""A synthetic fixed-date holiday rule for the daily history."""

DAILY_SPEC = {
    "champion": "least squares on [1, trend, Mon, Tue, Thu, Fri, month end, month start, "
    "day after a holiday], refitted every 20 business days on data known then",
    "challenger": "the same weekday last week",
    "scheduled": "payroll on the 15th and the last business day, quarterly tax, FX funding "
    "from the payroll chain: known, added back",
    "buffer": "one-sided 99% upper bound by split conformal on past errors",
    "min_train": MIN_TRAIN,
    "promotion": "the last 6 stress days (payroll and tax days, month ends, the day after a "
    "holiday) are held out of selection; the champion is used only if it is also no worse "
    "than the baseline on them, in funding shortfalls and in mean absolute error",
}


def daily_digest() -> str:
    raw = json.dumps(DAILY_SPEC, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


# ---- calendar and history ------------------------------------------------------------------------


def is_holiday(d: date) -> bool:
    return (d.month, d.day) in HOLIDAYS


def business_days(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5 and not is_holiday(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def _month_end(d: date, days: list[date]) -> bool:
    later = [x for x in days if x > d and x.month == d.month]
    return len(later) < 2


def _month_start(d: date, days: list[date]) -> bool:
    return not any(x < d and x.month == d.month and x.year == d.year for x in days)


def _after_holiday(d: date) -> bool:
    prev = d - timedelta(days=1)
    while prev.weekday() >= 5:
        prev -= timedelta(days=1)
    return is_holiday(prev)


def scheduled_for(d: date, days: list[date]) -> list[tuple[str, Decimal]]:
    """Known outflows on a business day: payroll and quarterly tax. Synthetic amounts."""
    out: list[tuple[str, Decimal]] = []
    mid = next((x for x in days if x.year == d.year and x.month == d.month and x.day >= 15), None)
    last = max((x for x in days if x.year == d.year and x.month == d.month), default=None)
    if d in (mid, last):
        out.append(("US payroll (approved register)", D("2200000.00")))
    if d.month in (1, 4, 6, 9) and d == mid:
        out.append(("Estimated tax payment (schedule)", D("3000000.00")))
    return out


@dataclass(frozen=True)
class DailyHistory:
    account: str
    days: tuple[date, ...]
    routine: tuple[Decimal, ...]
    """Net routine outflow each day: supplier payments less customer receipts."""
    scheduled: dict[date, tuple[tuple[str, Decimal], ...]]
    as_of: datetime

    @property
    def total(self) -> tuple[Decimal, ...]:
        return tuple(r + sum((a for _, a in self.scheduled.get(d, ())), D(0))
                     for d, r in zip(self.days, self.routine, strict=True))  # fmt: skip


def generate(seed: int = SEED, first: date = FIRST_DAY, last: date = LAST_ACTUAL) -> DailyHistory:
    """The synthetic daily history. Same seed, same history."""
    days = business_days(first, last + timedelta(days=40))
    rng = random.Random(seed)  # noqa: S311 - synthetic data, not security
    dow_in = (1.25, 1.05, 1.0, 0.95, 0.9)
    out: list[Decimal] = []
    hist = [d for d in days if d <= last]
    for t, d in enumerate(hist):
        growth = 1.05 ** (t / 250)
        receipts = 1_800_000 * growth * dow_in[d.weekday()]
        if _month_end(d, days):
            receipts *= 1.3
        if _after_holiday(d):
            receipts *= 1.35
        receipts *= 1 + rng.gauss(0, 0.08)
        payments = 1_500_000 * growth * (1.4 if d.weekday() == 3 else 1.0)
        if _month_start(d, days):
            payments *= 1.25
        payments *= 1 + rng.gauss(0, 0.10)
        out.append(D(round((payments - receipts) / 1000) * 1000).quantize(D("0.01")))
    sched = {d: tuple(scheduled_for(d, days)) for d in days if scheduled_for(d, days)}
    return DailyHistory(ACCOUNT, tuple(hist), tuple(out), sched,
                        datetime.fromisoformat("2027-03-03T06:00:00+00:00"))  # fmt: skip


# ---- models --------------------------------------------------------------------------------------


def _x(d: date, t: int, days: list[date]) -> list[float]:
    wd = d.weekday()
    return [1.0, t / 250, float(wd == 0), float(wd == 1), float(wd == 3), float(wd == 4),
            float(_month_end(d, days)), float(_month_start(d, days)),
            float(_after_holiday(d))]  # fmt: skip


def _fit(h: DailyHistory, upto: int, cal: list[date]) -> list[float]:
    xs = [_x(d, t, cal) for t, d in enumerate(h.days[: upto + 1])]
    ys = [float(v) for v in h.routine[: upto + 1]]
    k = len(xs[0])
    ata = [[sum(r[i] * r[j] for r in xs) + (1e-6 if i == j and i else 0.0) for j in range(k)]
           for i in range(k)]  # fmt: skip
    aty = [sum(r[i] * y for r, y in zip(xs, ys, strict=True)) for i in range(k)]
    return _solve(ata, aty)


def _q(x: float) -> Decimal:
    return D(round(x / 1000) * 1000).quantize(D("0.01"))


def upper_ratio(errors: list[Decimal], level: Decimal = UPPER) -> Decimal | None:
    """The one-sided conformal quantile of past errors (actual minus point), or None."""
    n = len(errors)
    k = math.ceil((n + 1) * float(level))
    if k > n:
        return None
    return sorted(errors)[k - 1]


@dataclass(frozen=True)
class DailyRun:
    history: DailyHistory
    scores: dict[str, UnitScore]
    in_use: str
    errors: dict[str, list[Decimal]]
    promotion: Promotion | None = None
    """B16: the champion is used only if it is not worse on held-out stress days (payroll and
    tax days, month ends, the day after a holiday) that selection never saw."""


def backtest(h: DailyHistory, model: str) -> tuple[list[BacktestPoint], list[Decimal]]:
    """One business day ahead, refitted every 20 days on what was known; the buffer at each
    deadline from errors known before it. A shortfall is a day whose actual need exceeded the
    cash the forecast left available."""
    cal = list(h.days) + business_days(h.days[-1] + timedelta(days=1),
                                       h.days[-1] + timedelta(days=40))  # fmt: skip
    pts: list[BacktestPoint] = []
    errs: list[Decimal] = []
    beta: list[float] = []
    for i in range(MIN_TRAIN, len(h.days)):
        d = h.days[i]
        if model == "champion":
            if (i - MIN_TRAIN) % REFIT_EVERY == 0:
                beta = _fit(h, i - 1, cal)
            point = _q(sum(b * x for b, x in zip(beta, _x(d, i, cal), strict=True)))
        else:
            point = h.routine[i - 5]
        known = sum((a for _, a in h.scheduled.get(d, ())), D(0))
        up = upper_ratio(errs)
        avail = (point + up + known) if up is not None else None
        actual = h.routine[i] + known
        if avail is not None:
            stress = _month_end(d, cal) or _after_holiday(d) or bool(known)
            pts.append(BacktestPoint(str(h.days[i - 1]), str(d), 1, point + known, actual,
                                     avail, None, avail, known, stress, "OVER"))  # fmt: skip
        errs.append(h.routine[i] - point)
    return pts, errs


def run(h: DailyHistory) -> DailyRun:
    scores, errors = {}, {}
    for model in ("champion", "challenger"):
        pts, errs = backtest(h, model)
        scores[model] = UnitScore(f"{h.account}:d1", 1, model, tuple(pts))
        errors[model] = errs
    held = [p for p in scores["champion"].points if p.stress][-HOLDOUT_STRESS:]
    cut = (h.days.index(date.fromisoformat(held[0].target)) - MIN_TRAIN) if held else None

    def select(c: UnitScore, b: UnitScore) -> str:
        seen = {m: e[:cut] for m, e in errors.items()}
        return choose_daily({"champion": c, "challenger": b}, seen)

    p = promote(
        scores["champion"],
        scores["challenger"],
        select,
        error=lambda u: _mae([pt.actual - pt.point for pt in u.points]).quantize(D("1")),
        metric="MAE",
    )
    return DailyRun(h, scores, p.decision, errors, p)


def choose_daily(scores: dict[str, UnitScore], errors: dict[str, list[Decimal]],
                 tolerance: Decimal | None = None) -> str:  # fmt: skip
    """The champion only where it beats the baseline on what matters for a buffer: within
    the shortfall tolerance, and needing less cash to stay there."""
    tolerance = D("0.02") if tolerance is None else tolerance
    c, b = scores["champion"], scores["challenger"]
    c_buf, b_buf = upper_ratio(errors["champion"]), upper_ratio(errors["challenger"])
    if c.sample == 0 or c_buf is None or c.shortfall_rate() > tolerance:
        return "challenger"
    if b_buf is not None and b.shortfall_rate() <= tolerance and b_buf <= c_buf:
        return "challenger"
    return "champion"


def _mae(errs: list[Decimal]) -> Decimal:
    return sum((abs(e) for e in errs), D(0)) / len(errs) if errs else D(0)


@dataclass(frozen=True)
class NextDay:
    day: date
    routine_point: Decimal
    known: tuple[tuple[str, Decimal], ...]
    point: Decimal
    upper: Decimal
    model: str
    drivers: tuple[tuple[str, Decimal], ...]


def next_day(r: DailyRun, extra: tuple[tuple[str, Decimal], ...] = ()) -> NextDay:
    """The coming business day: routine forecast, the known amounts (plus any ``extra``, such
    as FX funding from the payroll chain), and the cash to keep available."""
    h = r.history
    cal = list(h.days) + business_days(h.days[-1] + timedelta(days=1),
                                       h.days[-1] + timedelta(days=40))  # fmt: skip
    d = cal[len(h.days)]
    i = len(h.days)
    if r.in_use == "champion":
        beta = _fit(h, i - 1, cal)
        x = _x(d, i, cal)
        rp = _q(sum(b * v for b, v in zip(beta, x, strict=True)))
        names = ("level", "trend", "Monday", "Tuesday", "Thursday", "Friday", "month end",
                 "month start", "day after a holiday")  # fmt: skip
        drivers = tuple((n, _q(b * v)) for n, b, v in zip(names, beta, x, strict=True) if v)
    else:
        rp = h.routine[i - 5]
        drivers = (("same weekday last week", rp),)
    known = tuple(h.scheduled.get(d, ())) + extra
    k = sum((a for _, a in known), D(0))
    up = upper_ratio(r.errors[r.in_use]) or D(0)
    return NextDay(d, rp, known, rp + k, rp + up + k, r.in_use, drivers)


def sweep_forecast(nd: NextDay, as_of: datetime, sources: frozenset[str]) -> Forecast:
    """The forecast the sweep engine takes: point, a range whose high end is the cash to keep,
    the level, and which critical sources were present."""
    low = min(nd.point, nd.routine_point + sum((a for _, a in nd.known), D(0)))
    return Forecast(as_of, nd.point, low, nd.upper, UPPER, sources)


# ---- buffers and D14 -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Economics:
    naive_buffer: Decimal
    """The habit the interval replaces: cover the worst routine day of the last year."""
    interval_buffer: Decimal
    released: Decimal
    shortfall_days: int
    shortfall_cost: Decimal
    extra_yield: Decimal
    ratio: Decimal | None
    passes_d14: bool


def economics(r: DailyRun, fund_yield: Decimal | None = None,
              facility_rate: Decimal | None = None) -> Economics:  # fmt: skip
    """D14: the cost of shortfalls on the intraday facility against the extra yield the
    smaller buffer earned, over the backtest. Rates are synthetic (4% fund yield, 6% facility)."""
    fund_yield = D("0.040") if fund_yield is None else fund_yield
    facility_rate = D("0.060") if facility_rate is None else facility_rate
    h = r.history
    naive = max(h.routine[-250:])
    up = upper_ratio(r.errors[r.in_use]) or D(0)
    released = max(naive - up, D(0))
    pts = r.scores[r.in_use].points
    shortfall = sum((p.actual - p.hedge for p in pts if p.shortfall), D(0))
    days = D(len(pts))
    extra = (released * fund_yield * days / 360).quantize(D("1"))
    cost = (shortfall * facility_rate / 360).quantize(D("1"))
    ratio = (cost / extra).quantize(D("0.0001")) if extra else None
    return Economics(naive.quantize(D("1")), up.quantize(D("1")), released.quantize(D("1")),
                     sum(1 for p in pts if p.shortfall), cost, extra, ratio,
                     ratio is not None and ratio < D("0.25"))  # fmt: skip


def summary(r: DailyRun) -> dict[str, Any]:
    sc = r.scores[r.in_use]
    return {
        "unit": f"{r.history.account}:d1",
        "model": r.in_use,
        "deadlines": sc.sample,
        "shortfall_rate": str(sc.shortfall_rate(60)),
        "shortfall_rate_all": str(sc.shortfall_rate()),
        "stress_deadlines": len(sc.stress_points),
        "stress_rate": str(sc.stress_rate()),
    }


def sweep_input(
    r: DailyRun,
    risk: Any,
    sources: dict[str, datetime | None],
    now: datetime,
    extra: tuple[tuple[str, Decimal], ...] = (),
) -> tuple[Forecast | None, Any]:
    """The forecast the sweep engine may size from, and the unit's status. Anything but an
    active unit gives no forecast, so the sweep engine holds: automatic sizing stops."""
    status = risk.status(r.scores[r.in_use], sources, now)
    if not status.sizes:
        return None, status
    nd = next_day(r, extra)
    present = frozenset({"payroll", "tax", "fx_funding"} & {k for k, v in sources.items() if v})
    return sweep_forecast(nd, r.history.as_of, present), status


def fx_funding(
    register: Any, day: date, spot: dict[str, Decimal], entity: str = "SIM-CLI-ORVANE-US"
) -> tuple[tuple[str, Decimal], ...]:
    """Foreign-currency payroll this dollar account funds on ``day``, at its dollar cost at
    spot: a known need, passed to ``next_day`` as ``extra``. Only approved runs count."""
    out = []
    for run in register.runs:
        if (
            run.entity == entity
            and run.currency != "USD"
            and run.status == "APPROVED"
            and run.funding_cutoff.date() == day
        ):
            out.append(
                (f"FX funding {run.run_id}", _q(float(abs(run.amount) * spot[run.currency])))
            )
    return tuple(out)
