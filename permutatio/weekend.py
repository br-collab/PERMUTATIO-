"""The hour-by-hour position carried across a weekend (ORDER PERMUTATIO-14).

Settlement is moving towards nights and weekends. A company's payments can leave on the
instant rails (RTP and FedNow) on a Saturday, while most of its cash sits in funds that deal
only on business days. This module plans one weekend for Orvane's dollar operating account
on Friday morning, hour by hour from Friday 09:00 to Monday 18:00 New York time, and answers
one question: which money is usable when?

* **A fund's own settlement terms decide, not its label.** The tokenized government fund
  (SIM-FUND-TGMF) has a token class but deals only in the business-day window, so money in it
  is locked from Friday's 17:00 cut-off until Monday. The on-chain fund (SIM-FUND-TOCF)
  settles continuously, after its on-chain finality lag, and only if the signed sweep
  agreement allows it and its deposit token is a verified deposit (ORDER 9 and rule B28).
* **A rail counts only if it is open at that hour and can carry the amount.** Instant rails
  are always open but capped. Fedwire opens at 21:00 the evening before each business day,
  so a large Sunday payment can leave Sunday evening for Monday value. A payment is never
  split to get under a cap.
* **The Friday decision.** Whatever the weekend needs beyond the cash in the account and the
  on-chain fund must be redeemed from the business-day fund before Friday's dealing cut-off.
  The plan parks it in the on-chain fund, where it keeps earning, if the agreement allows,
  and in the account otherwise.
* **Business days use the hourly model.** Friday and Monday routine flows follow the 99% low
  path of SIM-MDL-IDY-001 (ORDER 13), the shape of its latest forecast day.
* **It only proposes.** Every instruction needs the treasurer's approval; the plan never
  draws on the intraday facility and never reschedules a payment by itself.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from permutatio.clock import Clock, Leg, LegStatus
from permutatio.rails import RailRegister

D = Decimal
DATA = Path(__file__).resolve().parent.parent / "data"
FEDWIRE_OPENS_PRIOR_EVENING = time(21, 0)
"""Fedwire Funds opens at 21:00 Eastern on the calendar day before each business day
(docs/reference/RAIL-HOURS.md, RH-FEDWIRE)."""
APPROVER = "P-ORV-TREAS"


@dataclass(frozen=True)
class Obligation:
    id: str
    what: str
    amount: Decimal
    due: datetime
    rails: tuple[str, ...]


@dataclass(frozen=True)
class WeekendCase:
    version: str
    account: str
    tz: str
    plan_at: datetime
    start: datetime
    end: datetime
    opening: Decimal
    holdings: dict[str, Decimal]
    source_fund: str
    weekend_fund: str
    agreement: dict[str, Any]
    finality_lag_hours: int
    redemption_credit_hour: int
    unscheduled_per_closed_day: Decimal
    yields: dict[str, Decimal]
    obligations: tuple[Obligation, ...]
    allow_hypothetical: bool = False
    """False by default: a fund whose terms no real prospectus supports is not counted. True runs
    the labelled what-if (ORDER 14B)."""

    @classmethod
    def load(cls, path: Path | None = None) -> WeekendCase:
        doc: dict[str, Any] = json.loads(
            (path or DATA / "weekend_orvane.json").read_text(encoding="utf-8")
        )
        tz = ZoneInfo(doc["tz"])

        def at(s: str) -> datetime:
            return datetime.fromisoformat(s).replace(tzinfo=tz)

        return cls(
            doc["version"],
            doc["account"],
            doc["tz"],
            at(doc["plan_at"]),
            at(doc["start"]),
            at(doc["end"]),
            D(doc["opening"]),
            {k: D(v) for k, v in doc["holdings"].items()},
            doc["source_fund"],
            doc["weekend_fund"],
            doc["agreement"],
            int(doc["finality_lag_hours"]),
            int(doc["redemption_credit_hour"]),
            D(doc["unscheduled_per_closed_day"]),
            {k: D(v) for k, v in doc["yields"].items()},
            tuple(
                Obligation(o["id"], o["what"], D(o["amount"]), at(o["due"]), tuple(o["rails"]))
                for o in doc["obligations"]
            ),
        )


# ---- rails ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RailCheck:
    obligation: str
    rail: str
    usable: bool
    reason: str


def rail_open(rail_id: str, at: datetime, clock: Clock, rails: RailRegister) -> tuple[bool, str]:
    """Is the rail open for a payment at this moment, for value today (or, for Fedwire in the
    evening before a business day, for value that day)?"""
    rail = rails.rails[rail_id]
    window = clock.windows[rail.window]
    if window.always_open:
        return True, "always open"
    local = at.astimezone(ZoneInfo(window.tz))
    value = local.date()
    if rail_id == "FEDWIRE_FUNDS" and local.time() >= FEDWIRE_OPENS_PRIOR_EVENING:
        value = value + timedelta(days=1)
    status = clock.leg_status(Leg(rail.window, value), at.astimezone(ZoneInfo("UTC")))
    if status.status is not LegStatus.REACHABLE:
        return False, status.reason
    return True, f"open, value {value}"


def check_rails(o: Obligation, at: datetime, clock: Clock, rails: RailRegister) -> list[RailCheck]:
    """Each named rail at this moment: open, and able to carry the whole amount."""
    out = []
    for rid in o.rails:
        is_open, why = rail_open(rid, at, clock, rails)
        cap, whose = rails.rails[rid].effective_cap()
        if not is_open:
            out.append(RailCheck(o.id, rid, False, why))
        elif cap is not None and o.amount > cap:
            out.append(
                RailCheck(
                    o.id,
                    rid,
                    False,
                    f"{o.amount:,.0f} is above the {cap:,.0f} "
                    f"{whose}; a payment is never split to fit",
                )
            )
        else:
            out.append(RailCheck(o.id, rid, True, why))
    return out


@dataclass(frozen=True)
class Scheduled:
    obligation: Obligation
    at: datetime
    rail: str | None
    on_time: bool
    reason: str


def schedule(o: Obligation, clock: Clock, rails: RailRegister, end: datetime) -> Scheduled:
    """When and how the payment can leave: at its due time if a named rail can carry it,
    otherwise the earliest hour after that when one can. A later time is a proposal for the
    treasurer and the counterparty, never a decision the plan takes."""
    first = next((c for c in check_rails(o, o.due, clock, rails) if c.usable), None)
    if first is not None:
        return Scheduled(o, o.due, first.rail, True, first.reason)
    why = "; ".join(f"{c.rail}: {c.reason}" for c in check_rails(o, o.due, clock, rails))
    t = o.due
    while t < end:
        t += timedelta(hours=1)
        hit = next((c for c in check_rails(o, t, clock, rails) if c.usable), None)
        if hit is not None:
            return Scheduled(
                o,
                t,
                hit.rail,
                False,
                f"cannot leave at the due time ({why}); "
                f"earliest {hit.rail} at {t:%a %H:%M}, {hit.reason}",
            )
    return Scheduled(o, o.due, None, False, f"no named rail can carry it before {end:%a %H:%M}")


# ---- money availability -----------------------------------------------------------------------


def fund_credit(
    fund_id: str, requested: datetime, case: WeekendCase, clock: Clock, funds: Any
) -> tuple[datetime | None, str]:
    """When cash from a redemption requested at this moment is in the account."""
    from permutatio.sweeps import dealing_settlement

    fund = funds.funds[fund_id]
    settle, why = dealing_settlement(fund, clock, requested.astimezone(ZoneInfo("UTC")))
    if settle is None:
        return None, why
    tz = ZoneInfo(case.tz)
    if fund.settlement_hours == "CONTINUOUS":
        when = requested + timedelta(hours=case.finality_lag_hours)
        return when, f"continuous, usable after {case.finality_lag_hours}h of on-chain finality"
    credit = datetime.combine(settle, time(case.redemption_credit_hour), tzinfo=tz)
    return max(credit, requested), why


def weekend_fund_problem(case: WeekendCase, funds: Any) -> str | None:
    """Why the weekend fund cannot be used under this agreement, or None (ORDER 9, B28)."""
    from permutatio.sweeps import SweepAgreement, fund_check

    a = case.agreement
    agreement = SweepAgreement(
        a["id"],
        a["version"],
        "SIM-CLI-ORVANE-US",
        "LMNC",
        case.account,
        "TB-NA",
        "USD",
        D(a["target"]),
        tuple(a["eligible_funds"]),
        D(a["max_per_fund"]),
        "orvane.moreau",
        "bank.coverage",
        tokenized_allowed=bool(a["tokenized_allowed"]),
    )
    if case.weekend_fund not in agreement.eligible_funds:
        return "the weekend fund is not on the signed agreement's fund list"
    fund = funds.funds.get(case.weekend_fund)
    why = fund_check(fund, agreement, case.weekend_fund)
    if why is not None:
        return why
    if fund.terms_basis == "PROSPECTUS" and not (fund.terms_source or "").strip():
        return "the weekend fund has no prospectus source for its redemption terms"
    if fund.terms_basis != "PROSPECTUS" and not case.allow_hypothetical:
        basis = (fund.terms_basis or "UNSOURCED").lower()
        return (
            f"the weekend fund's continuous redemption is {basis}: no prospectus read offers it, "
            "so it is not counted (run the labelled what-if to see it)"
        )
    if fund.settlement_hours != "CONTINUOUS":
        return "the weekend fund does not settle continuously"
    return None


# ---- the plan ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Hour:
    at: datetime
    business_day: bool
    routine: Decimal
    """Cumulative routine outflow at the 99% low path (business days) or the declared
    unscheduled weekend allowance (closed days)."""
    payments: Decimal
    """Cumulative scheduled payments that have left by this hour."""
    without_plan: Decimal
    """The account if nothing is done on Friday and the on-chain fund is not used."""
    with_plan: Decimal
    """The account with the plan's instructions."""


