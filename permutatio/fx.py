"""Corporate foreign exchange risk: exposures, hedging and its controls (ORDER PERMUTATIO-8).

A group treasury (Orvane Industries Group, fictional) manages its own currency risk:

1. **Exposure view by entity and currency.** Monetary balances and intercompany
   positions in a currency other than the entity's functional currency (balance sheet
   exposure, remeasured through earnings), and forecast foreign currency revenue and
   costs by month (cash flow exposure). The view is only as good as the forecast, so
   forecast accuracy is measured from history and an unreliable forecast caps how much
   of it may be hedged.
2. **Options per exposure:** net it against an offsetting flow, hedge it with a forward,
   or accept it. Each option states its cost, its accounting effect and how much risk
   it removes under the policy's adverse move.
3. **Proposals** sized inside the policy's hedge ratio bands, priced with the cheapest
   eligible counterparty (an executed ISDA master agreement; a CSA, the collateral
   annex, where the tenor needs one; headroom under its limit).
4. **Segregated duties.** The FX agent proposes. The treasurer approves the exact
   proposal. Technical accounting designates a cash flow hedge before it is traded. A
   different person, the trader, executes. A fourth person, operations, confirms the
   trade against the counterparty's confirmation. Every step is recorded.
5. **Monthly report:** exposures and hedge ratios against the bands, trades marked to
   market, forecast accuracy, unconfirmed trades and confirmation breaks.

Accounting notes summarise ASC 830 (foreign currency matters) and ASC 815 (derivatives
and hedging) as commonly applied. They are design guidance to verify with technical
accounting and the current standards, not accounting advice.

SIMULATOR, NO REAL MONEY, NOT A BANK. Rates are synthetic, not market data.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any

from permutatio.errors import PermutatioError
from permutatio.ledger import EventStore
from permutatio.money import ENABLED_CURRENCIES, Currency
from permutatio.rails import Disposition
from permutatio.refdata import DEFAULT_DATA_DIR
from permutatio.release import AuthorityError, Directory

D = Decimal
TENORS = (1, 3, 6, 12)
ROUND_TO = D("100000")
"""Proposals are sized in round lots of 100,000 of the foreign currency. POLICY."""

ACCOUNTING = {
    ("BALANCE_SHEET", "HEDGE"): (
        "Economic hedge, no designation needed: the balance is remeasured through earnings "
        "(ASC 830) and the forward's fair value change also goes through earnings, so the two "
        "largely offset each period."
    ),
    ("BALANCE_SHEET", "ACCEPT"): (
        "The balance is remeasured at each period end and the gain or loss goes straight to "
        "earnings (ASC 830)."
    ),
    ("FORECAST", "HEDGE"): (
        "Cash flow hedge (ASC 815): designate and document at inception, before the trade. The "
        "forward's change in value is held in other comprehensive income until the forecast sale "
        "or purchase affects earnings. Undesignated, it would hit earnings each period while the "
        "forecast does not."
    ),
    ("FORECAST", "ACCEPT"): (
        "No entry until the transaction happens; then it is booked at the rate of the day, so "
        "margin moves with the rate."
    ),
    ("ANY", "NET"): (
        "Offsetting flows in the same currency and entity cancel before any trade: no "
        "derivative, no hedge accounting, no cost."
    ),
}
"""Design guidance, to verify with technical accounting and the current standards."""


class FxError(PermutatioError):
    """An FX action that is not allowed or not well formed."""


class Kind(StrEnum):
    BALANCE_SHEET = "BALANCE_SHEET"
    FORECAST = "FORECAST"


class Direction(StrEnum):
    SELL = "SELL"
    """Sell the foreign currency forward (the entity is long it)."""
    BUY = "BUY"
    """Buy the foreign currency forward (the entity is short it)."""


# ---- the book ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Market:
    as_of: datetime
    source: str
    spot: dict[str, Decimal]
    """US dollars per unit of each currency."""
    points: dict[str, dict[int, Decimal]]
    """Forward points in US dollars per unit, by tenor in months."""

    def usd(self, ccy: str, months: int = 0) -> Decimal:
        if months <= 0:
            return self.spot[ccy]
        tenor = next((t for t in TENORS if t >= months), None)
        if tenor is None:
            raise FxError(f"no forward points beyond {TENORS[-1]} months")
        return self.spot[ccy] + self.points[ccy][tenor]

    def cross(self, foreign: str, functional: str, months: int = 0) -> Decimal:
        """Units of the functional currency per unit of the foreign currency."""
        return self.usd(foreign, months) / self.usd(functional, months)

    def moved(self, by: dict[str, Decimal], minutes: int) -> Market:
        """The same market with spot moved by a fraction per currency (for reports and tests)."""
        spot = {c: (v * (1 + by.get(c, D(0)))) for c, v in self.spot.items()}
        return Market(self.as_of + timedelta(minutes=minutes), self.source, spot, self.points)


@dataclass(frozen=True)
class Counterparty:
    id: str
    name: str
    isda: str
    csa: bool
    limit_usd: Decimal
    spread_bps: Decimal


@dataclass(frozen=True)
class Band:
    kind: Kind
    from_month: int
    to_month: int
    min: Decimal
    max: Decimal


@dataclass(frozen=True)
class Policy:
    id: str
    version: int
    approved_by: str
    materiality_usd: Decimal
    adverse_move: Decimal
    max_tenor_months: int
    instruments: tuple[str, ...]
    bands: tuple[Band, ...]
    forecast_error_tolerance: Decimal
    unreliable_forecast_max_ratio: Decimal
    csa_required_over_months: int
    market_data_max_age_minutes: int
    proposers: frozenset[str]
    approvers: frozenset[str]
    traders: frozenset[str]
    confirmers: frozenset[str]
    designators: frozenset[str]
    forecast_max_age_hours: int = 24
    """ORDER 10: a proposal sized on a forecast older than this holds at the trade."""
    model_id: str = ""
    """ORDER 10: the forecasting model the policy allows to size hedges."""
    naive_buffer_ratio: Decimal = D("0.20")
    """ORDER 11: the rule of thumb an interval replaces when sizing a cash buffer (synthetic)."""

    @property
    def version_id(self) -> str:
        return f"{self.id} v{self.version}"

    def band(self, kind: Kind, months: int) -> Band | None:
        return next(
            (b for b in self.bands if b.kind is kind and b.from_month <= months <= b.to_month), None
        )


@dataclass(frozen=True)
class FxBook:
    version: str
    group: str
    reporting: str
    entities: dict[str, dict[str, str]]
    market: Market
    balances: tuple[dict[str, str], ...]
    intercompany: tuple[dict[str, str], ...]
    forecasts: tuple[dict[str, str], ...]
    history: tuple[dict[str, str], ...]
    counterparties: dict[str, Counterparty]
    policy: Policy

    @classmethod
    def load(cls, data_dir: Path = DEFAULT_DATA_DIR) -> FxBook:
        doc: dict[str, Any] = json.loads((data_dir / "fx_orvane.json").read_text(encoding="utf-8"))
        m = doc["market"]
        market = Market(
            datetime.fromisoformat(m["as_of"]), m["source"],
            {c: D(v) for c, v in m["spot_usd_per_unit"].items()},
            {c: {int(t): D(v) for t, v in pts.items()}
             for c, pts in m["forward_points_usd_per_unit"].items()},
        )  # fmt: skip
        p = doc["policy"]
        policy = Policy(
            p["id"], int(p["version"]), p["approved_by"], D(p["materiality_usd"]),
            D(p["adverse_move"]), int(p["max_tenor_months"]), tuple(p["instruments"]),
            tuple(Band(Kind(b["kind"]), int(b["from_month"]), int(b["to_month"]), D(b["min"]),
                       D(b["max"])) for b in p["bands"]),
            D(p["forecast_error_tolerance"]), D(p["unreliable_forecast_max_ratio"]),
            int(p["csa_required_over_months"]), int(p["market_data_max_age_minutes"]),
            frozenset(p["proposers"]), frozenset(p["approvers"]), frozenset(p["traders"]),
            frozenset(p["confirmers"]), frozenset(p["designators"]),
            int(p.get("forecast_max_age_hours", 24)), p.get("model", ""),
            D(p.get("naive_buffer_ratio", "0.20")),
        )  # fmt: skip
        return cls(
            doc["version"], doc["group"], doc["reporting_currency"],
            {e["id"]: e for e in doc["entities"]}, market, tuple(doc["balances"]),
            tuple(doc["intercompany"]), tuple(doc["forecasts"]), tuple(doc["forecast_history"]),
            {c["id"]: Counterparty(c["id"], c["name"], c["isda"], bool(c["csa"]),
                                   D(c["limit_usd"]), D(c["spread_bps"]))
             for c in doc["counterparties"]},
            policy,
        )  # fmt: skip


# ---- exposures -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Exposure:
    exposure_id: str
    entity: str
    functional: str
    currency: str
    kind: Kind
    month: str | None
    months_out: int
    amount: Decimal
    """Net, in the foreign currency. Positive: long (receivable, revenue). Negative: short."""
    gross_in: Decimal
    gross_out: Decimal
    usd: Decimal
    """Signed US dollar equivalent at spot, for reporting."""
    sources: tuple[str, ...]
    enabled: bool
    """Both currencies are enabled products (B28). A disabled exposure is reported, never traded."""
    forecast: dict[str, Any] | None = None
    """ORDER 10: the model or payroll register row behind a forecast exposure, when there is one."""
    value_date: date | None = None
    """ORDER 10: a fixed settlement date (a payroll funding cut-off), when the flow has one."""


def _months_between(as_of: date, month: str) -> int:
    y, m = (int(x) for x in month.split("-"))
    return (y - as_of.year) * 12 + (m - as_of.month)


def _month_end(month: str) -> date:
    y, m = (int(x) for x in month.split("-"))
    first_next = date(y + (m == 12), m % 12 + 1, 1)
    return first_next - timedelta(days=1)


def exposures(book: FxBook, market: Market | None = None) -> list[Exposure]:
    """Every exposure, netted by entity, currency, kind and month. Functional currency is never
    an exposure."""
    mk = market or book.market
    rows: dict[tuple[str, str, Kind, str | None], list[tuple[Decimal, str]]] = {}

    def add(entity: str, ccy: str, kind: Kind, month: str | None, amt: Decimal, src: str) -> None:
        if ccy == book.entities[entity]["functional"]:
            return
        rows.setdefault((entity, ccy, kind, month), []).append((amt, src))

    for b in book.balances:
        add(b["entity"], b["currency"], Kind.BALANCE_SHEET, None, D(b["amount"]), b["item"])
    for ic in book.intercompany:
        amt, item = D(ic["amount"]), f"{ic['item']} (intercompany)"
        add(ic["lender"], ic["currency"], Kind.BALANCE_SHEET, None, amt, item)
        add(ic["borrower"], ic["currency"], Kind.BALANCE_SHEET, None, -amt, item)
    for f in book.forecasts:
        add(f["entity"], f["currency"], Kind.FORECAST, f["month"], D(f["amount"]), f["item"])

    enabled = {c.value for c in ENABLED_CURRENCIES}
    basis: dict[tuple[str, str, Kind, str | None], list[dict[str, Any]]] = {}
    for f in book.forecasts:
        if "basis" in f:
            basis.setdefault((f["entity"], f["currency"], Kind.FORECAST, f["month"]), []).append(f)
    out = []
    for (entity, ccy, kind, month), parts in sorted(rows.items(), key=lambda kv: str(kv[0])):
        functional = book.entities[entity]["functional"]
        net = sum((a for a, _ in parts), D(0))
        rows_behind = basis.get((entity, ccy, kind, month), [])
        fc = rows_behind[0] if len(rows_behind) == 1 and len(parts) == 1 else None
        prefix = "BS" if kind is Kind.BALANCE_SHEET else "FC"
        out.append(Exposure(
            f"{prefix}:{entity}:{ccy}" + (f":{month}" if month else ""), entity, functional, ccy,
            kind, month, _months_between(mk.as_of.date(), month) if month else 0, net,
            sum((a for a, _ in parts if a > 0), D(0)), sum((a for a, _ in parts if a < 0), D(0)),
            (net * mk.usd(ccy)).quantize(D("0.01")), tuple(s for _, s in parts),
            ccy in enabled and functional in enabled, fc,
            date.fromisoformat(fc["value_date"]) if fc and fc.get("value_date") else None,
        ))  # fmt: skip
    return out


@dataclass(frozen=True)
class Accuracy:
    entity: str
    currency: str
    mean_abs_error: Decimal
    months: int
    reliable: bool


def forecast_accuracy(book: FxBook) -> dict[tuple[str, str], Accuracy]:
    """Mean absolute percentage error of past forecasts, by entity and currency."""
    groups: dict[tuple[str, str], list[Decimal]] = {}
    for h in book.history:
        f, a = D(h["forecast"]), D(h["actual"])
        if f == 0:
            continue
        groups.setdefault((h["entity"], h["currency"]), []).append(abs(a - f) / abs(f))
    tol = book.policy.forecast_error_tolerance
    return {
        k: Accuracy(k[0], k[1], (sum(v, D(0)) / len(v)).quantize(D("0.0001")), len(v),
                    (sum(v, D(0)) / len(v)) <= tol)
        for k, v in groups.items()
    }  # fmt: skip


# ---- options and proposals -----------------------------------------------------------------------


@dataclass(frozen=True)
class Option:
    kind: str
    """NET, HEDGE or ACCEPT."""
    within_policy: bool
    amount: Decimal
    cost_functional: Decimal
    """Positive is a cost, negative a pick-up, in the entity's functional currency."""
    cost_usd: Decimal
    risk_before_usd: Decimal
    risk_after_usd: Decimal
    accounting: str
    note: str


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    exposure_id: str
    entity: str
    functional: str
    currency: str
    kind: Kind
    direction: Direction
    instrument: str
    notional: Decimal
    """In the foreign currency."""
    tenor_months: int
    value_date: date
    counterparty: str
    target_ratio: Decimal
    band_min: Decimal
    band_max: Decimal
    below_band_reason: str | None
    reasons: tuple[str, ...]
    policy_version: str = ""
    """ORDER 10: every proposal records the policy and model versions it was decided under."""
    model_id: str = ""
    model_version: str = ""
    forecast_basis: str = ""
    """MODEL, PAYROLL_REGISTER, or empty for an exposure the model did not size."""
    forecast_as_of: str = ""

    def canonical(self) -> str:
        d = asdict(self)
        for k, v in d.items():
            if isinstance(v, (Decimal, date)):
                d[k] = str(v)
            elif isinstance(v, StrEnum):
                d[k] = v.value
        d["reasons"] = list(self.reasons)
        return json.dumps(d, sort_keys=True, separators=(",", ":"))

    def digest(self) -> str:
        return "sha256:" + hashlib.sha256(self.canonical().encode("utf-8")).hexdigest()

    @classmethod
    def from_canonical(cls, raw: str) -> Proposal:
        d = json.loads(raw)
        return cls(
            d["proposal_id"], d["exposure_id"], d["entity"], d["functional"], d["currency"],
            Kind(d["kind"]), Direction(d["direction"]), d["instrument"], D(d["notional"]),
            int(d["tenor_months"]), date.fromisoformat(d["value_date"]), d["counterparty"],
            D(d["target_ratio"]), D(d["band_min"]), D(d["band_max"]), d["below_band_reason"],
            tuple(d["reasons"]), d.get("policy_version", ""), d.get("model_id", ""),
            d.get("model_version", ""), d.get("forecast_basis", ""), d.get("forecast_as_of", ""),
        )  # fmt: skip


