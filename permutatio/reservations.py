"""Reservations: funds and standing-authority capacity, reserved atomically.

Charter rules B1, B20, B21, B22, B23 and Annex G2.

The decision itself is a pure function, :func:`decide`, over inputs that are
captured in full in the decision record. The engine gathers those inputs from
the ledger and reference data, records them, applies the decision, and posts,
all in one transaction. Replay (``permutatio.record``) runs :func:`decide`
again on the recorded inputs, never on live values.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from permutatio.errors import PermutatioError
from permutatio.ledger import EventStore, Ledger, PositionState, Posting
from permutatio.money import ENABLED_CURRENCIES, Currency, Money, round_against_release
from permutatio.refdata import ReferenceData


class Authority(StrEnum):
    STANDING = "STANDING"
    """Released under a standing instruction, with no human approving this payment."""
    HUMAN_APPROVED = "HUMAN_APPROVED"
    """A person approved this payment (maker-checker is enforced in a later order)."""


class Outcome(StrEnum):
    RESERVED = "RESERVED"
    REFUSED_DISABLED = "REFUSED_DISABLED"
    REFUSED_STALE_RATE = "REFUSED_STALE_RATE"
    REFUSED_INSUFFICIENT_FUNDS = "REFUSED_INSUFFICIENT_FUNDS"
    REFUSED_ORIGINAL_UNRESOLVED = "REFUSED_ORIGINAL_UNRESOLVED"
    REFUSED_NO_APPROVAL = "REFUSED_NO_APPROVAL"
    DISABLED_UNATTENDED = "DISABLED_UNATTENDED"
    REQUIRES_CHECKER_AND_SECOND_CHANNEL = "REQUIRES_CHECKER_AND_SECOND_CHANNEL"
    REQUIRES_HUMAN_GROUP_LIMIT = "REQUIRES_HUMAN_GROUP_LIMIT"
    REQUIRES_HUMAN_PLATFORM_CAP = "REQUIRES_HUMAN_PLATFORM_CAP"
    REFUSED_DUPLICATE_PAYMENT = "REFUSED_DUPLICATE_PAYMENT"
    REFUSED_INVALID_AMOUNT = "REFUSED_INVALID_AMOUNT"


class ReservationStatus(StrEnum):
    RESERVED = "RESERVED"
    IN_FLIGHT = "IN_FLIGHT"
    UNRESOLVED = "UNRESOLVED"
    SETTLED = "SETTLED"
    RESOLVED_NOT_EXECUTED = "RESOLVED_NOT_EXECUTED"
    RELEASED = "RELEASED"


ACTIVE_STATUSES = frozenset(
    {ReservationStatus.RESERVED, ReservationStatus.IN_FLIGHT, ReservationStatus.UNRESOLVED}
)
"""Statuses that still commit funds and capacity (rule B20)."""

_ALLOWED_TRANSITIONS: dict[ReservationStatus, frozenset[ReservationStatus]] = {
    ReservationStatus.RESERVED: frozenset(
        {ReservationStatus.IN_FLIGHT, ReservationStatus.RELEASED}
    ),
    ReservationStatus.IN_FLIGHT: frozenset(
        {ReservationStatus.SETTLED, ReservationStatus.UNRESOLVED, ReservationStatus.RELEASED}
    ),
    ReservationStatus.UNRESOLVED: frozenset(
        {ReservationStatus.SETTLED, ReservationStatus.RESOLVED_NOT_EXECUTED}
    ),
    # Evidence of execution (a Fed receipt) overrides a not-executed resolution while the
    # cash is still held: finality is a fact (review CTRL-1, F01).
    ReservationStatus.RESOLVED_NOT_EXECUTED: frozenset(
        {ReservationStatus.RELEASED, ReservationStatus.SETTLED}
    ),
    ReservationStatus.SETTLED: frozenset(),
    ReservationStatus.RELEASED: frozenset(),
}


_HELD_STATE: dict[ReservationStatus, PositionState] = {
    ReservationStatus.RESERVED: PositionState.RESERVED,
    ReservationStatus.IN_FLIGHT: PositionState.IN_FLIGHT,
    ReservationStatus.UNRESOLVED: PositionState.UNRESOLVED,
    ReservationStatus.RESOLVED_NOT_EXECUTED: PositionState.UNRESOLVED,
}
"""Where a reservation's money sits on the ledger while the reservation is open."""


