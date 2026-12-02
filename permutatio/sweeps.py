"""The sweep engine (ORDER PERMUTATIO-4; charter section 5, section 8.4, rules B4, B6, B15, B16).

Keep each client account at its approved target balance, invest the excess in an
eligible money market fund (MMF), and redeem back when payments need cash.

* **The signed sweep agreement is the authority** (section 5 rule 1, rule B6). It
  needs two different people (the client and the bank). A change to its eligible
  fund list made by an agent without a second, different human blocks the next
  standing sweep.
* **A sweep is sized from a forecast interval, never a point estimate** (section
  8.4 rule 1). A stale forecast, or one missing a critical source such as payroll,
  stops automatic sizing (rule B16).
* **Fund eligibility is code** (section 5 rules 2, 3 and 6, rule B15): currency,
  fund status, investor eligibility by segment, an explicit election for prime
  funds that can charge a liquidity fee, a hard per-fund limit, and for retail
  clients a fund distributed through the modelled broker-dealer.
* **Redemption follows the fund's dealing schedule** (section 5 rules 4 and 5). A
  redemption request is not cash until it settles; a suspended fund's accepted
  redemption is never counted as cash (rule B4, Annex C tests 17 and 18).
* **Every sweep produces evidence** (section 5 rule 7): agreement version, balance
  before and after, fund, shares, price, and the rule that allowed it.

Bank books and the share register are separate legal entities (the bank and the
fund's transfer agent), so each posts its own balanced lines inside one atomic
transaction.

**One release path** (ORDER PERMUTATIO-7). The signed agreement is registered with the
release engine as a standing instruction (its two signers) under a sweep mandate a
person sets. Each execution is staged by the sweep agent, screened, and released leg by
leg at the engine's commit point inside the same transaction as the postings: every leg
is released and posted, or nothing is. A book with no release engine executes nothing.

SIMULATOR, NO REAL MONEY, NOT A BANK.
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

from permutatio.clock import Clock, Leg, LegStatus
from permutatio.errors import PermutatioError
from permutatio.ledger import Account, AccountType, Ledger, PositionState, Posting
from permutatio.money import Currency
from permutatio.rails import Disposition, Position
from permutatio.refdata import DEFAULT_DATA_DIR
from permutatio.release import (
    Directory,
    Mandate,
    Order,
    Provenance,
    ReleaseEngine,
    ReleaseResult,
    StandingInstruction,
)
from permutatio.screening import Watchlist, screen_order

REGISTER_ENTITY = "TFS"
"""Talvane Fund Services LLC, the share register operator (role matrix)."""

CRITICAL_SOURCES = ("payroll", "tax", "fx_funding")
"""Forecast inputs whose absence stops automatic sizing (rule B16)."""

FRESHNESS = timedelta(minutes=60)
"""How old a forecast may be before a sweep built on it is held (section 8.4 rule 5). POLICY."""

SHARE_QUANTUM = Decimal("0.0001")


class SweepError(PermutatioError):
    """A sweep or redemption that must not be executed."""


class Action(StrEnum):
    INVEST = "INVEST"
    REDEEM = "REDEEM"
    NONE = "NONE"


# ---- funds ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Fund:
    id: str
    name: str
    currency: str
    type: str
    manager: str
    nav: Decimal
    dealing_window: str
    settlement_days: int
    tokenized_class: bool
    liquidity_fee_possible: bool
    investor_eligibility: str
    retail_distributor: str | None
    status: str


@dataclass(frozen=True)
class FundRegister:
    version: str
    funds: dict[str, Fund]

    @classmethod
    def load(cls, data_dir: Path = DEFAULT_DATA_DIR) -> FundRegister:
        doc: dict[str, Any] = json.loads((data_dir / "funds.json").read_text(encoding="utf-8"))
        funds = {
            f["id"]: Fund(
                f["id"],
                f["name"],
                f["currency"],
                f["type"],
                f["manager"],
                Decimal(f["nav"]),
                f["dealing_window"],
                int(f["settlement_days"]),
                bool(f["tokenized_class"]),
                bool(f["liquidity_fee_possible"]),
                f["investor_eligibility"],
                f.get("retail_distributor"),
                f["status"],
            )  # fmt: skip
            for f in doc["funds"]
        }
        return cls(doc["version"], funds)

    def with_status(self, fund_id: str, status: str) -> FundRegister:
        """A copy with one fund's status changed (for suspension scenarios)."""
        funds = dict(self.funds)
        old = funds[fund_id]
        funds[fund_id] = Fund(**{**asdict(old), "status": status})
        return FundRegister(self.version, funds)