def _tenor(e: Exposure) -> int:
    return max(e.months_out, 1) if e.kind is Kind.FORECAST else 1


def _value_date(e: Exposure, market: Market) -> date:
    if e.value_date:
        return e.value_date
    if e.month:
        return _month_end(e.month)
    nxt = market.as_of.date().replace(day=1) + timedelta(days=32)
    return _month_end(f"{nxt.year}-{nxt.month:02d}")


def all_in_rate(market: Market, e: Exposure, cp: Counterparty, direction: Direction) -> Decimal:
    """Functional per foreign at the counterparty's price: the mid forward less (when the entity
    sells) or plus (when it buys) the counterparty's spread."""
    mid = market.cross(e.currency, e.functional, _tenor(e))
    adj = cp.spread_bps / D(10000)
    rate = mid * (1 - adj) if direction is Direction.SELL else mid * (1 + adj)
    return rate.quantize(D("0.000001"))


def _limit_used(trades: list[dict[str, Any]], cp: str) -> Decimal:
    return sum((D(t["notional_usd"]) for t in trades if t["counterparty"] == cp), D(0))


def eligible_counterparties(
    book: FxBook, notional_usd: Decimal, tenor: int, trades: list[dict[str, Any]]
) -> tuple[list[Counterparty], list[str]]:
    """Counterparties that may take the trade, cheapest first, and why the others may not."""
    needs_csa = tenor > book.policy.csa_required_over_months
    ok, why = [], []
    for cp in book.counterparties.values():
        if cp.isda != "EXECUTED":
            why.append(f"{cp.name}: ISDA master agreement {cp.isda.lower().replace('_', ' ')}")
        elif needs_csa and not cp.csa:
            why.append(f"{cp.name}: no CSA, needed beyond {book.policy.csa_required_over_months} "
                       "months")  # fmt: skip
        elif _limit_used(trades, cp.id) + notional_usd > cp.limit_usd:
            why.append(f"{cp.name}: would exceed its USD {cp.limit_usd:,.0f} limit")
        else:
            ok.append(cp)
    return sorted(ok, key=lambda c: (c.spread_bps, c.id)), why