class IdempotencyConflict(PermutatioError):
    """A request key reused for a different instruction (ORDER 1H, H7)."""


NOT_EXECUTED_STATUSES = frozenset(
    {ReservationStatus.RELEASED.value, ReservationStatus.RESOLVED_NOT_EXECUTED.value}
)
"""Statuses that prove the money never left: excluded from authorized-value windows."""


class TransitionRefused(PermutatioError):
    """A reservation status change that the rules do not allow."""


@dataclass(frozen=True)
class RateQuote:
    """A synthetic reference rate: US dollars per one unit of ``currency``."""

    currency: Currency
    usd_per_unit: Decimal
    as_of: datetime
    source: str


@dataclass(frozen=True)
class ReservationRequest:
    request_key: str
    payment_id: str
    obligation_id: str
    client_id: str
    debit_account_id: str
    beneficiary_id: str
    underlying_debtor: str
    underlying_creditor: str
    amount: Money
    authority: Authority
    batch_id: str | None = None
    approval_ref: str | None = None
    replaces_payment_id: str | None = None
    channel: str = "API"
    agent_id: str | None = None


@dataclass(frozen=True)
class ActiveReservation:
    reservation_id: str
    payment_id: str
    obligation_id: str
    group_id: str
    beneficiary_id: str
    underlying_debtor: str
    underlying_creditor: str
    batch_id: str | None
    currency: str
    amount: str
    usd_equivalent: str
    authority: str
    status: str
    created_at: str


@dataclass(frozen=True)
class DecisionInputs:
    """Everything :func:`decide` reads. Captured verbatim in the decision record."""

    request: dict[str, Any]
    group_id: str
    segment: str
    per_payment_ceiling_usd: str
    group_outstanding_limit_usd: str
    unattended_release_enabled: bool
    platform_cap_usd: str
    currency_cap: str
    window_hours: int
    max_rate_age_minutes: int
    rate: dict[str, str]
    now: str
    available_funds: str
    original_status: str | None
    active: list[dict[str, Any]] = field(default_factory=list)
    versions: dict[str, str] = field(default_factory=dict)
    window: list[dict[str, Any]] | None = None
    """Value authorized in the linkage window, any status except never-executed (H6).
    None on decisions recorded before ORDER 1H, which used ``active`` instead."""
    duplicate_of: str | None = None
    """A reservation already holding this payment identifier (H7)."""


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    reasons: tuple[str, ...]
    usd_equivalent: str | None
    matched_reservations: tuple[str, ...] = ()
    measures: dict[str, str] = field(default_factory=dict)
    """The numbers the decision turned on, so explanations never retype them (H5)."""


def _aggregation_match(req: dict[str, Any], group_id: str, r: dict[str, Any]) -> bool:
    if r["group_id"] != group_id:
        return False
    return (
        r["beneficiary_id"] == req["beneficiary_id"]
        or (
            r["underlying_debtor"] == req["underlying_debtor"]
            and r["underlying_creditor"] == req["underlying_creditor"]
        )
        or r["obligation_id"] == req["obligation_id"]
        or (req.get("batch_id") is not None and r["batch_id"] == req["batch_id"])
    )