ELIGIBLE_BY_SEGMENT: dict[str, frozenset[str]] = {
    "RETAIL": frozenset({"ALL"}),
    "COMMERCIAL": frozenset({"ALL", "PROFESSIONAL_ONLY"}),
    "LMNC": frozenset({"ALL", "PROFESSIONAL_ONLY", "INSTITUTIONAL_ONLY"}),
    "INSTITUTIONAL": frozenset({"ALL", "PROFESSIONAL_ONLY", "INSTITUTIONAL_ONLY"}),
}
"""Which investor-eligibility classes each segment may sweep into. ACCREDITED_ONLY is
never reached by a standing sweep: it needs an investor-level determination."""


# ---- the agreement and the forecast -------------------------------------------------------------


@dataclass(frozen=True)
class FundListChange:
    changed_by: str
    changed_by_kind: str
    """HUMAN or AGENT."""
    approved_by: str | None


@dataclass(frozen=True)
class SweepAgreement:
    id: str
    version: str
    client_id: str
    segment: str
    account_id: str
    entity: str
    currency: str
    target: Decimal
    eligible_funds: tuple[str, ...]
    max_per_fund: Decimal
    approved_by_client: str
    approved_by_bank: str
    tokenized_allowed: bool = False
    prime_election: bool = False
    retail_distributor: str | None = None
    fund_list_changes: tuple[FundListChange, ...] = ()
    required_sources: tuple[str, ...] = CRITICAL_SOURCES


@dataclass(frozen=True)
class Forecast:
    """Net outflows expected from the account until the next sweep."""

    as_of: datetime
    point: Decimal
    low: Decimal | None
    high: Decimal | None
    level: Decimal | None
    sources: frozenset[str] = field(default_factory=lambda: frozenset(CRITICAL_SOURCES))


# ---- decisions ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Leg_:
    fund: str
    amount: Decimal
    shares: Decimal
    nav: Decimal
    settles_on: date | None


@dataclass(frozen=True)
class SweepDecision:
    agreement: str
    agreement_version: str
    action: Action
    disposition: Disposition
    legs: tuple[Leg_, ...]
    reasons: tuple[str, ...]
    considered: tuple[tuple[str, str], ...]
    """Every fund considered and why it was used or not."""
    balance_before: Decimal
    required_balance: Decimal | None

    @property
    def total(self) -> Decimal:
        return sum((leg.amount for leg in self.legs), Decimal(0))


SWEEP_PEOPLE: dict[str, str] = Directory.load().people
"""Login to registered person. Two logins of one person are one person, so a signer cannot
be their own second approver by using another login (rule B7; review CTRL-1, F07). SYNTHETIC."""


def _authority_problem(a: SweepAgreement, people: dict[str, str] = SWEEP_PEOPLE) -> str | None:
    client, bank = people.get(a.approved_by_client), people.get(a.approved_by_bank)
    if client is None or bank is None:
        return "the sweep agreement is not signed by two registered people (rule B6)"
    if client == bank:
        return "the sweep agreement needs two different people (rule B6)"
    for change in a.fund_list_changes:
        approver = people.get(change.approved_by) if change.approved_by else None
        maker = people.get(change.changed_by, change.changed_by)
        if change.changed_by_kind != "HUMAN" and (approver is None or approver == maker):
            return (
                f"the eligible fund list was changed by {change.changed_by} (an agent) without "
                "a second human; standing sweeps stop until a person approves (rule B6)"
            )
        if approver is None or approver == maker:
            return "the eligible fund list was changed without a second person (rule B6)"
    return None