def hedged(trades: list[dict[str, Any]], exposure_id: str) -> Decimal:
    return sum((D(t["notional"]) for t in trades if t["exposure_id"] == exposure_id), D(0))


def target(book: FxBook, e: Exposure) -> tuple[Band | None, Decimal, str | None]:
    """The band, the target hedge ratio, and why the target sits below the band, if it does."""
    band = book.policy.band(e.kind, e.months_out)
    if band is None:
        return None, D(0), None
    ratio = ((band.min + band.max) / 2).quantize(D("0.01"))
    if e.kind is Kind.FORECAST and e.forecast is not None:
        return _forecast_target(book, e, band, ratio)
    if e.kind is Kind.FORECAST:
        acc = forecast_accuracy(book).get((e.entity, e.currency))
        cap = book.policy.unreliable_forecast_max_ratio
        if acc is None:
            return band, min(ratio, cap), "no forecast history to measure accuracy"
        if not acc.reliable:
            reason = (f"forecast error {acc.mean_abs_error:.1%} over {acc.months} months exceeds "
                      f"the {book.policy.forecast_error_tolerance:.0%} tolerance")  # fmt: skip
            return band, min(ratio, cap), reason if cap < band.min else None
    return band, ratio, None


def _forecast_target(
    book: FxBook, e: Exposure, band: Band, mid: Decimal
) -> tuple[Band | None, Decimal, str | None]:
    """ORDER 10: the target ratio from the forecast behind the exposure.

    * An approved payroll register amount is known, not forecast: the top of the band.
    * A held forecast (a stale source) sizes nothing.
    * A model unit that is not active (advisory, stopped, unvalidated) falls back to the
      capped unreliable mode of order 8.
    * An active unit sizes from its interval: never more than the low end, the amount the
      flow should reach at the stated level. A wide interval lowers the ratio on its own;
      below the band minimum, the treasurer's written exception is required, as before."""
    f, cap = e.forecast or {}, book.policy.unreliable_forecast_max_ratio
    if f.get("basis") == "PAYROLL_REGISTER":
        return band, band.max, None
    state, why = f.get("unit_status", "UNVALIDATED"), f.get("unit_reason", "")
    if state == "HELD":
        return band, D(0), f"forecast held: {why}"
    if state != "ACTIVE" or f.get("low") is None:
        reason = f"forecasting model {state.lower()}: {why}" if state != "ACTIVE" else (
            "the forecast has no interval yet")  # fmt: skip
        capped = min(mid, cap)
        return band, capped, reason if capped < band.min else None
    point, low = abs(D(f["amount"])), abs(D(f["low"]))
    if point == 0:
        return band, D(0), None
    ratio = min(mid, (low / point).quantize(D("0.01"), ROUND_DOWN))
    if ratio < band.min:
        return band, ratio, (f"the forecast interval's low end ({low:,.0f}) supports only "
                             f"{ratio:.0%} of the {point:,.0f} forecast")  # fmt: skip
    return band, ratio, None


