"""Rails and the rail gate (ORDER PERMUTATIO-3; charter principle 5, rules B2, B4, B33, E2).

Three things live here:

* **The rail register** (``data/rails.json``): every rail with its finality class,
  operating window, scheme cap, synthetic cost and source.
* **The rail gate**, a pure function: given a payment, the time and the funding
  position, it decides which rail may carry the payment, or why none can. The rule
  for choosing is the charter's (E2.2): meet the instructed value date and the
  required finality first, then the lowest total cost to the client, then the
  fastest settlement. Every alternative considered, and why it lost, is recorded.
  The engine never moves a value date later than instructed and never overrides a
  rail the client named.
* **Status transition tables per finality class** (rule B4): finality is a fact,
  so a settled gross-final payment can never become rejected.

Fail closed: an unverified window, an unknown calendar or an unreadable position
makes the answer INDETERMINATE, never PASS.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any

from permutatio.clock import Clock, Leg, LegStatus
from permutatio.errors import PermutatioError
from permutatio.money import ENABLED_CURRENCIES, Currency
from permutatio.refdata import DEFAULT_DATA_DIR

# ---- vocabulary ------------------------------------------------------------------------------


class Finality(StrEnum):
    """When a payment on the rail becomes final (charter principle 5)."""

    GROSS_FINAL = "GROSS_FINAL"
    """Settled one by one in central bank money (or a prefunded account there); final then."""
    FINAL_ON_RELEASE_NETTED = "FINAL_ON_RELEASE_NETTED"
    """Final and irrevocable once released and settled intraday, with continuous netting (CHIPS)."""
    DEFERRED_NET = "DEFERRED_NET"
    """Interbank settlement happens later, in net cycles (batch rails, Faster Payments)."""
    LEDGER_FINAL = "LEDGER_FINAL"
    """Both accounts are on Talvane's own ledger; final when posted."""
    CORRESPONDENT_DEPENDENT = "CORRESPONDENT_DEPENDENT"
    """Final only when the correspondent says so (cross-border chains)."""


class FinalityNeed(StrEnum):
    """What the client or the payment type requires."""

    ANY = "ANY"
    SAME_DAY_FINAL = "SAME_DAY_FINAL"
    IMMEDIATE = "IMMEDIATE"


ACCEPTS: dict[FinalityNeed, frozenset[Finality]] = {
    FinalityNeed.ANY: frozenset(Finality),
    FinalityNeed.SAME_DAY_FINAL: frozenset(
        {Finality.GROSS_FINAL, Finality.FINAL_ON_RELEASE_NETTED, Finality.LEDGER_FINAL}
    ),
    FinalityNeed.IMMEDIATE: frozenset({Finality.GROSS_FINAL, Finality.LEDGER_FINAL}),
}
"""Which finality classes satisfy each need. IMMEDIATE also requires an instant or on-us rail."""


class Disposition(StrEnum):
    """The charter's four answers (section 8)."""

    PASS = "PASS"
    HOLD = "HOLD"
    BLOCK = "BLOCK"
    INDETERMINATE = "INDETERMINATE"


class Funding(StrEnum):
    """The six funding answers (charter section 8): "can this settle" is not yes or no."""

    FUNDED = "FUNDED"
    WILL_QUEUE = "WILL_QUEUE"
    WILL_FAIL = "WILL_FAIL"
    CAP_BREACH = "CAP_BREACH"
    SWEEP_PENDING = "SWEEP_PENDING"
    INDETERMINATE = "INDETERMINATE"


FUNDING_ACTION: dict[Funding, str] = {
    Funding.FUNDED: "Proceed",
    Funding.WILL_QUEUE: "Wait for the expected credit; do not resend",
    Funding.WILL_FAIL: "Fix the funding before submission",
    Funding.CAP_BREACH: "Hold and escalate: the facility limit is reached",
    Funding.SWEEP_PENDING: "Wait for the fund redemption in flight",
    Funding.INDETERMINATE: "Refuse to assert; escalate",
}


class RailError(PermutatioError):
    """The rail register is inconsistent or a rail transition is not allowed."""


# ---- the register ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Rail:
    id: str
    name: str
    currency: str
    kind: str
    window: str
    finality: Finality
    settles_in: str
    lead_business_days: int
    cap: Decimal | None
    cap_status: str
    policy_cap: Decimal | None
    fee: Decimal
    settle_minutes: int
    status: str
    source: str

    @property
    def is_on_us(self) -> bool:
        return self.kind == "ON_US"

    @property
    def is_instant(self) -> bool:
        return self.kind in ("INSTANT", "ON_US")

    def effective_cap(self) -> tuple[Decimal | None, str]:
        """The cap the gate applies, and whose it is."""
        if self.cap is not None:
            return self.cap, f"scheme cap ({self.cap_status})"
        if self.policy_cap is not None:
            return self.policy_cap, "Talvane policy cap (scheme cap not verified here)"
        return None, "no cap"