def _forecast_problem(
    f: Forecast | None, a: SweepAgreement, now: datetime
) -> tuple[str, str] | None:
    """(disposition, reason) if the forecast cannot size a sweep, else None."""
    if f is None:
        return "HOLD", "no forecast; automatic sizing stopped"
    if f.low is None or f.high is None or f.level is None:
        return "BLOCK", "a sweep sized on a point estimate with no interval is refused (8.4 rule 1)"
    if not all(x.is_finite() for x in (f.point, f.low, f.high, f.level)):
        return "BLOCK", "the forecast contains a figure that is not a number"
    if not (Decimal(0) < f.level < Decimal(1)):
        return "BLOCK", f"forecast confidence level {f.level} is not between 0 and 1"
    if not (f.low <= f.point <= f.high):
        return "BLOCK", "the forecast interval does not contain its point estimate"
    missing = [s for s in a.required_sources if s not in f.sources]
    if missing:
        return (
            "HOLD",
            f"critical forecast source missing ({', '.join(missing)}); sizing stopped (B16)",
        )
    if f.as_of > now:
        return "HOLD", f"forecast is dated {f.as_of}, after now ({now}); clock error, not used"
    if now - f.as_of > FRESHNESS:
        return "HOLD", f"forecast is {now - f.as_of} old, beyond the {FRESHNESS} freshness gate"
    return None


def fund_check(fund: Fund | None, a: SweepAgreement, fund_id: str) -> str | None:
    """Why a fund cannot take this agreement's sweep, or None if it can."""
    if fund is None:
        return "not in the fund register"
    if fund.currency != a.currency:
        return f"fund currency {fund.currency} is not {a.currency}"
    if fund.status != "ACTIVE":
        return f"fund is {fund.status}"
    if fund.investor_eligibility not in ELIGIBLE_BY_SEGMENT.get(a.segment, frozenset()):
        return f"investor eligibility {fund.investor_eligibility} excludes {a.segment} clients"
    if a.segment == "RETAIL" and (
        fund.retail_distributor is None or fund.retail_distributor != a.retail_distributor
    ):
        return "a retail sweep needs a fund distributed through the modelled broker-dealer (B15)"
    if fund.liquidity_fee_possible and not a.prime_election:
        return "fund can charge a liquidity fee; the client has not elected it (section 5 rule 2)"
    return None


def dealing_settlement(fund: Fund, clock: Clock, now: datetime) -> tuple[date | None, str]:
    """The date a subscription or redemption placed now settles, from the dealing schedule."""
    window = clock.windows[fund.dealing_window]
    today = now.astimezone(_tz(window.tz)).date()
    status = clock.leg_status(Leg(fund.dealing_window, today), now)
    if status.status is LegStatus.REACHABLE:
        deal = today
    elif status.status is LegStatus.NOT_REACHABLE:
        nxt = clock.next_business_day(window.calendars[0], today) if window.calendars else None
        if nxt is None:
            return None, "next dealing day cannot be determined"
        deal = nxt
    else:
        return None, f"dealing window {fund.dealing_window}: {status.reason}"
    settle = deal
    for _ in range(fund.settlement_days):
        nxt = clock.next_business_day(window.calendars[0], settle)
        if nxt is None:
            return None, "settlement day cannot be determined"
        settle = nxt
    when = "today" if deal == today else f"on {deal} (today's dealing cut-off has passed)"
    return settle, f"deals {when}, settles {settle}"


def _tz(name: str) -> Any:
    from zoneinfo import ZoneInfo

    return ZoneInfo(name)


def _shares(amount: Decimal, nav: Decimal) -> Decimal:
    return (amount / nav).quantize(SHARE_QUANTUM, rounding=ROUND_DOWN)