def options(book: FxBook, e: Exposure, trades: list[dict[str, Any]]) -> list[Option]:
    """NET, HEDGE and ACCEPT for one exposure, each with cost, accounting and risk."""
    mk, pol = book.market, book.policy
    spot = mk.cross(e.currency, e.functional)
    to_usd = mk.usd(e.functional)
    risk = (abs(e.amount) * spot * pol.adverse_move * to_usd).quantize(D("1"))
    out = []
    offset = min(e.gross_in, -e.gross_out)
    out.append(Option(
        "NET", True, offset, D(0), D(0), risk, risk, ACCOUNTING[("ANY", "NET")],
        f"{offset:,.0f} {e.currency} of inflows and outflows already offset; exposure shown net"
        if offset else "no offsetting flow in this entity and currency",
    ))  # fmt: skip
    band, ratio, below = target(book, e)
    if not e.enabled:
        out.append(
            Option(
                "HEDGE",
                False,
                D(0),
                D(0),
                D(0),
                risk,
                risk,
                "",
                "not tradable: a currency in this pair is a disabled product (B28)",
            )
        )
    elif band is None or _tenor(e) > pol.max_tenor_months:
        out.append(
            Option(
                "HEDGE",
                False,
                D(0),
                D(0),
                D(0),
                risk,
                risk,
                "",
                f"beyond the policy's {pol.max_tenor_months}-month tenor",
            )
        )
    else:
        want = (abs(e.amount) * ratio / ROUND_TO).to_integral_value(ROUND_DOWN) * ROUND_TO
        notional = max(want - hedged(trades, e.exposure_id), D(0))
        direction = Direction.SELL if e.amount > 0 else Direction.BUY
        fwd = mk.cross(e.currency, e.functional, _tenor(e))
        carry = (spot - fwd) * notional if direction is Direction.SELL else (fwd - spot) * notional
        cps, _ = eligible_counterparties(book, notional * mk.usd(e.currency), _tenor(e), trades)
        spread = abs(all_in_rate(mk, e, cps[0], direction) - fwd) * notional if cps else D(0)
        cost = (carry + spread).quantize(D("1"))
        after = ((abs(e.amount) - hedged(trades, e.exposure_id) - notional) * spot
                 * pol.adverse_move * to_usd).quantize(D("1"))  # fmt: skip
        note = f"hedge {ratio:.0%} inside the {band.min:.0%} to {band.max:.0%} band"
        if below:
            note = f"hedge only {ratio:.0%}, below the {band.min:.0%} minimum: {below}"
        out.append(
            Option(
                "HEDGE",
                below is None,
                notional,
                cost,
                (cost * to_usd).quantize(D("1")),
                risk,
                max(after, D(0)),
                ACCOUNTING[(e.kind.value, "HEDGE")],
                note,
            )
        )
    accept_ok = abs(e.usd) < pol.materiality_usd or (band is not None and band.min == 0)
    out.append(Option(
        "ACCEPT", accept_ok or not e.enabled, D(0), D(0), D(0), risk, risk,
        ACCOUNTING[(e.kind.value, "ACCEPT")],
        "below the materiality threshold" if abs(e.usd) < pol.materiality_usd
        else "disabled product: accepted by necessity, reported to the treasurer" if not e.enabled
        else "outside policy: the band minimum requires a hedge" if not accept_ok
        else "the band allows no hedge at this tenor",
    ))  # fmt: skip
    return out


