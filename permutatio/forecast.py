"""The forecasting engine for foreign exchange (FX) exposures (ORDER PERMUTATIO-10).

Section 8.4 of the charter says a forecast is never a number alone: it is a range, a point
and the drivers behind it, scored continuously against what happened. This module does that
for a group treasury's monthly foreign currency flows and payroll.

* **Two models on the same data.** The champion is a small regression on things a treasurer
  can name: trend, the annual season, the quarter-end push and the number of business days
  in the month (weekends and public holidays). The challenger is the simplest honest
  baseline: the same month last year. The champion is used only where it beats the
  challenger on the backtest; otherwise the challenger is used (8.4 rule 4).
* **Backtested at each horizon separately** (1, 3, 6 and 12 months, the hedge tenors), by
  rolling origin: each test forecast uses only the data that existed at its decision
  deadline, never anything later (rule B16, no leakage).
* **Every forecast carries an interval.** The 90% interval comes from the backtest's own
  errors at that horizon (split conformal prediction on relative errors). Until enough
  errors exist there is no interval, and a forecast with no interval sizes nothing.
* **Accuracy is measured on the side that hurts.** For a hedge, the harm is an over-hedge:
  the actual flow comes in below what was hedged. The shortfall rate counts those, and
  only those. Mean absolute percentage error and interval coverage are shown as
  diagnostics; D13 makes coverage diagnostic only.
* **Drivers and what-if.** Each champion forecast lists the contribution of each driver
  against the series' average month, and can be rerun with a changed input.

Floats are used inside the regression only; every figure leaving this module is a Decimal.

SIMULATOR, NO REAL MONEY, NOT A BANK. All history is synthetic.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from permutatio.refdata import DEFAULT_DATA_DIR

D = Decimal
HORIZONS = (1, 3, 6, 12)
"""Backtest horizons in months ahead of the last actual month; they match the hedge tenors."""
LEVEL = D("0.90")
MIN_TRAIN = 12
"""Months of history before a model is fitted: one full season."""
RIDGE = 1e-6
FEATURES = ("level", "trend", "season", "business days", "quarter end")

MODEL_SPEC = {
    "champion": "least squares on [1, t, sin, cos, business days, quarter end], ridge 1e-6",
    "challenger": "seasonal naive: the same month last year",
    "selection": "champion only where it beats the challenger at that horizon on MAPE and "
    "does not over-hedge more often",
    "interval": "split conformal on relative backtest errors at the horizon, 90% two-sided",
    "horizons": list(HORIZONS),
    "min_train": MIN_TRAIN,
    "level": str(LEVEL),
    "scheduled": "known scheduled amounts (contract installments, an HR-plan bonus) are kept "
    "apart: the models fit the routine flow only and the scheduled amount is added back, with "
    "no forecast error",
    "second_interval": "linear quantile regression (5% and 95%) on the same drivers, fitted by "
    "iteratively reweighted least squares; the hedge uses the more conservative low end of the "
    "two methods",
    "stress": "quarter-end months, December and months under 20 business days are scored apart",
    "promotion": "the last 6 stress deadlines are held out of selection; the champion is used "
    "only if it is also no worse than the challenger on them, in over-hedges and in MAPE",
}
"""The model as specified. Its digest is the version a validator signs."""


def implementation_digest(spec: dict[str, Any], *modules: str) -> str:
    parts = [json.dumps(spec, sort_keys=True, separators=(",", ":"))]
    for name in modules:
        parts.extend((name, Path(__file__).with_name(name).read_text(encoding="utf-8")))
    return "sha256:" + hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


def model_digest(spec: dict[str, Any] = MODEL_SPEC) -> str:
    return implementation_digest(spec, "forecast.py", "fx_forecast.py")


# ---- data ---------------------------------------------------------------------------------------


def month_add(month: str, n: int) -> str:
    y, m = (int(x) for x in month.split("-"))
    k = y * 12 + (m - 1) + n
    return f"{k // 12}-{k % 12 + 1:02d}"


def months_between(a: str, b: str) -> int:
    ya, ma = (int(x) for x in a.split("-"))
    yb, mb = (int(x) for x in b.split("-"))
    return (yb - ya) * 12 + (mb - ma)


@dataclass(frozen=True)
class Series:
    key: str
    entity: str
    currency: str
    kind: str
    """FLOW or PAYROLL."""
    item: str
    calendar: str
    months: tuple[str, ...]
    actuals: tuple[Decimal, ...]
    scheduled: tuple[tuple[str, Decimal, str], ...] = ()
    """ORDER 11: known amounts by month (signed like the flow) and what they are."""

    @property
    def sign(self) -> int:
        return 1 if sum(self.actuals, D(0)) >= 0 else -1

    def known(self, month: str) -> Decimal:
        """The magnitude scheduled in a month: known in advance, never forecast."""
        return sum((abs(a) for m, a, _ in self.scheduled if m == month), D(0))

    def routine(self) -> Series:
        """The flow with its scheduled amounts taken out: what the models learn from."""
        return replace(self, actuals=tuple(
            (abs(a) - self.known(m)) * self.sign for m, a in zip(self.months, self.actuals,
                                                                  strict=True)),
            scheduled=())  # fmt: skip


@dataclass(frozen=True)
class History:
    version: str
    last_actual_month: str
    sources: dict[str, dict[str, str]]
    business_days: dict[str, dict[str, int]]
    series: tuple[Series, ...]

    @classmethod
    def load(
        cls, data_dir: Path = DEFAULT_DATA_DIR, name: str = "fx_history_orvane.json"
    ) -> History:
        doc: dict[str, Any] = json.loads((data_dir / name).read_text(encoding="utf-8"))
        return cls.from_doc(doc)

    @classmethod
    def from_doc(cls, doc: dict[str, Any]) -> History:
        return cls(
            doc["version"], doc["last_actual_month"], doc["sources"],
            {c: {m: int(v) for m, v in days.items()} for c, days in doc["business_days"].items()},
            tuple(Series(s["key"], s["entity"], s["currency"], s["kind"], s["item"], s["calendar"],
                         tuple(o["month"] for o in s["history"]),
                         tuple(D(o["actual"]) for o in s["history"]),
                         tuple((x["month"], D(x["amount"]), x["item"])
                               for x in s.get("scheduled", [])))
                  for s in doc["series"]),
        )  # fmt: skip

    def source_age(self, name: str, now: datetime) -> Any:
        src = self.sources.get(name)
        return None if src is None else now - datetime.fromisoformat(src["as_of"])


@dataclass(frozen=True)
class PayrollRun:
    run_id: str
    entity: str
    currency: str
    month: str
    pay_date: date
    funding_cutoff: datetime
    amount: Decimal
    status: str
    item: str


@dataclass(frozen=True)
class PayrollRegister:
    version: str
    as_of: datetime
    runs: tuple[PayrollRun, ...]

    @classmethod
    def load(
        cls, data_dir: Path = DEFAULT_DATA_DIR, name: str = "payroll_orvane.json"
    ) -> PayrollRegister | None:
        """The register, or None if the file has not landed (a critical source, rule B16)."""
        path = data_dir / name
        if not path.exists():
            return None
        doc: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            doc["version"], datetime.fromisoformat(doc["as_of"]),
            tuple(PayrollRun(r["run_id"], r["entity"], r["currency"], r["month"],
                             date.fromisoformat(r["pay_date"]),
                             datetime.fromisoformat(r["funding_cutoff"]).replace(
                                 tzinfo=ZoneInfo(r["funding_cutoff_tz"])),
                             D(r["amount"]), r["status"], r["item"])
                  for r in doc["runs"]),
        )  # fmt: skip


# ---- models --------------------------------------------------------------------------------------


def _x(series: Series, month: str, days: dict[str, int]) -> list[float]:
    t = months_between(series.months[0], month)
    moy = int(month[5:7])
    return [
        1.0,
        float(t),
        math.sin(2 * math.pi * moy / 12),
        math.cos(2 * math.pi * moy / 12),
        float(days[month]),
        1.0 if moy in (3, 6, 9, 12) else 0.0,
    ]


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting: small, explicit and deterministic."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[piv] = m[piv], m[col]
        if abs(m[col][col]) < 1e-12:
            continue
        for r in range(n):
            if r != col:
                f = m[r][col] / m[col][col]
                m[r] = [m[r][k] - f * m[col][k] for k in range(n + 1)]
    return [m[i][n] / m[i][i] if abs(m[i][i]) >= 1e-12 else 0.0 for i in range(n)]


class Fitted(Protocol):
    name: str

    def predict(self, month: str) -> float: ...

    def drivers(self, month: str) -> tuple[tuple[str, Decimal], ...]: ...


@dataclass(frozen=True)
class Champion:
    """Least squares on the named drivers, fitted to the magnitude of the flow."""

    name = "champion"
    series: Series
    days: dict[str, int]
    beta: tuple[float, ...]
    mean_x: tuple[float, ...]

    @classmethod
    def fit(cls, series: Series, upto: int, days: dict[str, int]) -> Champion:
        xs = [_x(series, m, days) for m in series.months[: upto + 1]]
        ys = [abs(float(v)) for v in series.actuals[: upto + 1]]
        k = len(xs[0])
        scale = [max(1.0, max(abs(x[j]) for x in xs)) for j in range(k)]
        xn = [[x[j] / scale[j] for j in range(k)] for x in xs]
        ata = [[sum(r[i] * r[j] for r in xn) + (RIDGE if i == j and i else 0.0) for j in range(k)]
               for i in range(k)]  # fmt: skip
        aty = [sum(r[i] * y for r, y in zip(xn, ys, strict=True)) for i in range(k)]
        bn = _solve(ata, aty)
        beta = tuple(bn[j] / scale[j] for j in range(k))
        mean_x = tuple(sum(x[j] for x in xs) / len(xs) for j in range(k))
        return cls(series, days, beta, mean_x)

    def predict(self, month: str) -> float:
        return max(0.0, sum(b * x for b, x in zip(self.beta, _x(self.series, month, self.days),
                                                  strict=True)))  # fmt: skip

    def drivers(self, month: str) -> tuple[tuple[str, Decimal], ...]:
        x, b, mx = _x(self.series, month, self.days), self.beta, self.mean_x
        level = sum(bi * mi for bi, mi in zip(b, mx, strict=True))
        parts = [
            ("level", level),
            ("trend", b[1] * (x[1] - mx[1])),
            ("season", b[2] * (x[2] - mx[2]) + b[3] * (x[3] - mx[3])),
            ("business days", b[4] * (x[4] - mx[4])),
            ("quarter end", b[5] * (x[5] - mx[5])),
        ]
        return tuple((n, D(round(v)).quantize(D("1"))) for n, v in parts)


@dataclass(frozen=True)
class Challenger:
    """The same month last year; the last value when there is no last year."""

    name = "challenger"
    series: Series
    upto: int

    @classmethod
    def fit(cls, series: Series, upto: int, days: dict[str, int]) -> Challenger:
        return cls(series, upto)

    def predict(self, month: str) -> float:
        ago = month_add(month, -12)
        seen = self.series.months[: self.upto + 1]
        if ago in seen:
            return abs(float(self.series.actuals[seen.index(ago)]))
        return abs(float(self.series.actuals[self.upto]))

    def drivers(self, month: str) -> tuple[tuple[str, Decimal], ...]:
        return (("same month last year", D(round(self.predict(month))).quantize(D("1"))),)


MODELS: dict[str, Any] = {"champion": Champion, "challenger": Challenger}


def _quantile_beta(xs: list[list[float]], ys: list[float], tau: float,
                   iters: int = 60) -> list[float]:  # fmt: skip
    """Linear quantile regression by iteratively reweighted least squares."""
    k = len(xs[0])
    eps = max(1.0, 1e-4 * sum(abs(y) for y in ys) / len(ys))
    w = [1.0] * len(ys)
    beta = [0.0] * k
    for _ in range(iters):
        ata = [
            [
                sum(wi * r[i] * r[j] for wi, r in zip(w, xs, strict=True))
                + (RIDGE if i == j and i else 0.0)
                for j in range(k)
            ]
            for i in range(k)
        ]
        aty = [sum(wi * r[i] * y for wi, r, y in zip(w, xs, ys, strict=True)) for i in range(k)]
        beta = _solve(ata, aty)
        res = [
            y - sum(b * x for b, x in zip(beta, r, strict=True))
            for r, y in zip(xs, ys, strict=True)
        ]
        w = [(tau if e >= 0 else 1 - tau) / max(abs(e), eps) for e in res]
    return beta


@dataclass(frozen=True)
class QuantileBand:
    """The 5% and 95% quantiles of the flow, regressed on the same drivers (ORDER 11)."""

    series: Series
    days: dict[str, int]
    lo: tuple[float, ...]
    hi: tuple[float, ...]
    scale: tuple[float, ...]

    @classmethod
    def fit(cls, series: Series, upto: int, days: dict[str, int]) -> QuantileBand:
        xs = [_x(series, m, days) for m in series.months[: upto + 1]]
        ys = [abs(float(v)) for v in series.actuals[: upto + 1]]
        k = len(xs[0])
        scale = tuple(max(1.0, max(abs(x[j]) for x in xs)) for j in range(k))
        xn = [[x[j] / scale[j] for j in range(k)] for x in xs]
        alpha = float((1 - LEVEL) / 2)
        return cls(series, days, tuple(_quantile_beta(xn, ys, alpha)),
                   tuple(_quantile_beta(xn, ys, 1 - alpha)), scale)  # fmt: skip

    def predict(self, month: str) -> tuple[float, float]:
        x = [v / s for v, s in zip(_x(self.series, month, self.days), self.scale, strict=True)]
        lo = sum(b * v for b, v in zip(self.lo, x, strict=True))
        hi = sum(b * v for b, v in zip(self.hi, x, strict=True))
        return max(0.0, min(lo, hi)), max(0.0, lo, hi)


# ---- backtest ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class BacktestPoint:
    origin: str
    """The last actual month known at the decision deadline."""
    target: str
    horizon: int
    point: Decimal
    actual: Decimal
    hedge: Decimal
    """What the policy's middle ratio would have hedged from this forecast."""
    low: Decimal | None
    high: Decimal | None
    """The interval as it stood at the deadline, from errors already known then."""
    scheduled: Decimal = D(0)
    """ORDER 11: the known part of the target month, added to the routine forecast."""
    stress: bool = False
    """ORDER 11: a quarter-end month, December, or a month under 20 business days."""
    side: str = "UNDER"
    """ORDER 12: which side hurts. UNDER (a hedge): the actual came in below ``hedge``. OVER
    (a cash buffer): the actual need came in above ``hedge``, the cash left available."""

    @property
    def shortfall(self) -> bool:
        """The side that hurts: an over-hedge for FX, a funding shortfall for a sweep."""
        return self.actual > self.hedge if self.side == "OVER" else self.actual < self.hedge

    @property
    def covered(self) -> bool | None:
        if self.low is None or self.high is None:
            return None
        return self.low <= self.actual <= self.high