def plan(
    a: SweepAgreement,
    funds: FundRegister,
    settled_cash: Decimal,
    holdings: dict[str, Decimal],
    forecast: Forecast | None,
    now: datetime,
    clock: Clock,
) -> SweepDecision:
    """Decide today's sweep. Pure: the same inputs always give the same decision."""

    def out(
        action: Action,
        disp: Disposition,
        reasons: list[str],
        legs: list[Leg_] | None = None,
        considered: list[tuple[str, str]] | None = None,
        required: Decimal | None = None,
    ) -> SweepDecision:
        return SweepDecision(
            a.id, a.version, action, disp, tuple(legs or []), tuple(reasons),
            tuple(considered or []), settled_cash, required,
        )  # fmt: skip

    problem = _authority_problem(a)
    if problem:
        return out(Action.NONE, Disposition.BLOCK, [problem])
    if not any(f.currency == a.currency for f in funds.funds.values()):
        return out(
            Action.NONE, Disposition.PASS,
            [f"no eligible fund exists for {a.currency}; cash stays on deposit (section 5 rule 3)"],
        )  # fmt: skip
    fc = _forecast_problem(forecast, a, now)
    if fc:
        return out(Action.NONE, Disposition(fc[0]), [fc[1]])
    assert forecast is not None and forecast.high is not None
    required = a.target + forecast.high
    considered: list[tuple[str, str]] = []

    if settled_cash > required:
        excess = settled_cash - required
        if a.segment == "RETAIL":
            for fid in a.eligible_funds:
                why = fund_check(funds.funds.get(fid), a, fid)
                if why is not None:
                    return out(
                        Action.NONE, Disposition.BLOCK,
                        [f"{fid}: {why}; a retail sweep into an ineligible vehicle is refused"],
                        considered=[(fid, why)], required=required,
                    )  # fmt: skip
        legs: list[Leg_] = []
        left = excess
        for fid in a.eligible_funds:
            fund = funds.funds.get(fid)
            why = fund_check(fund, a, fid)
            if why is not None:
                considered.append((fid, why))
                continue
            assert fund is not None
            headroom = a.max_per_fund - holdings.get(fid, Decimal(0))
            if headroom <= 0:
                considered.append((fid, f"at its per-fund limit {a.max_per_fund}"))
                continue
            take = min(left, headroom)
            settles, how = dealing_settlement(fund, clock, now)
            if settles is None:
                considered.append((fid, how))
                continue
            legs.append(Leg_(fid, take, _shares(take, fund.nav), fund.nav, settles))
            considered.append((fid, f"invest {take}; {how}"))
            left -= take
            if left == 0:
                break
        if not legs:
            return out(
                Action.NONE, Disposition.HOLD,
                ["no eligible fund can take the excess within its limits"], considered=considered,
                required=required,
            )  # fmt: skip
        reasons = [
            f"excess {excess} over the target {a.target} plus the forecast high {forecast.high}"
        ]
        if left > 0:
            reasons.append(f"{left} stays on deposit: every eligible fund is at its limit")
        return out(Action.INVEST, Disposition.PASS, reasons, legs, considered, required)

    if settled_cash < required:
        need = required - settled_cash
        legs = []
        left = need
        for fid, held in sorted(holdings.items()):
            if held <= 0 or left <= 0:
                continue
            fund = funds.funds.get(fid)
            if fund is None:
                considered.append((fid, "not in the fund register"))
                continue
            if fund.status != "ACTIVE":
                considered.append((fid, f"fund is {fund.status}; nothing can be redeemed"))
                continue
            take = min(left, held)
            settles, how = dealing_settlement(fund, clock, now)
            if settles is None:
                considered.append((fid, how))
                continue
            legs.append(Leg_(fid, take, _shares(take, fund.nav), fund.nav, settles))
            considered.append((fid, f"redeem {take}; {how}"))
            left -= take
        if not legs:
            return out(
                Action.NONE, Disposition.HOLD,
                [f"cash is {need} short of the target plus forecast high, and no holding can be "
                 "redeemed"], considered=considered, required=required,
            )  # fmt: skip
        reasons = [f"shortfall {need} against the target {a.target} plus the forecast high"]
        if left > 0:
            reasons.append(f"{left} is still short after every redeemable holding")
        disp = Disposition.PASS if left == 0 else Disposition.HOLD
        return out(Action.REDEEM, disp, reasons, legs, considered, required)

    return out(Action.NONE, Disposition.PASS, ["the account is at its target"], required=required)


# ---- execution on the books ---------------------------------------------------------------------


class _NotReleased(Exception):
    """Internal: a leg was not released; the transaction rolls back."""

    def __init__(self, result: ReleaseResult) -> None:
        super().__init__(result.reason)
        self.result = result