def decide(inputs: DecisionInputs) -> Decision:
    """The pure reservation decision. Same inputs, same decision, always."""
    req = inputs.request
    currency = Currency(req["currency"])
    amount = Decimal(req["amount"])
    now = datetime.fromisoformat(inputs.now)

    # 0. A payment amount is finite and positive (review CTRL-1, F04). Signed amounts are for
    # posting lines, never for payments: a negative payment would reverse the arithmetic.
    if not amount.is_finite() or amount <= 0:
        return Decision(
            Outcome.REFUSED_INVALID_AMOUNT, (f"amount {amount} is not a positive payment",), None
        )

    # 1. Disabled currency on the debit leg (rule B15).
    if currency not in ENABLED_CURRENCIES:
        return Decision(Outcome.REFUSED_DISABLED, (f"{currency} is disabled (rule B15)",), None)

    # 1b. One payment, one reservation (rule B20, ORDER 1H H7).
    if inputs.duplicate_of is not None:
        return Decision(
            Outcome.REFUSED_DUPLICATE_PAYMENT,
            (f"payment {req['payment_id']} is already held by {inputs.duplicate_of}",),
            None,
            (inputs.duplicate_of,),
        )

    # 2. A replacement while the original is not resolved (rule B20).
    # RELEASED is reachable only from RESERVED (never sent) or from RESOLVED_NOT_EXECUTED,
    # so both prove the original did not and cannot execute. SETTLED, IN_FLIGHT, UNRESOLVED
    # or an unknown original all refuse the replacement.
    if req.get("replaces_payment_id") is not None and inputs.original_status not in (
        ReservationStatus.RESOLVED_NOT_EXECUTED.value,
        ReservationStatus.RELEASED.value,
    ):
        return Decision(
            Outcome.REFUSED_ORIGINAL_UNRESOLVED,
            (
                f"original payment status is {inputs.original_status}; a replacement needs "
                "authoritative evidence that the original did not execute (rule B20, Annex G3)",
            ),
            None,
        )

    # 3. Rate: right currency, named source, fresh enough (rule B23).
    rate = inputs.rate
    if rate["currency"] != currency.value or not rate["source"]:
        return Decision(Outcome.REFUSED_STALE_RATE, ("rate does not match or has no source",), None)
    rate_value = Decimal(rate["usd_per_unit"])
    if not rate_value.is_finite() or rate_value <= 0:
        return Decision(
            Outcome.REFUSED_STALE_RATE, (f"rate {rate_value} is not a positive number (F04)",), None
        )
    age = now - datetime.fromisoformat(rate["as_of"])
    if age > timedelta(minutes=inputs.max_rate_age_minutes) or age < timedelta(0):
        return Decision(
            Outcome.REFUSED_STALE_RATE,
            (f"rate age {age} exceeds {inputs.max_rate_age_minutes} minutes (rule B23)",),
            None,
        )
    usd_eq = round_against_release(amount * Decimal(rate["usd_per_unit"]), Currency.USD)

    # 4. Funds: settled cash only (rule B4).
    if Decimal(inputs.available_funds) < amount:
        return Decision(
            Outcome.REFUSED_INSUFFICIENT_FUNDS,
            (f"available settled cash {inputs.available_funds} is below {amount}",),
            str(usd_eq),
        )

    if req["authority"] == Authority.HUMAN_APPROVED.value:
        if not req.get("approval_ref"):
            return Decision(Outcome.REFUSED_NO_APPROVAL, ("no approval reference",), str(usd_eq))
        return Decision(Outcome.RESERVED, ("human approved",), str(usd_eq))

    # Standing authority from here on.
    # 5. Segment switch (rule B21).
    if not inputs.unattended_release_enabled:
        return Decision(
            Outcome.DISABLED_UNATTENDED,
            (f"unattended release is disabled for {inputs.segment} (rule B21)",),
            str(usd_eq),
        )

    ceiling = Decimal(inputs.per_payment_ceiling_usd)
    # 6. Per-payment ceiling (Annex E3).
    base = {"usd_equivalent": str(usd_eq), "ceiling_usd": str(ceiling)}
    if usd_eq > ceiling:
        return Decision(
            Outcome.REQUIRES_CHECKER_AND_SECOND_CHANNEL,
            (f"USD equivalent {usd_eq} exceeds the {inputs.segment} ceiling {ceiling}",),
            str(usd_eq),
            measures=base,
        )

    window_start = now - timedelta(hours=inputs.window_hours)
    population = inputs.window if inputs.window is not None else inputs.active
    in_window = [r for r in population if datetime.fromisoformat(r["created_at"]) >= window_start]
    standing_active = [r for r in inputs.active if r["authority"] == Authority.STANDING.value]

    # 7. Anti-structuring and linked obligations (rule B23): value authorized in the
    # window, settled or not, so a payment cannot leave the count by settling (H6).
    linked = [r for r in in_window if _aggregation_match(req, inputs.group_id, r)]
    linked_total = sum((Decimal(r["usd_equivalent"]) for r in linked), Decimal(0)) + usd_eq
    linked_measures = {
        **base,
        "linked_total_usd": str(linked_total),
        "window_hours": str(inputs.window_hours),
        "linked_count": str(len(linked) + 1),
    }
    if linked_total > ceiling:
        return Decision(
            Outcome.REQUIRES_CHECKER_AND_SECOND_CHANNEL,
            (
                f"linked instructions total {linked_total} in the {inputs.window_hours}-hour "
                f"window, above the ceiling {ceiling} (rule B23)",
            ),
            str(usd_eq),
            tuple(r["reservation_id"] for r in linked),
            linked_measures,
        )

    # 8. Client-group outstanding limit (Annex G2): exposure still open, whoever approved it.
    exposure = inputs.active if inputs.window is not None else standing_active
    group_total = (
        sum(
            (Decimal(r["usd_equivalent"]) for r in exposure if r["group_id"] == inputs.group_id),
            Decimal(0),
        )
        + usd_eq
    )
    group_measures = {
        **linked_measures,
        "group_outstanding_usd": str(group_total),
        "group_limit_usd": inputs.group_outstanding_limit_usd,
    }
    if group_total > Decimal(inputs.group_outstanding_limit_usd):
        return Decision(
            Outcome.REQUIRES_HUMAN_GROUP_LIMIT,
            (
                f"this payment would bring group outstanding to {group_total}, above the "
                f"limit {inputs.group_outstanding_limit_usd}",
            ),
            str(usd_eq),
            measures=group_measures,
        )

    # 9. Platform caps (Annex G2): group-wide USD and per-currency liquidity share.
    platform_total = (
        sum((Decimal(r["usd_equivalent"]) for r in standing_active), Decimal(0)) + usd_eq
    )
    if platform_total > Decimal(inputs.platform_cap_usd):
        return Decision(
            Outcome.REQUIRES_HUMAN_PLATFORM_CAP,
            (f"platform unattended in flight {platform_total} exceeds {inputs.platform_cap_usd}",),
            str(usd_eq),
        )
    currency_total = (
        sum(
            (Decimal(r["amount"]) for r in standing_active if r["currency"] == currency.value),
            Decimal(0),
        )
        + amount
    )
    if currency_total > Decimal(inputs.currency_cap):
        return Decision(
            Outcome.REQUIRES_HUMAN_PLATFORM_CAP,
            (f"{currency} unattended in flight {currency_total} exceeds {inputs.currency_cap}",),
            str(usd_eq),
        )

    return Decision(
        Outcome.RESERVED, ("within standing authority",), str(usd_eq), measures=group_measures
    )