def _q(x: float) -> Decimal:
    return D(round(x / 1000) * 1000).quantize(D("0.01"))


def interval_ratios(
    errors: list[Decimal], level: Decimal = LEVEL
) -> tuple[Decimal, Decimal] | None:
    """Split conformal quantiles of relative errors (actual / point - 1). None until there are
    enough errors for a finite two-sided interval at this level."""
    n = len(errors)
    alpha = (1 - level) / 2
    k_lo = math.floor((n + 1) * float(alpha))
    k_hi = math.ceil((n + 1) * float(1 - alpha))
    if k_lo < 1 or k_hi > n:
        return None
    s = sorted(errors)
    return s[k_lo - 1], s[k_hi - 1]


def min_errors_for_interval(level: Decimal = LEVEL) -> int:
    n = 1
    while interval_ratios([D(0)] * n, level) is None:
        n += 1
    return n


def backtest(series: Series, model: str, horizon: int, days: dict[str, int],
             hedge_ratio: Decimal, separate: bool = True) -> list[BacktestPoint]:  # fmt: skip
    """Rolling origin: fit on what was known at each deadline, forecast ``horizon`` ahead."""
    cls = MODELS[model]
    train = series.routine() if separate and series.scheduled else series
    out: list[BacktestPoint] = []
    for o in range(MIN_TRAIN - 1, len(series.months) - horizon):
        fitted = cls.fit(train, o, days)
        target = series.months[o + horizon]
        known_amt = series.known(target) if train is not series else D(0)
        routine_pt = _q(fitted.predict(target))
        point = routine_pt + known_amt
        actual = abs(series.actuals[o + horizon])
        errs = [
            _routine_error(p)
            for p in out
            if p.point - p.scheduled and months_between(p.target, series.months[o]) >= 0
        ]
        r = interval_ratios(errs)
        low = _q(float(routine_pt * (1 + r[0]))) + known_amt if r else None
        high = _q(float(routine_pt * (1 + r[1]))) + known_amt if r else None
        out.append(BacktestPoint(series.months[o], target, horizon, point, actual,
                                 (point * hedge_ratio).quantize(D("0.01")), low, high, known_amt,
                                 is_stress(target, days)))  # fmt: skip
    return out