@dataclass(frozen=True)
class RailRegister:
    version: str
    rails: dict[str, Rail]

    @classmethod
    def load(cls, data_dir: Path = DEFAULT_DATA_DIR) -> RailRegister:
        doc: dict[str, Any] = json.loads((data_dir / "rails.json").read_text(encoding="utf-8"))
        rails = {}
        for r in doc["rails"]:
            rails[r["id"]] = Rail(
                id=r["id"],
                name=r["name"],
                currency=r["currency"],
                kind=r["kind"],
                window=r["window"],
                finality=Finality(r["finality"]),
                settles_in=r["settles_in"],
                lead_business_days=int(r["lead_business_days"]),
                cap=Decimal(r["cap"]) if r["cap"] is not None else None,
                cap_status=r["cap_status"],
                policy_cap=Decimal(r["policy_cap"]) if r.get("policy_cap") else None,
                fee=Decimal(r["fee"]),
                settle_minutes=int(r["settle_minutes"]),
                status=r["status"],
                source=r["source"],
            )
        return cls(doc["version"], rails)

    def for_currency(self, currency: str) -> list[Rail]:
        return [r for r in self.rails.values() if r.currency in (currency, "ANY")]


# ---- funding (charter section 8) -------------------------------------------------------------


@dataclass(frozen=True)
class Position:
    """What the funding check reads. ``None`` means the figure could not be read."""

    available: Decimal | None
    expected_credits: Decimal | None = Decimal(0)
    """Credits already confirmed for the value date, not yet settled."""
    redemption_pending: Decimal | None = Decimal(0)
    facility_headroom: Decimal | None = None
    """Headroom on an authorized intraday facility; ``None`` means no facility."""


def funding(position: Position, amount: Decimal) -> tuple[Funding, str]:
    """One of the six answers, with the arithmetic that produced it."""
    if not amount.is_finite() or amount <= 0:
        return Funding.INDETERMINATE, f"amount {amount} is not a positive payment"
    for figure in (position.available, position.expected_credits, position.redemption_pending,
                   position.facility_headroom):  # fmt: skip
        if figure is not None and not figure.is_finite():
            return Funding.INDETERMINATE, "a position figure is not a finite number"
    if position.available is None:
        return Funding.INDETERMINATE, "the settled cash position could not be read"
    if position.available >= amount:
        return Funding.FUNDED, f"settled cash {position.available} covers {amount}"
    shortfall = amount - position.available
    if position.facility_headroom is not None and position.facility_headroom >= shortfall:
        return Funding.FUNDED, f"shortfall {shortfall} within facility headroom"
    if position.expected_credits is None or position.redemption_pending is None:
        return Funding.INDETERMINATE, "expected credits or pending redemptions could not be read"
    if position.expected_credits >= shortfall:
        return Funding.WILL_QUEUE, f"shortfall {shortfall} covered by confirmed credits due today"
    if position.redemption_pending >= shortfall:
        return Funding.SWEEP_PENDING, f"shortfall {shortfall} covered by a redemption in flight"
    if position.facility_headroom is not None:
        return (
            Funding.CAP_BREACH,
            f"shortfall {shortfall} exceeds facility headroom {position.facility_headroom}",
        )
    return Funding.WILL_FAIL, f"shortfall {shortfall} with nothing to cover it"


# ---- the gate --------------------------------------------------------------------------------


@dataclass(frozen=True)
class RouteRequest:
    payment_id: str
    currency: str
    amount: Decimal
    value_date: date
    need: FinalityNeed = FinalityNeed.SAME_DAY_FINAL
    beneficiary_on_us: bool = False
    reachable: frozenset[str] = field(default_factory=frozenset)
    """Interbank rails the beneficiary's bank can receive on (from reference data)."""
    named_rail: str | None = None
    """A rail the client named. It overrides the engine's choice; it is never swapped."""


@dataclass(frozen=True)
class Assessment:
    rail: str
    eligible: bool
    unresolved: bool
    reasons: tuple[str, ...]
    fee: str
    settle_minutes: int
    finality: str
    deadline_utc: str | None
    lost_because: str = ""