def _request_dict(req: ReservationRequest) -> dict[str, Any]:
    data = asdict(req)
    data.pop("amount")
    data["amount"] = str(req.amount.amount)
    data["currency"] = req.amount.currency.value
    data["authority"] = req.authority.value
    return data


class ReservationEngine:
    def __init__(self, store: EventStore, ledger: Ledger, refdata: ReferenceData) -> None:
        self.store = store
        self.ledger = ledger
        self.refdata = refdata

    # ---- read side ------------------------------------------------------
    def _reservations(self) -> dict[str, dict[str, Any]]:
        """Current reservations, folded from the append-only events."""
        out: dict[str, dict[str, Any]] = {}
        for event in self.store.events():
            if event.kind == "RESERVATION_CREATED":
                out[event.payload["reservation_id"]] = dict(event.payload)
            elif event.kind == "RESERVATION_STATUS":
                out[event.payload["reservation_id"]]["status"] = event.payload["status"]
        return out

    def reservations(self) -> list[dict[str, Any]]:
        """Every reservation with its current status (a read model; it changes nothing)."""
        return list(self._reservations().values())

    def status(self, reservation_id: str) -> ReservationStatus:
        return ReservationStatus(self._reservations()[reservation_id]["status"])

    def status_of_payment(self, payment_id: str) -> str | None:
        for r in self._reservations().values():
            if r["payment_id"] == payment_id:
                return str(r["status"])
        return None

    def active(self) -> list[dict[str, Any]]:
        return [r for r in self._reservations().values() if r["status"] in ACTIVE_STATUSES]

    # ---- write side -----------------------------------------------------
    def reserve(self, request: ReservationRequest, rate: RateQuote, now: datetime) -> Decision:
        """Decide, record and (if reserved) post, in one transaction."""
        debit_account = self.ledger.account(request.debit_account_id)
        if debit_account.currency is not request.amount.currency:
            raise ValueError(
                f"request currency {request.amount.currency} does not match debit account "
                f"currency {debit_account.currency}"
            )
        if self.refdata.group_of(debit_account.owner) != self.refdata.group_of(request.client_id):
            raise ValueError("debit account does not belong to the requesting client group")
        with self.store.transaction():
            prior = self.store.find(f"decision:{request.request_key}")
            if prior is not None:
                if prior.payload["inputs"]["request"] != _request_dict(request):
                    raise IdempotencyConflict(
                        f"request key {request.request_key} was already used for a different "
                        "instruction; a changed instruction needs a new key (H7)"
                    )
                d = prior.payload["decision"]
                return Decision(
                    Outcome(d["outcome"]),
                    tuple(d["reasons"]),
                    d["usd_equivalent"],
                    tuple(d["matched_reservations"]),
                    dict(d.get("measures", {})),
                )
            reservations = self._reservations()
            duplicate_of = next(
                (
                    rid
                    for rid, r in reservations.items()
                    if r["payment_id"] == request.payment_id
                    and r["status"] not in NOT_EXECUTED_STATUSES
                ),
                None,
            )
            window = [r for r in reservations.values() if r["status"] not in NOT_EXECUTED_STATUSES]
            group_id = self.refdata.group_of(request.client_id)
            segment = self.refdata.segment_of_group(group_id)
            seg = self.refdata.limits.segments[segment]
            liquidity = self.refdata.liquidity.get(request.amount.currency, Decimal(0))
            inputs = DecisionInputs(
                request=_request_dict(request),
                group_id=group_id,
                segment=segment,
                per_payment_ceiling_usd=str(seg.per_payment_ceiling_usd),
                group_outstanding_limit_usd=str(seg.group_outstanding_limit_usd),
                unattended_release_enabled=seg.unattended_release_enabled,
                platform_cap_usd=str(self.refdata.limits.platform_cap_usd),
                currency_cap=str(liquidity * self.refdata.limits.intraday_liquidity_share),
                window_hours=self.refdata.limits.window_hours,
                max_rate_age_minutes=self.refdata.limits.max_rate_age_minutes,
                rate={
                    "currency": rate.currency.value,
                    "usd_per_unit": str(rate.usd_per_unit),
                    "as_of": rate.as_of.isoformat(),
                    "source": rate.source,
                },
                now=now.isoformat(),
                available_funds=str(self.ledger.available(request.debit_account_id, now.date())),
                original_status=self.status_of_payment(request.replaces_payment_id)
                if request.replaces_payment_id
                else None,
                active=self.active(),
                versions=dict(self.refdata.versions),
                window=window,
                duplicate_of=duplicate_of,
            )
            decision = decide(inputs)
            self.store.append(
                f"decision:{request.request_key}",
                "DECISION",
                {
                    "inputs": asdict(inputs),
                    "decision": {
                        "outcome": decision.outcome.value,
                        "reasons": list(decision.reasons),
                        "usd_equivalent": decision.usd_equivalent,
                        "matched_reservations": list(decision.matched_reservations),
                        "measures": dict(decision.measures),
                    },
                },
            )
            self.store.fault("reserve.after_decision")
            if decision.outcome is Outcome.RESERVED:
                reservation_id = f"RSV-{request.request_key}"
                amount = request.amount.amount
                self.ledger.post(
                    [
                        Posting(request.debit_account_id, PositionState.SETTLED_CASH, amount),
                        Posting(request.debit_account_id, PositionState.RESERVED, -amount),
                    ],
                    idempotency_key=f"post:{request.request_key}",
                    memo=f"reserve {request.payment_id}",
                )
                self.store.append(
                    f"created:{request.request_key}",
                    "RESERVATION_CREATED",
                    {
                        "reservation_id": reservation_id,
                        "payment_id": request.payment_id,
                        "obligation_id": request.obligation_id,
                        "group_id": group_id,
                        "beneficiary_id": request.beneficiary_id,
                        "underlying_debtor": request.underlying_debtor,
                        "underlying_creditor": request.underlying_creditor,
                        "batch_id": request.batch_id,
                        "currency": request.amount.currency.value,
                        "amount": str(amount),
                        "usd_equivalent": decision.usd_equivalent,
                        "authority": request.authority.value,
                        "status": ReservationStatus.RESERVED.value,
                        "created_at": now.isoformat(),
                        "debit_account_id": request.debit_account_id,
                    },
                )
            return decision

    def transition(
        self,
        reservation_id: str,
        to: ReservationStatus,
        key: str,
        evidence: str | None = None,
        authorized_by: str | None = None,
        approved_by: str | None = None,
        settlement_account: str | None = None,
        value_date: date | None = None,
    ) -> None:
        """Move a reservation to a new status, and its money with it, in one transaction.

        The ledger always mirrors the status (rule B4): RESERVED, IN_FLIGHT and
        UNRESOLVED hold the amount in the same-named position state;
        RESOLVED_NOT_EXECUTED keeps it held until RELEASED returns it to settled
        cash; SETTLED pays it out against ``settlement_account`` on ``value_date``.
        IN_FLIGHT to RELEASED is allowed only for a definitive market rejection.
        """
        with self.store.transaction():
            if self.store.find(key) is not None:
                return
            current = self._reservations()[reservation_id]
            frm = ReservationStatus(current["status"])
            if to not in _ALLOWED_TRANSITIONS[frm]:
                raise TransitionRefused(f"{frm} to {to} is not permitted (rule B20)")
            if to is ReservationStatus.RESOLVED_NOT_EXECUTED and (
                not evidence or not authorized_by or not approved_by or authorized_by == approved_by
            ):
                raise TransitionRefused(
                    "resolving an UNRESOLVED payment as not executed needs authoritative evidence "
                    "and two different people (Annex G3)"
                )
            amount = Decimal(current["amount"])
            account = current["debit_account_id"]
            held = _HELD_STATE[frm]
            if to is ReservationStatus.SETTLED:
                if settlement_account is None:
                    raise TransitionRefused("settlement needs the account the money leaves from")
                self.ledger.post(
                    [
                        Posting(account, held, amount),
                        Posting(settlement_account, PositionState.SETTLED_CASH, -amount),
                    ],
                    idempotency_key=f"settle-post:{key}",
                    memo=f"settle {reservation_id}",
                    value_date=value_date,
                )
            elif to is ReservationStatus.RELEASED:
                self.ledger.post(
                    [
                        Posting(account, held, amount),
                        Posting(account, PositionState.SETTLED_CASH, -amount),
                    ],
                    idempotency_key=f"release-post:{key}",
                    memo=f"release {reservation_id}",
                )
            elif _HELD_STATE.get(to, held) is not held:
                self.ledger.post(
                    [
                        Posting(account, held, amount),
                        Posting(account, _HELD_STATE[to], -amount),
                    ],
                    idempotency_key=f"move-post:{key}",
                    memo=f"{reservation_id} {frm.value} to {to.value}",
                )
            self.store.append(
                key,
                "RESERVATION_STATUS",
                {
                    "reservation_id": reservation_id,
                    "from": frm.value,
                    "status": to.value,
                    "evidence": evidence,
                    "authorized_by": authorized_by,
                    "approved_by": approved_by,
                },
            )