def _routine_error(p: BacktestPoint) -> Decimal:
    """The relative error of the routine part only: scheduled amounts carry none."""
    return (p.actual - p.scheduled) / (p.point - p.scheduled) - 1


def is_stress(month: str, days: dict[str, int]) -> bool:
    """Quarter end, December, or a short month: the conditions B16 asks to score apart."""
    return int(month[5:7]) in (3, 6, 9, 12) or days.get(month, 21) < 20


@dataclass(frozen=True)
class UnitScore:
    """One monitoring unit: a series at one horizon, scored under one model."""

    series: str
    horizon: int
    model: str
    points: tuple[BacktestPoint, ...]

    spec_digest: str = ""
    payroll_series: bool = True

    @property
    def sample(self) -> int:
        return len(self.points)

    @property
    def shortfalls(self) -> int:
        return sum(1 for p in self.points if p.shortfall)

    def shortfall_rate(self, window: int | None = None) -> Decimal:
        pts = self.points[-window:] if window else self.points
        if not pts:
            return D(0)
        return (D(sum(1 for p in pts if p.shortfall)) / len(pts)).quantize(D("0.0001"))

    def only(self, keep: Callable[[BacktestPoint], bool]) -> UnitScore:
        return replace(self, points=tuple(p for p in self.points if keep(p)))

    @property
    def stress_points(self) -> tuple[BacktestPoint, ...]:
        return tuple(p for p in self.points if p.stress)

    def stress_rate(self) -> Decimal:
        pts = self.stress_points
        if not pts:
            return D(0)
        return (D(sum(1 for p in pts if p.shortfall)) / len(pts)).quantize(D("0.0001"))

    @property
    def mape(self) -> Decimal:
        errs = [abs(p.actual - p.point) / abs(p.actual) for p in self.points if p.actual]
        return (sum(errs, D(0)) / len(errs)).quantize(D("0.0001")) if errs else D(0)

    @property
    def coverage(self) -> Decimal | None:
        flags = [p.covered for p in self.points if p.covered is not None]
        return (D(sum(flags)) / len(flags)).quantize(D("0.0001")) if flags else None

    def clean_run(self) -> int:
        """Consecutive deadlines, most recent first, without a shortfall."""
        n = 0
        for p in reversed(self.points):
            if p.shortfall:
                break
            n += 1
        return n