def propose(
    book: FxBook,
    e: Exposure,
    trades: list[dict[str, Any]],
    seq: int,
    pending: list[dict[str, Any]] | None = None,
) -> Proposal | None:
    """The hedge the policy calls for, or None when nothing should be traded.

    ``pending`` holds proposals staged but not yet traded: they use counterparty limit too, so
    a batch of proposals never assumes headroom that an earlier one in the batch has taken."""
    pol, mk = book.policy, book.market
    if not e.enabled or abs(e.usd) < pol.materiality_usd:
        return None
    band, ratio, below = target(book, e)
    if band is None or ratio == 0 or _tenor(e) > pol.max_tenor_months:
        return None
    want = (abs(e.amount) * ratio / ROUND_TO).to_integral_value(ROUND_DOWN) * ROUND_TO
    notional = want - hedged(trades, e.exposure_id)
    if notional <= 0:
        return None
    cps, why_not = eligible_counterparties(
        book, notional * mk.usd(e.currency), _tenor(e), trades + (pending or [])
    )
    if not cps:
        raise FxError(f"no eligible counterparty for {e.exposure_id}: {'; '.join(why_not)}")
    direction = Direction.SELL if e.amount > 0 else Direction.BUY
    f = e.forecast or {}
    basis = []
    if f.get("basis") == "PAYROLL_REGISTER":
        basis = [f"approved payroll run {f.get('run_id')}: a known amount, so the top of the band"]
    elif f.get("basis") == "MODEL":
        rng = (f"90% interval {f['low']} to {f['high']}" if f.get("low") is not None
               else "no interval yet")  # fmt: skip
        basis = [f"forecast by {f['model_version']}, {f['model_in_use']} model; {rng}; unit "
                 f"{f['unit']} {f['unit_status'].lower()}"]  # fmt: skip
    reasons = (
        f"{e.kind.value.replace('_', ' ').lower()} exposure {e.amount:,.2f} {e.currency} in "
        f"{book.entities[e.entity]['name']} (functional {e.functional})",
        f"target {ratio:.0%} of the exposure; band {band.min:.0%} to {band.max:.0%}",
        *basis,
        f"{cps[0].name} chosen at {cps[0].spread_bps} basis points",
        *why_not,
    )
    return Proposal(
        f"FXP-{seq:04d}", e.exposure_id, e.entity, e.functional, e.currency, e.kind, direction,
        "FORWARD", notional, _tenor(e), _value_date(e, mk), cps[0].id, ratio, band.min, band.max,
        below, reasons, pol.version_id, f.get("model", "") if f.get("basis") == "MODEL" else "",
        f.get("model_version", "") if f.get("basis") == "MODEL" else "", f.get("basis", ""),
        f.get("forecast_as_of", ""),
    )  # fmt: skip