@dataclass(frozen=True)
class RouteDecision:
    payment_id: str
    disposition: Disposition
    rail: str | None
    funding: Funding
    funding_reason: str
    action: str
    reasons: tuple[str, ...]
    alternatives: tuple[Assessment, ...]
    versions: dict[str, str]

    def as_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["disposition"] = self.disposition.value
        out["funding"] = self.funding.value
        return out


def _client_cutoff(currency: str) -> str:
    return f"CLIENT_CUTOFF_{currency}"


def submission_date(clock: Clock, rail: Rail, value_date: date) -> date | None:
    """The day the payment must be submitted for a rail with lead days, or None if unknown."""
    if rail.lead_business_days == 0:
        return value_date
    window = clock.windows.get(rail.window)
    if window is None or not window.calendars:
        return None
    day, left = value_date, rail.lead_business_days
    for _ in range(20):
        day -= timedelta(days=1)
        try:
            statuses = [clock.calendars[c].business_day(day)[0] for c in window.calendars]
        except (KeyError, ValueError):
            return None  # a calendar we do not hold: unknown, never a guessed date (CTRL-1)
        if any(s not in (LegStatus.REACHABLE, LegStatus.NOT_REACHABLE) for s in statuses):
            return None
        if all(s is LegStatus.REACHABLE for s in statuses):
            left -= 1
            if left == 0:
                return day
    return None


def assess(rail: Rail, req: RouteRequest, clock: Clock, now: datetime) -> Assessment:
    """One rail against one payment: eligible, ineligible (with reasons) or unresolved."""
    reasons: list[str] = []
    unresolved = False
    deadline: str | None = None

    if rail.status != "ENABLED":
        reasons.append("rail is disabled in the simulator")
    if rail.is_on_us and not req.beneficiary_on_us:
        reasons.append("beneficiary is not on Talvane's ledger")
    if not rail.is_on_us and req.beneficiary_on_us:
        reasons.append("beneficiary is on-us; no interbank rail is needed")
    if not rail.is_on_us and not req.beneficiary_on_us and rail.id not in req.reachable:
        reasons.append("beneficiary's bank is not reachable on this rail")
    cap, whose = rail.effective_cap()
    if cap is not None and req.amount > cap:
        reasons.append(f"amount {req.amount} is above the {whose} of {cap}")
    if rail.finality not in ACCEPTS[req.need]:
        reasons.append(f"finality {rail.finality.value} does not meet {req.need.value}")
    if req.need is FinalityNeed.IMMEDIATE and not rail.is_instant:
        reasons.append("not an instant rail")

    if rail.status == "ENABLED":
        submit = submission_date(clock, rail, req.value_date)
        if submit is None:
            unresolved = True
            reasons.append("submission day for the value date cannot be determined")
        else:
            legs = [Leg(rail.window, submit)]
            if not rail.is_instant:
                legs.insert(0, Leg(_client_cutoff(req.currency), submit))
            route = clock.route_status(legs, now)
            for leg in route.legs:
                if leg.status is LegStatus.REACHABLE:
                    if leg.deadline_utc and leg.window_id == rail.window:
                        deadline = leg.deadline_utc.isoformat()
                    continue
                if leg.status is LegStatus.UNRESOLVED:
                    unresolved = True
                reasons.append(f"{leg.window_id}: {leg.reason}")

    eligible = not reasons
    return Assessment(
        rail.id,
        eligible,
        unresolved and not eligible,
        tuple(reasons),
        str(rail.fee),
        rail.settle_minutes,
        rail.finality.value,
        deadline,
    )