# ---- forecasts -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class FxForecast:
    series: str
    entity: str
    currency: str
    kind: str
    item: str
    month: str
    months_out: int
    """Months from the decision month (the month after the last actual)."""
    horizon: int
    """The backtest horizon that judges it: the smallest tested horizon at or beyond it."""
    point: Decimal
    low: Decimal | None
    high: Decimal | None
    """Signed like the flow. ``low`` is the smaller magnitude: the amount the flow is expected,
    at the stated level, to reach at least."""
    level: Decimal
    model: str
    drivers: tuple[tuple[str, Decimal], ...]
    errors_behind_interval: int
    scheduled: Decimal = D(0)
    """ORDER 11: the known part of the month (magnitude), already inside ``point``."""
    conformal: tuple[Decimal, Decimal] | None = None
    quantile: tuple[Decimal, Decimal] | None = None
    """ORDER 11: the two interval methods' (low, high) magnitudes; ``low``/``high`` take the
    more conservative of the two."""

    def payload(self) -> dict[str, Any]:
        return {"series": self.series, "entity": self.entity, "currency": self.currency,
                "kind": self.kind, "item": self.item, "month": self.month,
                "months_out": self.months_out, "horizon": self.horizon,
                "point": str(self.point), "low": None if self.low is None else str(self.low),
                "high": None if self.high is None else str(self.high), "level": str(self.level),
                "model": self.model,
                "drivers": [[n, str(v)] for n, v in self.drivers],
                "errors_behind_interval": self.errors_behind_interval,
                "scheduled": str(self.scheduled)}  # fmt: skip