# ---- the desk: segregated duties -----------------------------------------------------------------


@dataclass(frozen=True)
class FxResult:
    disposition: Disposition
    code: str
    reason: str
    trade_id: str | None = None


@dataclass
class FxDesk:
    """Proposals, approvals, designations, trades and confirmations, all as recorded events."""

    store: EventStore
    directory: Directory
    book: FxBook = field(default_factory=FxBook.load)

    # -- records --
    def _payloads(self, kind: str, **match: str) -> list[dict[str, Any]]:
        return [e.payload for e in self.store.events(kind)
                if all(e.payload.get(k) == v for k, v in match.items())]  # fmt: skip

    def trades(self) -> list[dict[str, Any]]:
        return self._payloads("FX_TRADE")

    def proposal(self, proposal_id: str) -> Proposal:
        rows = self._payloads("FX_PROPOSAL", proposal_id=proposal_id)
        if not rows:
            raise FxError(f"no proposal {proposal_id}")
        return Proposal.from_canonical(rows[-1]["canonical"])

    def _person(self, actor: str, allowed: frozenset[str], role: str) -> str:
        if self.directory.is_agent(actor):
            raise AuthorityError(f"agent {actor} cannot act as {role}; people only")
        person = self.directory.person(actor)
        if person is None:
            raise AuthorityError(f"{actor} is not a registered person")
        if person not in allowed:
            raise AuthorityError(f"{actor} is not a {role} under policy {self.book.policy.id}")
        return person

    # -- actions --
    def propose_all(self, actor: str) -> list[Proposal]:
        """The FX agent stages a proposal for every exposure the policy says to hedge."""
        self.directory.require(actor, "stage")
        if actor not in self.book.policy.proposers:
            raise AuthorityError(f"{actor} may not propose under policy {self.book.policy.id}")
        out: list[Proposal] = []
        seq = len(self.store.events("FX_PROPOSAL"))
        pending: list[dict[str, Any]] = []
        for e in exposures(self.book):
            try:
                p = propose(self.book, e, self.trades(), seq + len(out) + 1, pending)
            except FxError as no_room:
                # ORDER 10: one exposure with no counterparty room is held for a person; it
                # does not abort the rest of the batch.
                n = len(self.store.events("FX_PROPOSAL_HELD"))
                self.store.append(f"fx-held:{e.exposure_id}:{n}", "FX_PROPOSAL_HELD",
                                  {"exposure_id": e.exposure_id, "reason": str(no_room),
                                   "maker": actor})  # fmt: skip
                continue
            if p is not None:
                pending.append(
                    {
                        "counterparty": p.counterparty,
                        "exposure_id": "",
                        "notional_usd": str(p.notional * self.book.market.usd(p.currency)),
                    }
                )
                self.store.append(f"fx-proposal:{p.proposal_id}", "FX_PROPOSAL",
                                  {"proposal_id": p.proposal_id, "canonical": p.canonical(),
                                   "digest": p.digest(), "maker": actor})  # fmt: skip
                out.append(p)
        return out

    def approve(self, actor: str, proposal_id: str, digest: str, exception: str = "") -> None:
        """The treasurer approves the exact proposal. Below the band, a written exception."""
        person = self._person(actor, self.book.policy.approvers, "treasury approver")
        p = self.proposal(proposal_id)
        if not self.directory.entitled(person, p.entity):
            raise AuthorityError(f"{actor} is not entitled for {p.entity}")
        if p.digest() != digest:
            raise FxError("the approval is for a different version of the proposal")
        if p.below_band_reason and not exception.strip():
            raise FxError("this proposal is below the band minimum; approve only with a written "
                          "exception")  # fmt: skip
        self.store.append(f"fx-approve:{proposal_id}:{digest}", "FX_APPROVAL",
                          {"proposal_id": proposal_id, "digest": digest, "by": person,
                           "exception": exception})  # fmt: skip

    def designate(self, actor: str, proposal_id: str, digest: str, now: datetime) -> None:
        """Technical accounting documents a cash flow hedge at inception (before the trade)."""
        person = self._person(actor, self.book.policy.designators, "hedge designator")
        p = self.proposal(proposal_id)
        if p.kind is not Kind.FORECAST:
            raise FxError("only a forecast exposure is designated as a cash flow hedge")
        if self._payloads("FX_TRADE", proposal_id=proposal_id):
            raise FxError("designation after the trade is not designation at inception")
        flow = "sales" if p.direction is Direction.SELL else "purchases"
        hedged_item = (f"forecast {p.currency} {flow} of {book_entity(self.book, p.entity)} in "
                       f"{p.value_date:%B %Y}")  # fmt: skip
        self.store.append(f"fx-designate:{proposal_id}:{digest}", "FX_DESIGNATION",
                          {"proposal_id": proposal_id, "digest": digest, "by": person,
                           "hedged_item": hedged_item,
                           "risk": f"variability in {p.functional} cash flows from {p.currency}",
                           "instrument": f"{p.instrument} {p.direction.value} {p.notional} "
                                         f"{p.currency}",
                           "effectiveness": "critical terms match (notional, currency, date)",
                           "at": now.isoformat()})  # fmt: skip

    def halt(self, actor: str, on: bool) -> None:
        person = self._person(actor, self.book.policy.approvers, "treasury approver")
        self.store.append(f"fx-halt:{len(self.store.events('FX_HALT'))}", "FX_HALT",
                          {"on": on, "by": person})  # fmt: skip

    def halted(self) -> bool:
        rows = self.store.events("FX_HALT")
        return bool(rows and rows[-1].payload["on"])

    def execute(self, actor: str, proposal_id: str, market: Market, now: datetime) -> FxResult:
        """The trader executes an approved proposal. Every control is checked here, at the trade."""
        done = self._payloads("FX_TRADE", proposal_id=proposal_id)
        if done:
            return FxResult(Disposition.PASS, "DONE", "already traded", done[0]["trade_id"])
        if self.halted():
            return FxResult(Disposition.BLOCK, "HALT", "FX trading is halted by the treasurer")
        try:
            trader = self._person(actor, self.book.policy.traders, "trader")
        except AuthorityError as refused:
            return FxResult(Disposition.BLOCK, "AUTH", str(refused))
        p = self.proposal(proposal_id)
        digest = p.digest()
        approvals = self._payloads("FX_APPROVAL", proposal_id=proposal_id, digest=digest)
        if not approvals:
            return FxResult(Disposition.HOLD, "AUTH", "awaiting the treasurer's approval")
        if trader in {a["by"] for a in approvals}:
            return FxResult(
                Disposition.BLOCK,
                "SOD",
                "the approver cannot also execute the trade (segregation of duties)",
            )
        maker = self._payloads("FX_PROPOSAL", proposal_id=proposal_id)[-1]["maker"]
        if self.directory.person(maker) == trader:
            return FxResult(Disposition.BLOCK, "SOD", "the proposer cannot execute the trade")
        age = now - market.as_of
        if age > timedelta(minutes=self.book.policy.market_data_max_age_minutes) or age < timedelta(
            0
        ):
            limit = self.book.policy.market_data_max_age_minutes
            return FxResult(Disposition.HOLD, "RATE",
                            f"market data is {int(age.total_seconds() // 60)} minutes old; the "
                            f"policy allows {limit}")  # fmt: skip
        if p.forecast_as_of:
            f_age = now - datetime.fromisoformat(p.forecast_as_of)
            f_max = timedelta(hours=self.book.policy.forecast_max_age_hours)
            if f_age > f_max or f_age < timedelta(0):
                return FxResult(Disposition.HOLD, "FORECAST",
                                f"the forecast behind this proposal is "
                                f"{f_age.total_seconds() / 3600:.1f} hours old; the policy "
                                f"allows {self.book.policy.forecast_max_age_hours} "
                                "(8.4 rule 5)")  # fmt: skip
        enabled = {c.value for c in ENABLED_CURRENCIES}
        if p.currency not in enabled or p.functional not in enabled:
            return FxResult(Disposition.BLOCK, "PROD", "a currency in this pair is disabled (B28)")
        pol = self.book.policy
        if p.instrument not in pol.instruments or p.tenor_months > pol.max_tenor_months:
            return FxResult(Disposition.BLOCK, "POLICY", "instrument or tenor outside the policy")
        if p.kind is Kind.FORECAST and not self._payloads(
            "FX_DESIGNATION", proposal_id=proposal_id, digest=digest
        ):
            return FxResult(Disposition.HOLD, "DESIGNATE",
                            "a cash flow hedge must be designated by technical accounting before "
                            "it is traded")  # fmt: skip
        e = next((x for x in exposures(self.book, market) if x.exposure_id == p.exposure_id), None)
        if e is None:
            return FxResult(Disposition.BLOCK, "EXPOSURE", "the exposure no longer exists")
        trades = self.trades()
        after = hedged(trades, p.exposure_id) + p.notional
        if after > abs(e.amount) or after > abs(e.amount) * p.band_max:
            return FxResult(Disposition.BLOCK, "OVERHEDGE",
                            f"would hedge {after / abs(e.amount):.0%} of the exposure, above the "
                            f"{p.band_max:.0%} band maximum")  # fmt: skip
        cp = self.book.counterparties[p.counterparty]
        ok, why_not = eligible_counterparties(
            self.book, p.notional * market.usd(p.currency), p.tenor_months, trades
        )
        if cp not in ok:
            reason = next((w for w in why_not if w.startswith(cp.name)), "not eligible")
            return FxResult(Disposition.BLOCK, "CPTY", reason)
        rate = all_in_rate(market, e, cp, p.direction)
        trade_id = f"FXT-{len(trades) + 1:04d}"
        with self.store.transaction():
            self.store.append(f"fx-trade:{proposal_id}", "FX_TRADE", {
                "trade_id": trade_id, "proposal_id": proposal_id, "digest": digest,
                "exposure_id": p.exposure_id, "entity": p.entity, "functional": p.functional,
                "currency": p.currency, "direction": p.direction.value, "notional": str(p.notional),
                "notional_usd": str((p.notional * market.usd(p.currency)).quantize(D("0.01"))),
                "rate": str(rate), "value_date": p.value_date.isoformat(),
                "counterparty": cp.id, "kind": p.kind.value, "trader": trader,
                "approvers": sorted({a["by"] for a in approvals}), "at": now.isoformat(),
            })  # fmt: skip
        return FxResult(
            Disposition.PASS,
            "TRADED",
            f"{p.direction.value} {p.notional:,.0f} "
            f"{p.currency} against {p.functional} at {rate} with {cp.name}",
            trade_id,
        )

    def confirm(self, actor: str, trade_id: str, theirs: dict[str, str], now: datetime) -> FxResult:
        """Operations matches the counterparty's confirmation to the booked trade."""
        person = self._person(actor, self.book.policy.confirmers, "operations confirmer")
        trade = next((t for t in self.trades() if t["trade_id"] == trade_id), None)
        if trade is None:
            raise FxError(f"no trade {trade_id}")
        if person == trade["trader"]:
            return FxResult(Disposition.BLOCK, "SOD", "the trader cannot confirm their own trade")
        fields = ("counterparty", "direction", "currency", "notional", "rate", "value_date")
        diffs = [f"{k}: ours {trade[k]}, theirs {theirs.get(k)}" for k in fields
                 if str(theirs.get(k)) != str(trade[k])]  # fmt: skip
        n = len(self.store.events("FX_CONFIRMATION"))
        self.store.append(f"fx-confirm:{trade_id}:{n}", "FX_CONFIRMATION",
                          {"trade_id": trade_id, "by": person, "matched": not diffs,
                           "differences": diffs, "at": now.isoformat()})  # fmt: skip
        if diffs:
            return FxResult(Disposition.HOLD, "BREAK", "confirmation break: " + "; ".join(diffs),
                            trade_id)  # fmt: skip
        return FxResult(Disposition.PASS, "MATCHED", "confirmed against the counterparty", trade_id)

    def confirmed(self, trade_id: str) -> bool:
        rows = self._payloads("FX_CONFIRMATION", trade_id=trade_id)
        return bool(rows and rows[-1]["matched"])

    # -- the monthly report --
    def report(self, market: Market) -> dict[str, Any]:
        book, pol, trades = self.book, self.book.policy, self.trades()
        rows: list[dict[str, Any]] = []
        for e in exposures(book, market):
            band = pol.band(e.kind, e.months_out)
            h = hedged(trades, e.exposure_id)
            ratio = (h / abs(e.amount)) if e.amount else D(0)
            if not e.enabled:
                status = "UNHEDGEABLE"
            elif abs(e.usd) < pol.materiality_usd:
                status = "BELOW_MATERIALITY"
            elif band is None:
                status = "OUTSIDE_TENOR"
            elif ratio < band.min:
                status = "BELOW_BAND"
            elif ratio > band.max:
                status = "ABOVE_BAND"
            else:
                status = "WITHIN_BAND"
            if e.forecast and e.forecast.get("unit_status") == "HELD":
                status = "HELD"
            rows.append({"exposure_id": e.exposure_id, "entity": book_entity(book, e.entity),
                         "currency": e.currency, "functional": e.functional, "kind": e.kind.value,
                         "month": e.month, "amount": str(e.amount), "usd": str(e.usd),
                         "hedged": str(h), "ratio": str(ratio.quantize(D("0.01"))),
                         "band": f"{band.min:.0%} to {band.max:.0%}" if band else None,
                         "status": status,
                         "basis": (e.forecast or {}).get("basis", ""),
                         "model_state": (e.forecast or {}).get("unit_status", ""),
                         "low": (e.forecast or {}).get("low"),
                         "high": (e.forecast or {}).get("high")})  # fmt: skip
        marks = []
        for t in trades:
            e = next(x for x in exposures(book, market) if x.exposure_id == t["exposure_id"])
            fwd = market.cross(t["currency"], t["functional"], _tenor(e))
            sign = 1 if t["direction"] == "SELL" else -1
            mtm = (sign * (D(t["rate"]) - fwd) * D(t["notional"])).quantize(D("1"))
            marks.append({"trade_id": t["trade_id"], "exposure_id": t["exposure_id"],
                          "mtm_functional": str(mtm), "functional": t["functional"],
                          "mtm_usd": str((mtm * market.usd(t["functional"])).quantize(D("1"))),
                          "confirmed": self.confirmed(t["trade_id"])})  # fmt: skip
        acc = forecast_accuracy(book)
        return {
            "policy": pol.version_id, "as_of": market.as_of.isoformat(),
            "exposures": rows, "trades": marks,
            "accuracy": [{"entity": book_entity(book, a.entity), "currency": a.currency,
                          "mean_abs_error": str(a.mean_abs_error), "reliable": a.reliable}
                         for a in acc.values()],
            "unconfirmed": [m["trade_id"] for m in marks if not m["confirmed"]],
            "held": [{"exposure_id": h["exposure_id"], "reason": h["reason"]}
                     for h in self._payloads("FX_PROPOSAL_HELD")],
            "gross_usd": str(sum((abs(D(r["usd"])) for r in rows), D(0))),
            "unhedgeable_usd": str(sum((abs(D(r["usd"])) for r in rows
                                        if r["status"] == "UNHEDGEABLE"), D(0))),
        }  # fmt: skip


def book_entity(book: FxBook, entity: str) -> str:
    return book.entities[entity]["name"]


def currency_ok(ccy: str) -> bool:
    try:
        return Currency(ccy) in ENABLED_CURRENCIES
    except ValueError:
        return False