def _version_number(version: str) -> int:
    digits = "".join(ch for ch in version if ch.isdigit())
    return int(digits) if digits else 1


def _mandate_id(a: SweepAgreement) -> str:
    return f"SIM-MND-SWEEP-{a.id.removeprefix('SIM-')}"


def shares_account(client_id: str, fund_id: str) -> str:
    return f"SIM-SHR-{client_id.removeprefix('SIM-')}-{fund_id.removeprefix('SIM-FUND-')}"


def issued_account(fund_id: str) -> str:
    return f"SIM-SHR-ISSUED-{fund_id.removeprefix('SIM-FUND-')}"


@dataclass
class SweepBook:
    """Executes sweep decisions on the ledger and keeps the evidence (section 5 rule 7)."""

    ledger: Ledger
    funds: FundRegister
    cash_account: dict[str, str]
    """Settlement account of each bank entity, for example {"TB-NA": "SIM-CB-NA-USD"}."""
    suspense_account: dict[str, str]
    clock: Clock = field(default_factory=Clock)
    release: ReleaseEngine | None = None
    """The one release path. Without it nothing executes (fail closed, ORDER PERMUTATIO-7)."""
    watchlist: Watchlist = field(default_factory=Watchlist.load)

    def register(self, a: SweepAgreement, mandate_by: str) -> None:
        """Onboard an agreement: a person sets its sweep mandate, and its two signers'
        signatures become a standing instruction. Idempotent per agreement version."""
        if self.release is None:
            raise SweepError("no release engine: a sweep cannot be registered outside it")
        problem = _authority_problem(a)
        if problem:
            raise SweepError(problem)
        version = _version_number(a.version)
        limit = a.max_per_fund
        self.release.set_mandate(mandate_by, Mandate(
            _mandate_id(a), version, a.client_id, limit,
            limit * 2 * max(len(a.eligible_funds), 1), limit, "ACTIVE", a.currency,
        ))  # fmt: skip
        funds = sorted(a.eligible_funds)
        self.release.authorize_standing(a.approved_by_client, a.approved_by_bank,
            StandingInstruction(
                a.id, version, a.client_id,
                (a.account_id, *(shares_account(a.client_id, f) for f in funds)), a.currency,
                (a.account_id, *(issued_account(f) for f in funds)), limit,
            ),
        )  # fmt: skip

    def _order(self, d: SweepDecision, a: SweepAgreement, leg: Leg_, i: int, key: str,
               now: datetime) -> Order:  # fmt: skip
        invest = d.action is Action.INVEST
        fund = self.funds.funds.get(leg.fund)
        return Order(
            order_id=f"SWP-{a.id}-{key}-{i}", principal=a.client_id,
            debit_account=a.account_id if invest else shares_account(a.client_id, leg.fund),
            account_owner=a.client_id,
            beneficiary_name=(fund.name if fund else leg.fund) if invest else a.client_id,
            beneficiary_account=issued_account(leg.fund) if invest else a.account_id,
            beneficiary_bank_rails=("ON_US_BOOK",), amount=leg.amount, currency=a.currency,
            value_date=leg.settles_on or now.date(), finality="ANY", named_rail="ON_US_BOOK",
            beneficiary_on_us=True, standing_id=a.id,
        )  # fmt: skip

    def _release_legs(self, d: SweepDecision, a: SweepAgreement, now: datetime,
                      key: str) -> ReleaseResult | None:  # fmt: skip
        """Stage, screen and release every leg. The first non-PASS result, or None."""
        assert self.release is not None
        inputs = hashlib.sha256(json.dumps(
            {"agreement": a.id, "version": a.version, "action": d.action.value,
             "legs": [[leg.fund, str(leg.amount)] for leg in d.legs]}, sort_keys=True,
        ).encode("utf-8")).hexdigest()  # fmt: skip
        for i, leg in enumerate(d.legs):
            order = self._order(d, a, leg, i, key, now)
            prov = Provenance("agent.sweep", "sweep-1.0", f"sha256:{inputs}", "POL-5-SWEEP")
            digest = self.release.stage("agent.sweep", order, prov)
            screen_order(self.release, order, digest, self.watchlist)
            if d.action is Action.INVEST:
                funded = Position(self.ledger.balance(a.account_id, PositionState.SETTLED_CASH))
            else:
                funded = Position(self.ledger.balance(shares_account(a.client_id, leg.fund),
                                                      PositionState.SETTLED_CASH))  # fmt: skip
            result = self.release.release("release-engine", order.order_id, _mandate_id(a),
                                          funded, now)  # fmt: skip
            if result.disposition is not Disposition.PASS:
                return result
        return None

    def _open(self, account: Account) -> None:
        try:
            self.ledger.account(account.id)
        except Exception:  # noqa: BLE001 - UnknownAccount: open it once
            self.ledger.open_account(account, f"open:{account.id}")

    def _ensure(self, a: SweepAgreement, fund_id: str) -> None:
        ccy = Currency(a.currency)
        self._open(Account(shares_account(a.client_id, fund_id), REGISTER_ENTITY,
                           AccountType.FUND_SHARES, ccy, a.client_id))  # fmt: skip
        self._open(Account(issued_account(fund_id), REGISTER_ENTITY,
                           AccountType.FUND_SHARES, ccy, fund_id))  # fmt: skip

    def holdings(self, a: SweepAgreement) -> dict[str, Decimal]:
        out: dict[str, Decimal] = {}
        for fid in {*a.eligible_funds, *self._held_funds(a)}:
            try:
                out[fid] = self.ledger.balance(
                    shares_account(a.client_id, fid), PositionState.SETTLED_CASH
                )
            except Exception:  # noqa: BLE001 - no account yet means no holding
                out[fid] = Decimal(0)
        return out

    def _held_funds(self, a: SweepAgreement) -> set[str]:
        prefix = shares_account(a.client_id, "")
        return {
            "SIM-FUND-" + e.payload["id"].removeprefix(prefix)
            for e in self.ledger.store.events("ACCOUNT_OPENED")
            if e.payload["id"].startswith(prefix)
        }

    def execute(self, d: SweepDecision, a: SweepAgreement, now: datetime, key: str) -> None:
        """Post an INVEST, or place a REDEEM request. Nothing else is executable."""
        if d.disposition is not Disposition.PASS or d.action is Action.NONE:
            raise SweepError(f"only a PASS decision with an action executes ({d.disposition})")
        if self.release is None:
            raise SweepError("no release engine: nothing executes outside the one release path")
        refused: ReleaseResult | None = None
        try:
            self._execute(d, a, now, key)
        except _NotReleased as stop:
            refused = stop.result
        if refused is not None:
            view = refused.view("person")
            self.ledger.store.append(
                f"sweep-refused:{key}:{len(self.ledger.store.events('SWEEP_REFUSED'))}",
                "SWEEP_REFUSED",
                {"agreement": a.id, "key": key, "order_id": refused.order_id,
                 "disposition": view["status"], "code": view["code"], "reason": view["reason"],
                 "at": now.isoformat()},
            )  # fmt: skip
            raise SweepError(
                f"sweep {key} not released ({view['status']}): {view['reason']}; nothing posted"
            )

    def _execute(self, d: SweepDecision, a: SweepAgreement, now: datetime, key: str) -> None:
        cash, sus = self.cash_account[a.entity], self.suspense_account[a.entity]
        with self.ledger.store.transaction():
            # Every leg released at the commit point, in the same transaction as the postings.
            stop = self._release_legs(d, a, now, key)
            if stop is not None:
                raise _NotReleased(stop)
            before = self.ledger.balance(a.account_id, PositionState.SETTLED_CASH)
            for i, leg in enumerate(d.legs):
                self._ensure(a, leg.fund)
                k = f"sweep:{key}:{i}"
                if d.action is Action.INVEST:
                    self.ledger.post(
                        [Posting(a.account_id, PositionState.SETTLED_CASH, leg.amount),
                         Posting(cash, PositionState.SETTLED_CASH, -leg.amount)],
                        f"{k}:bank", f"sweep {a.id} into {leg.fund}", value_date=leg.settles_on,
                    )  # fmt: skip
                    self.ledger.post(
                        [Posting(shares_account(a.client_id, leg.fund),
                                 PositionState.SETTLED_CASH, leg.amount),
                         Posting(issued_account(leg.fund),
                                 PositionState.SETTLED_CASH, -leg.amount)],
                        f"{k}:register", f"subscription {leg.shares} shares at {leg.nav}",
                        value_date=leg.settles_on,
                    )  # fmt: skip
                else:
                    self.ledger.post(
                        [Posting(sus, PositionState.REDEMPTION_PENDING, leg.amount),
                         Posting(a.account_id, PositionState.REDEMPTION_PENDING, -leg.amount)],
                        f"{k}:bank", f"redemption requested from {leg.fund}",
                    )  # fmt: skip
                    self.ledger.post(
                        [Posting(shares_account(a.client_id, leg.fund),
                                 PositionState.SETTLED_CASH, -leg.amount),
                         Posting(shares_account(a.client_id, leg.fund),
                                 PositionState.REDEMPTION_PENDING, leg.amount)],
                        f"{k}:register", f"redemption {leg.shares} shares at {leg.nav}",
                    )  # fmt: skip
            self.ledger.store.append(
                f"sweep-evidence:{key}", "SWEEP",
                {
                    "agreement": a.id, "agreement_version": a.version, "action": d.action.value,
                    "balance_before": str(before),
                    "balance_after": str(self.ledger.balance(a.account_id,
                                                             PositionState.SETTLED_CASH)),
                    "legs": [{**{k2: str(v) for k2, v in asdict(leg).items()}} for leg in d.legs],
                    "rule": "; ".join(d.reasons), "considered": [list(c) for c in d.considered],
                    "at": now.isoformat(), "fund_register": self.funds.version,
                },
            )  # fmt: skip

    def settle_redemption(
        self, a: SweepAgreement, key: str, index: int, now: datetime, funds: FundRegister
    ) -> None:
        """The fund pays the redemption. Refused for a suspended fund or before its date."""
        ev = self.ledger.store.find(f"sweep-evidence:{key}")
        if ev is None or ev.payload["action"] != Action.REDEEM.value:
            raise SweepError(f"no redemption {key}")
        leg = ev.payload["legs"][index]
        fund = funds.funds[leg["fund"]]
        if fund.status != "ACTIVE":
            raise SweepError(
                f"{fund.name} is {fund.status}; an accepted redemption is not cash until it "
                "settles (Annex C test 18)"
            )
        settles = date.fromisoformat(leg["settles_on"])
        tz = self.clock.windows[fund.dealing_window].tz
        if now.astimezone(_tz(tz)).date() < settles:
            raise SweepError(f"redemption settles on {settles}, not before")
        amount = Decimal(leg["amount"])
        cash, sus = self.cash_account[a.entity], self.suspense_account[a.entity]
        with self.ledger.store.transaction():
            self.ledger.post(
                [Posting(cash, PositionState.SETTLED_CASH, amount),
                 Posting(sus, PositionState.REDEMPTION_PENDING, -amount),
                 Posting(a.account_id, PositionState.REDEMPTION_PENDING, amount),
                 Posting(a.account_id, PositionState.SETTLED_CASH, -amount)],
                f"redeem-settle:{key}:{index}:bank", f"redemption from {fund.id} settled",
                value_date=settles,
            )  # fmt: skip
            self.ledger.post(
                [Posting(shares_account(a.client_id, fund.id),
                         PositionState.REDEMPTION_PENDING, -amount),
                 Posting(issued_account(fund.id), PositionState.SETTLED_CASH, amount)],
                f"redeem-settle:{key}:{index}:register", f"shares cancelled in {fund.id}",
                value_date=settles,
            )  # fmt: skip


def position(ledger: Ledger, account_id: str, as_of: date) -> Position:
    """The funding position the rail gate reads (ORDER 3): pending redemptions are not cash."""
    return Position(
        available=ledger.available(account_id, as_of=as_of),
        expected_credits=Decimal(0),
        redemption_pending=ledger.balance(account_id, PositionState.REDEMPTION_PENDING),
    )