def horizon_for(steps_ahead: int) -> int | None:
    return next((h for h in HORIZONS if h >= steps_ahead), None)


@dataclass(frozen=True)
class SeriesRun:
    series: Series
    scores: dict[tuple[str, int], UnitScore]
    """(model, horizon) -> score."""
    in_use: dict[int, str]
    """horizon -> the model used there: the champion only where it beats the challenger."""
    forecasts: tuple[FxForecast, ...]
    blended: dict[int, UnitScore] | None = None
    """ORDER 11: for a series with scheduled amounts, the in-use model scored as if they were
    not separated, so the value of separating them is measured, not asserted."""
    promotion: dict[int, Promotion] | None = None
    """ORDER 12: horizon -> the promotion test on held-out stress cases."""


def choose(champion: UnitScore, challenger: UnitScore) -> str:
    """The champion must beat the baseline: lower error and no more over-hedges."""
    if champion.sample == 0:
        return "challenger"
    better = champion.mape < challenger.mape and champion.shortfalls <= challenger.shortfalls
    return "champion" if better else "challenger"


HOLDOUT_STRESS = 6
"""ORDER 12 (B16): the most recent stress deadlines are held out of model selection. The
champion is promoted only if it is not worse than the baseline on them."""


@dataclass(frozen=True)
class Promotion:
    """Why one unit uses the model it uses, published with the unit."""

    unit: str
    horizon: int
    selected: str
    """The choice on the selection data, with the held-out cases removed."""
    held_out: tuple[str, ...]
    """The decision deadlines (target periods) held out: stress cases neither model was
    chosen on."""
    champion_shortfalls: int
    challenger_shortfalls: int
    champion_error: Decimal
    challenger_error: Decimal
    metric: str
    """MAPE for monthly FX units, mean absolute error for the daily cash unit."""
    decision: str
    reason: str