def decide(
    req: RouteRequest,
    position: Position,
    register: RailRegister,
    clock: Clock,
    now: datetime,
) -> RouteDecision:
    """The rail gate. Pure: the same inputs always give the same decision."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    versions = {"rails": register.version, **clock.versions()}
    if not req.amount.is_finite() or req.amount <= 0:
        return RouteDecision(
            req.payment_id, Disposition.BLOCK, None, Funding.INDETERMINATE,
            "no funding check for an invalid amount", "Do not send",
            (f"amount {req.amount} is not a positive payment (review CTRL-1, F04)",), (), versions,
        )  # fmt: skip
    fund, fund_reason = funding(position, req.amount)

    def out(
        disposition: Disposition,
        rail: str | None,
        reasons: list[str],
        alts: list[Assessment],
    ) -> RouteDecision:
        action = FUNDING_ACTION[fund] if disposition is not Disposition.BLOCK else "Do not send"
        if disposition is Disposition.INDETERMINATE:
            action = "Refuse to assert; escalate"
        return RouteDecision(
            req.payment_id, disposition, rail, fund, fund_reason, action,
            tuple(reasons), tuple(alts), versions,
        )  # fmt: skip

    try:
        currency = Currency(req.currency)
    except ValueError:
        return out(Disposition.BLOCK, None, [f"unknown currency {req.currency}"], [])
    if currency not in ENABLED_CURRENCIES:
        return out(Disposition.BLOCK, None, [f"{currency} is disabled (rule B15)"], [])

    assessed = [assess(r, req, clock, now) for r in register.for_currency(req.currency)]
    if req.named_rail is not None:
        named = next((a for a in assessed if a.rail == req.named_rail), None)
        if named is None:
            return out(
                Disposition.BLOCK, None,
                [f"the rail you named, {req.named_rail}, does not carry {req.currency}"], assessed,
            )  # fmt: skip
        others = [
            Assessment(**{**asdict(a), "lost_because": "the client named another rail"})
            for a in assessed
            if a.rail != req.named_rail
        ]
        if not named.eligible:
            kind = Disposition.INDETERMINATE if named.unresolved else Disposition.BLOCK
            reasons = [
                f"the rail you named, {named.rail}, cannot carry this payment: "
                + "; ".join(named.reasons),
                "the engine does not swap a rail the client named",
            ]
            return out(kind, None, reasons, [named, *others])
        assessed = [named, *others]
        chosen = named
    else:
        eligible = sorted(
            (a for a in assessed if a.eligible),
            key=lambda a: (Decimal(a.fee), a.settle_minutes, a.rail),
        )
        if not eligible:
            if any(a.unresolved for a in assessed):
                return out(
                    Disposition.INDETERMINATE, None,
                    ["no rail is confirmed for this value date and some cannot be determined"],
                    assessed,
                )  # fmt: skip
            return out(
                Disposition.BLOCK, None,
                ["no rail can meet the instructed value date and finality; the engine never "
                 "moves a value date later than instructed"],
                assessed,
            )  # fmt: skip
        chosen = eligible[0]
        ranked = []
        for a in assessed:
            if a.rail == chosen.rail:
                ranked.append(a)
            elif not a.eligible:
                ranked.append(Assessment(**{**asdict(a), "lost_because": "not eligible"}))
            elif Decimal(a.fee) > Decimal(chosen.fee):
                diff = Decimal(a.fee) - Decimal(chosen.fee)
                ranked.append(Assessment(**{**asdict(a), "lost_because": f"costs {diff} more"}))
            elif a.settle_minutes > chosen.settle_minutes:
                ranked.append(
                    Assessment(**{**asdict(a), "lost_because": "same cost, slower settlement"})
                )
            else:
                ranked.append(
                    Assessment(**{**asdict(a), "lost_because": "tie broken by rail name"})
                )
        assessed = ranked

    reasons = [f"{chosen.rail}: meets the value date and {req.need.value} finality"]
    if fund is Funding.FUNDED:
        return out(Disposition.PASS, chosen.rail, reasons, assessed)
    if fund is Funding.INDETERMINATE:
        return out(Disposition.INDETERMINATE, chosen.rail, [*reasons, fund_reason], assessed)
    return out(Disposition.HOLD, chosen.rail, [*reasons, fund_reason], assessed)


# ---- recording and replay ---------------------------------------------------------------------


def request_to_dict(req: RouteRequest) -> dict[str, Any]:
    return {
        "payment_id": req.payment_id,
        "currency": req.currency,
        "amount": str(req.amount),
        "value_date": req.value_date.isoformat(),
        "need": req.need.value,
        "beneficiary_on_us": req.beneficiary_on_us,
        "reachable": sorted(req.reachable),
        "named_rail": req.named_rail,
    }


def request_from_dict(d: dict[str, Any]) -> RouteRequest:
    return RouteRequest(
        d["payment_id"], d["currency"], Decimal(d["amount"]), date.fromisoformat(d["value_date"]),
        FinalityNeed(d["need"]), bool(d["beneficiary_on_us"]), frozenset(d["reachable"]),
        d["named_rail"],
    )  # fmt: skip


def position_to_dict(p: Position) -> dict[str, str | None]:
    return {k: (None if v is None else str(v)) for k, v in asdict(p).items()}


def position_from_dict(d: dict[str, str | None]) -> Position:
    return Position(**{k: (None if v is None else Decimal(v)) for k, v in d.items()})


def record(
    req: RouteRequest, position: Position, decision: RouteDecision, now: datetime
) -> dict[str, Any]:
    """Everything needed to replay the decision and check it (rule B18)."""
    return {
        "inputs": {
            "request": request_to_dict(req),
            "position": position_to_dict(position),
            "now": now.isoformat(),
        },
        "decision": decision.as_dict(),
    }


def replay(recorded: dict[str, Any], register: RailRegister, clock: Clock) -> bool:
    """True if the recorded inputs give the recorded decision under the recorded versions."""
    decision = decide(
        request_from_dict(recorded["inputs"]["request"]),
        position_from_dict(recorded["inputs"]["position"]),
        register,
        clock,
        datetime.fromisoformat(recorded["inputs"]["now"]),
    )
    return bool(json.loads(json.dumps(decision.as_dict())) == recorded["decision"])


# ---- status transitions by finality class (rule B4) -------------------------------------------

TRANSITIONS: dict[Finality, dict[str, frozenset[str]]] = {
    Finality.GROSS_FINAL: {
        "SUBMITTED": frozenset({"QUEUED", "SETTLED", "REJECTED", "UNRESOLVED"}),
        "QUEUED": frozenset({"SETTLED", "REJECTED", "UNRESOLVED"}),
        "UNRESOLVED": frozenset({"SETTLED", "REJECTED"}),
        "SETTLED": frozenset(),
        "REJECTED": frozenset(),
    },
    Finality.FINAL_ON_RELEASE_NETTED: {
        "SUBMITTED": frozenset({"QUEUED", "REJECTED", "UNRESOLVED"}),
        "QUEUED": frozenset({"RELEASED_FINAL", "REJECTED", "UNRESOLVED"}),
        "UNRESOLVED": frozenset({"RELEASED_FINAL", "REJECTED"}),
        "RELEASED_FINAL": frozenset(),
        "REJECTED": frozenset(),
    },
    Finality.DEFERRED_NET: {
        "SUBMITTED": frozenset({"ACCEPTED", "REJECTED", "UNRESOLVED"}),
        "ACCEPTED": frozenset({"SETTLED_NET", "RETURNED", "UNRESOLVED"}),
        "UNRESOLVED": frozenset({"ACCEPTED", "SETTLED_NET", "REJECTED", "RETURNED"}),
        "SETTLED_NET": frozenset({"RETURNED"}),
        "RETURNED": frozenset(),
        "REJECTED": frozenset(),
    },
    Finality.LEDGER_FINAL: {
        "SUBMITTED": frozenset({"POSTED", "REJECTED"}),
        "POSTED": frozenset(),
        "REJECTED": frozenset(),
    },
    Finality.CORRESPONDENT_DEPENDENT: {
        "SUBMITTED": frozenset({"ACKNOWLEDGED", "REJECTED", "UNRESOLVED"}),
        "ACKNOWLEDGED": frozenset({"CREDITED", "REJECTED", "UNRESOLVED"}),
        "UNRESOLVED": frozenset({"CREDITED", "REJECTED"}),
        "CREDITED": frozenset(),
        "REJECTED": frozenset(),
    },
}
"""Allowed rail status changes per finality class. A return on a final rail is a new
payment back, never a reversal of the original's status."""