@dataclass(frozen=True)
class Instruction:
    at: datetime
    action: str
    fund: str | None
    amount: Decimal
    lands: datetime | None
    why: str
    approver: str = APPROVER


@dataclass(frozen=True)
class WeekendPlan:
    case: WeekendCase
    scheduled: tuple[Scheduled, ...]
    hours: tuple[Hour, ...]
    instructions: tuple[Instruction, ...]
    gap: Decimal
    """What the weekend needs beyond the account and the on-chain fund before the business-day
    fund can next pay out."""
    locked_until: datetime | None
    """When money in the business-day fund is next usable if not moved on Friday."""
    park: str
    """Where the Friday money waits: the on-chain fund or the account."""
    park_why: str
    status: str
    """COVERED, or GAP_UNCOVERED when Friday's cut-off has passed or the source fund cannot
    cover it (then the treasurer decides: facility with credit approval, or reschedule)."""
    lowest_without: Decimal
    lowest_with: Decimal
    costs: dict[str, Decimal]


def business_shape(intraday_plan: Any | None = None) -> dict[int, Decimal]:
    """Cumulative routine outflow by hour for a business day, at the hourly model's 99% low
    path (opening minus the low position). Uses the shape of the model's latest forecast day."""
    if intraday_plan is None:
        from permutatio import intraday

        intraday_plan = intraday.plan(intraday.run())
    return {h.hour: intraday_plan.opening - h.low for h in intraday_plan.hours}