def promote(
    champion: UnitScore,
    challenger: UnitScore,
    select: Callable[[UnitScore, UnitScore], str],
    k: int = HOLDOUT_STRESS,
    error: Callable[[UnitScore], Decimal] | None = None,
    metric: str = "MAPE",
) -> Promotion:
    """Choose on everything except the last ``k`` stress deadlines, then test the choice on
    them. With no untouched stress case the champion cannot be promoted."""
    held = {(p.origin, p.target) for p in [p for p in champion.points if p.stress][-k:]}

    def kept(p: BacktestPoint) -> bool:
        return (p.origin, p.target) not in held

    sel = select(champion.only(kept), challenger.only(kept))
    hc = champion.only(lambda p: not kept(p))
    hb = challenger.only(lambda p: not kept(p))
    err = error or (lambda u: u.mape)
    ec, eb = err(hc), err(hb)
    if not held:
        decision, reason = "challenger", "no untouched stress cases to test the champion on"
    elif sel != "champion":
        decision, reason = "challenger", "the baseline wins on the selection data"
    elif hc.shortfalls > hb.shortfalls:
        decision, reason = "challenger", "more shortfalls than the baseline on held-out stress"
    elif ec > eb:
        decision, reason = "challenger", "larger error than the baseline on held-out stress"
    else:
        decision, reason = (
            "champion",
            f"not worse than the baseline on {len(held)} held-out stress cases",
        )
    return Promotion(
        champion.series, champion.horizon, sel, tuple(sorted(t for _, t in held)),
        hc.shortfalls, hb.shortfalls, ec, eb, metric, decision, reason,
    )  # fmt: skip