def transition(finality: Finality, current: str, new: str) -> str:
    allowed = TRANSITIONS[finality].get(current)
    if allowed is None:
        raise RailError(f"{current} is not a status for {finality.value}")
    if new not in allowed:
        raise RailError(f"{finality.value}: {current} cannot become {new}; finality is a fact")
    return new


def check_register(register: RailRegister, clock: Clock) -> list[str]:
    """Consistency problems between the register and the windows (empty means consistent)."""
    problems = []
    for rail in register.rails.values():
        window = clock.windows.get(rail.window)
        if window is None:
            problems.append(f"{rail.id}: window {rail.window} is not in windows.json")
            continue
        if rail.status == "ENABLED" and window.status == "DISABLED":
            problems.append(f"{rail.id}: enabled on a disabled window")
        if rail.currency not in ("ANY", *[c.value for c in Currency]):
            problems.append(f"{rail.id}: unknown currency {rail.currency}")
        enabled = rail.currency == "ANY" or Currency(rail.currency) in ENABLED_CURRENCIES
        if rail.status == "ENABLED" and not enabled:
            problems.append(f"{rail.id}: enabled for a disabled currency")
        if rail.cap_status == "SOURCED" and rail.cap is None:
            problems.append(f"{rail.id}: SOURCED cap with no figure")
    return problems