def plan(
    case: WeekendCase | None = None,
    shape: dict[int, Decimal] | None = None,
    clock: Clock | None = None,
    rails: RailRegister | None = None,
    funds: Any = None,
) -> WeekendPlan:
    """Plan the weekend on Friday morning. Pure: proposes instructions, executes nothing."""
    from permutatio.sweeps import FundRegister

    case = case or WeekendCase.load()
    clock, rails = clock or Clock(), rails or RailRegister.load()
    funds = funds or FundRegister.load()
    shape = shape if shape is not None else business_shape()
    cal = clock.windows[clock.windows[funds.funds[case.source_fund].dealing_window].id]
    calendar = cal.calendars[0]
    sched = tuple(schedule(o, clock, rails, case.end) for o in case.obligations)

    grid: list[datetime] = []
    t = case.start
    while t <= case.end:
        grid.append(t)
        t += timedelta(hours=1)

    def is_business(d: date) -> bool:
        return clock.calendars[calendar].business_day(d)[0] is LegStatus.REACHABLE

    def routine_at(at: datetime) -> Decimal:
        total = D(0)
        d = case.start.date()
        while d <= at.date():
            if is_business(d):
                hr = at.hour if d == at.date() else 24
                keys = [k for k in shape if k <= hr]
                total += shape[max(keys)] if keys else D(0)
            else:
                total += case.unscheduled_per_closed_day
            d += timedelta(days=1)
        return total

    def paid_at(at: datetime) -> Decimal:
        return sum((s.obligation.amount for s in sched if s.rail and s.at <= at), D(0))

    need = [routine_at(t) + paid_at(t) for t in grid]
    without = [case.opening - n for n in need]

    # When does money left in the business-day fund next pay out, if nothing moves on Friday?
    cutoff_passed = case.plan_at.time() >= time(17, 0) or not is_business(case.plan_at.date())
    friday_req = case.plan_at
    friday_credit, _ = fund_credit(case.source_fund, friday_req, case, clock, funds)
    after_cutoff = datetime.combine(case.plan_at.date(), time(17, 30), tzinfo=case.plan_at.tzinfo)
    locked_until, _ = fund_credit(
        case.source_fund, max(after_cutoff, case.plan_at), case, clock, funds
    )

    problem = weekend_fund_problem(case, funds)
    usable_onchain = case.holdings.get(case.weekend_fund, D(0)) if problem is None else D(0)
    lag = timedelta(hours=case.finality_lag_hours)
    horizon = [i for i, t in enumerate(grid) if locked_until is None or t < locked_until]
    gap = max(
        [D(0)]
        + [
            n - case.opening - (usable_onchain if grid[i] - case.plan_at >= lag else D(0))
            for i, n in enumerate(need)
            if i in horizon
        ]
    )
    gap = D(math.ceil(gap / 1000) * 1000).quantize(D("0.01")) if gap > 0 else D("0.00")

    instructions: list[Instruction] = []
    source_left = case.holdings.get(case.source_fund, D(0))
    park, park_why = ("account", problem or "")
    if problem is None:
        park, park_why = case.weekend_fund, "settles continuously and keeps earning"
    status = "COVERED"
    credits: list[tuple[datetime, Decimal]] = []
    onchain = usable_onchain
    if gap > 0:
        friday_ok = friday_credit is not None and friday_credit.date() == case.plan_at.date()
        if cutoff_passed or friday_credit is None or not friday_ok or gap > source_left:
            status = "GAP_UNCOVERED"
        else:
            instructions.append(
                Instruction(
                    friday_req,
                    "REDEEM",
                    case.source_fund,
                    gap,
                    friday_credit,
                    "before Friday's 17:00 dealing cut-off; after it this money is locked until "
                    f"{locked_until:%a %H:%M}"
                    if locked_until
                    else "before Friday's cut-off",
                )
            )
            if problem is None:
                sub_at = friday_credit
                instructions.append(
                    Instruction(
                        sub_at,
                        "SUBSCRIBE",
                        case.weekend_fund,
                        gap,
                        sub_at + lag,
                        "park it where it keeps earning and can be redeemed at any hour",
                    )
                )
                onchain += gap
            else:
                credits.append((friday_credit, gap))

    # Just-in-time redemptions from the on-chain fund, requested one finality lag ahead.
    with_plan: list[Decimal] = []
    redeemed = D(0)
    for i, t in enumerate(grid):
        base = case.opening - need[i] + sum((a for w, a in credits if w <= t), D(0)) + redeemed
        if base < 0 and onchain - redeemed > 0:
            req = t - lag
            amount = min(D(math.ceil(-base / 1000) * 1000).quantize(D("0.01")), onchain - redeemed)
            if req >= case.plan_at:
                instructions.append(
                    Instruction(
                        req,
                        "REDEEM",
                        case.weekend_fund,
                        amount,
                        t,
                        f"covers {t:%a %H:%M}; requested {case.finality_lag_hours}h ahead for "
                        "on-chain finality",
                    )
                )
                redeemed += amount
                base += amount
        with_plan.append(base)

    hours = tuple(
        Hour(t, is_business(t.date()), routine_at(t), paid_at(t), without[i], with_plan[i])
        for i, t in enumerate(grid)
    )
    lowest_with = min(with_plan)
    if lowest_with < 0 and status == "COVERED":
        status = "GAP_UNCOVERED"

    nights = (
        D((locked_until - friday_credit).total_seconds() / 86400)
        if (locked_until and friday_credit)
        else D(0)
    )
    y = case.yields
    src = y.get(case.source_fund, D(0))
    costs = {
        "park_in_account": (gap * (src - y.get("DDA", D(0))) * nights / 360).quantize(D("0.01")),
        "park_in_onchain_fund": (
            gap * (src - y.get(case.weekend_fund, D(0))) * nights / 360
        ).quantize(D("0.01")),
        "facility_if_approved": (gap * y.get("FACILITY", D(0)) * nights / 360).quantize(D("0.01")),
    }
    return WeekendPlan(
        case,
        sched,
        hours,
        tuple(sorted(instructions, key=lambda x: x.at)),
        gap,
        locked_until,
        park,
        park_why,
        status,
        min(without),
        lowest_with,
        costs,
    )


def with_plan_at(case: WeekendCase, at: datetime) -> WeekendCase:
    """The same weekend, planned at another moment (for example after Friday's cut-off)."""
    return replace(case, plan_at=at)