def run_series(
    series: Series,
    days: dict[str, int],
    hedge_ratio_at: Any,
    months_ahead: int = 11,
    overrides: dict[str, Any] | None = None,
) -> SeriesRun:
    """Backtest both models at each horizon, choose per horizon, forecast the coming months.

    ``hedge_ratio_at(months_out)`` gives the policy's middle ratio for a forecast that far
    out; it sets the hedge each backtest decision would have placed. ``overrides`` changes an
    input for a what-if (``business_days`` by month, or ``scale``)."""
    scores: dict[tuple[str, int], UnitScore] = {}
    in_use: dict[int, str] = {}
    promotion: dict[int, Promotion] = {}
    blended: dict[int, UnitScore] | None = {} if series.scheduled else None
    digest = model_digest()
    for h in HORIZONS:
        ratio = hedge_ratio_at(max(h - 1, 1))
        for name in MODELS:
            scores[(name, h)] = UnitScore(
                series.key,
                h,
                name,
                tuple(backtest(series, name, h, days, ratio)),
                digest,
                series.kind == "PAYROLL",
            )
        promotion[h] = promote(scores[("champion", h)], scores[("challenger", h)], choose)
        in_use[h] = promotion[h].decision
        if blended is not None:
            blended[h] = UnitScore(
                series.key,
                h,
                in_use[h],
                tuple(backtest(series, in_use[h], h, days, ratio, separate=False)),
                digest,
                series.kind == "PAYROLL",
            )
    ov = overrides or {}
    fdays = {**days, **ov.get("business_days", {})}
    last = len(series.months) - 1
    train = series.routine() if series.scheduled else series
    fitted = {name: MODELS[name].fit(train, last, fdays) for name in MODELS}
    qr = QuantileBand.fit(train, last, fdays)
    out: list[FxForecast] = []
    for m in range(1, months_ahead + 1):
        ahead = m + 1
        hz = horizon_for(ahead)
        if hz is None:
            continue
        month = month_add(series.months[-1], ahead)
        model = in_use[hz]
        f = fitted[model]
        scale = float(ov.get("scale", 1))
        known_amt = series.known(month) if train is not series else D(0)
        routine_pt = _q(f.predict(month) * scale)
        point = routine_pt + known_amt
        errs = [_routine_error(p) for p in scores[(model, hz)].points if p.point - p.scheduled]
        r = interval_ratios(errs)
        conf = ((max(_q(float(routine_pt * (1 + r[0]))), D(0)) + known_amt,
                 _q(float(routine_pt * (1 + r[1]))) + known_amt) if r else None)  # fmt: skip
        ql, qh = qr.predict(month)
        quant = (max(_q(ql * scale), D(0)) + known_amt, _q(qh * scale) + known_amt)
        lo = min(conf[0], quant[0]) if conf else None
        hi = max(conf[1], quant[1]) if conf else None
        drivers = f.drivers(month) + ((("scheduled", known_amt),) if known_amt else ())
        s = series.sign
        out.append(FxForecast(
            series.key, series.entity, series.currency, series.kind, series.item, month, m, hz,
            point * s, None if lo is None else lo * s, None if hi is None else hi * s,
            LEVEL, model, drivers, len(errs), known_amt, conf, quant,
        ))  # fmt: skip
    return SeriesRun(series, scores, in_use, tuple(out), blended, promotion)


def top_drivers(f: FxForecast, n: int = 3) -> list[tuple[str, Decimal]]:
    """The largest contributions after the series' average month (the level)."""
    rest = [d for d in f.drivers if d[0] != "level"]
    return sorted(rest, key=lambda d: (-abs(d[1]), d[0]))[:n]
