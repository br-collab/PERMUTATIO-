"""A conditional hold on a tokenized deposit, with interest and re-screening (ORDER PERMUTATIO-15).

The x402 paper's question (Annex A of `x402-tokenized-deposits-PERMUTATIO.pdf`): can bank
money held for a condition keep earning interest until release, and what does a bank have
to add for that hold to be safe? This module holds a client's deposit for a named condition
and releases it only through one function, after the condition is attested and every party
is screened again.

* **One record per hold**, event-sourced in the append-only store. States: HELD, DISPUTED,
  RELEASED, REFUNDED, BLOCKED. State is replayed from the events, never stored twice.
* **The named attestor, and only that person**, confirms the condition, by its id, with an
  evidence digest, between funding and expiry.
* **Every party is screened again at release and at refund.** A party designated while the
  money is held turns the hold BLOCKED: nothing moves, nothing is returned, and a decision
  goes to the sanctions officer with a reporting date.
* **No attestation, no release**, unless two different bank people override with a reason,
  and the override is re-screened like any release.
* **A dispute freezes the hold** until two bank people resolve it.
* **Interest accrues on the held balance** on the stated day count and goes to the party the
  agreement names. Deposit insurance is shown (simplified: one depositor of record), and an
  uninsured amount above the client's own limit needs the client treasurer's acknowledgement.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from permutatio.clock import Clock
from permutatio.decisions import DecisionRecord, DecisionRegister, Kind
from permutatio.errors import PermutatioError
from permutatio.ledger import EventStore
from permutatio.release import AuthorityError, Directory
from permutatio.screening import Watchlist

D = Decimal
DATA = Path(__file__).resolve().parent.parent / "data"
CENTS = D("0.01")
INSURANCE_LIMIT = D("250000.00")
"""Standard deposit insurance per depositor, per insured bank, per ownership category."""
REPORT_BUSINESS_DAYS = 10
"""Business days to report blocked property. Synthetic default to verify against the current
rule (31 CFR 501.603 is the usual reference)."""


class EscrowError(PermutatioError):
    pass


@dataclass(frozen=True)
class Party:
    party: str
    name: str


@dataclass(frozen=True)
class HoldTerms:
    id: str
    currency: str
    amount: Decimal
    account: str
    payer: Party
    payee: Party
    condition: str
    condition_id: str
    attestor: str
    escrow_officer: str
    sanctions_officer: str
    opens: datetime
    expires: datetime
    rate: Decimal
    day_count: str
    interest_to: str
    depositor_of_record: str
    client_uninsured_limit: Decimal
    client_ack_by: str | None

    def payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "currency": self.currency,
            "amount": str(self.amount),
            "account": self.account,
            "payer": vars(self.payer),
            "payee": vars(self.payee),
            "condition": self.condition,
            "condition_id": self.condition_id,
            "attestor": self.attestor,
            "escrow_officer": self.escrow_officer,
            "sanctions_officer": self.sanctions_officer,
            "opens": self.opens.isoformat(),
            "expires": self.expires.isoformat(),
            "rate": str(self.rate),
            "day_count": self.day_count,
            "interest_to": self.interest_to,
            "depositor_of_record": self.depositor_of_record,
            "client_uninsured_limit": str(self.client_uninsured_limit),
            "client_ack_by": self.client_ack_by,
        }

    @classmethod
    def from_payload(cls, h: dict[str, Any]) -> HoldTerms:
        return cls(
            h["id"],
            h["currency"],
            D(h["amount"]),
            h["account"],
            Party(**h["payer"]),
            Party(**h["payee"]),
            h["condition"],
            h["condition_id"],
            h["attestor"],
            h["escrow_officer"],
            h["sanctions_officer"],
            datetime.fromisoformat(h["opens"]),
            datetime.fromisoformat(h["expires"]),
            D(h["rate"]),
            h["day_count"],
            h["interest_to"],
            h["depositor_of_record"],
            D(h["client_uninsured_limit"]),
            h.get("client_ack_by"),
        )


@dataclass(frozen=True)
class EscrowCase:
    version: str
    terms: HoldTerms
    insurance_limit: Decimal
    compare: dict[str, Any]

    @classmethod
    def load(cls, path: Path | None = None) -> EscrowCase:
        doc: dict[str, Any] = json.loads(
            (path or DATA / "escrow_orvane.json").read_text(encoding="utf-8")
        )
        return cls(
            doc["version"],
            HoldTerms.from_payload(doc["hold"]),
            D(doc["insurance_limit"]),
            doc["compare"],
        )


# ---- arithmetic -----------------------------------------------------------------------------


def basis(day_count: str) -> int:
    if day_count == "ACT/360":
        return 360
    if day_count == "ACT/365":
        return 365
    raise EscrowError(f"unknown day count {day_count}; state ACT/360 or ACT/365")


def interest(
    amount: Decimal, rate: Decimal, start: datetime, end: datetime, day_count: str
) -> Decimal:
    """Simple interest on the held balance, by calendar days held."""
    days = max((end.date() - start.date()).days, 0)
    return (amount * rate * days / basis(day_count)).quantize(CENTS)


def insurance(balance: Decimal, limit: Decimal) -> tuple[Decimal, Decimal]:
    """(insured, uninsured), for one depositor of record in one ownership category."""
    insured = min(balance, limit)
    return insured, balance - insured


# ---- the book ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class HoldState:
    terms: HoldTerms
    status: str
    funded_at: datetime
    attested: dict[str, Any] | None
    closed: dict[str, Any] | None
    events: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class Outcome:
    status: str
    principal_to: str | None
    principal: Decimal
    interest: Decimal
    interest_to: str | None
    reason: str


class EscrowBook:
    """Holds, as replayed from the append-only store. Every change goes through a method."""

    def __init__(
        self,
        store: EventStore,
        directory: Directory,
        watchlist: Watchlist,
        decisions: DecisionRegister | None = None,
        clock: Clock | None = None,
        insurance_limit: Decimal = INSURANCE_LIMIT,
    ) -> None:
        self.store, self.directory, self.watchlist = store, directory, watchlist
        self.decisions = decisions or DecisionRegister(store, directory)
        self.clock = clock or Clock()
        self.insurance_limit = insurance_limit

    # -- reads -------------------------------------------------------------------------------

    def _events(self, hold_id: str) -> list[dict[str, Any]]:
        return [e.payload for e in self.store.events("ESCROW") if e.payload["hold_id"] == hold_id]

    def state(self, hold_id: str) -> HoldState:
        evs = self._events(hold_id)
        if not evs or evs[0]["event"] != "HELD":
            raise EscrowError(f"no hold {hold_id}")
        terms = HoldTerms.from_payload(evs[0]["terms"])
        status, attested, closed = "HELD", None, None
        for e in evs[1:]:
            if e["event"] == "ATTESTED":
                attested = e
            elif e["event"] == "DISPUTED":
                status = "DISPUTED"
            elif e["event"] == "RESUMED":
                status = "HELD"
            elif e["event"] in ("RELEASED", "REFUNDED", "BLOCKED"):
                status, closed = e["event"], e
        return HoldState(
            terms, status, datetime.fromisoformat(evs[0]["at"]), attested, closed, tuple(evs)
        )

    def accrued(self, hold_id: str, now: datetime) -> Decimal:
        st = self.state(hold_id)
        end = datetime.fromisoformat(st.closed["at"]) if st.closed else now
        t = st.terms
        return interest(t.amount, t.rate, st.funded_at, end, t.day_count)

    def _append(self, hold_id: str, event: str, now: datetime, **data: Any) -> None:
        n = len(self._events(hold_id))
        self.store.append(
            f"escrow:{hold_id}:{n}:{event}",
            "ESCROW",
            {"hold_id": hold_id, "event": event, "at": now.isoformat(), **data},
        )

    # -- screening ---------------------------------------------------------------------------

    def _hits(self, t: HoldTerms) -> list[str]:
        out = []
        for p in (t.payer, t.payee):
            result, note = self.watchlist.check(p.party, p.name)
            if result == "HIT":
                out.append(f"{p.party} ({p.name}): {note}")
        return out

    def _report_due(self, now: datetime) -> datetime:
        d: date | None = now.astimezone(ZoneInfo("America/New_York")).date()
        for _ in range(REPORT_BUSINESS_DAYS):
            d = self.clock.next_business_day("USD_FED", d) if d else None
        ny = ZoneInfo("America/New_York")
        return datetime.combine(d or now.date(), now.astimezone(ny).time(), tzinfo=ny)

    def _block(self, t: HoldTerms, hits: list[str], now: datetime, at_step: str) -> Outcome:
        self._append(
            t.id,
            "BLOCKED",
            now,
            hits=hits,
            at_step=at_step,
            balance=str(t.amount),
            accrued=str(self._accrued_open(t.id, now)),
        )
        owner = self.directory.person(t.sanctions_officer)
        if owner is None:
            raise EscrowError(f"sanctions officer {t.sanctions_officer} is not registered")
        rec = DecisionRecord(
            f"ESC-BLK-{t.id[-4:]}",
            f"Hold {t.id} blocked at {at_step}: a party matches the screening list",
            Kind.PAYMENT,
            now,
            t.escrow_officer,
            owner,
            (f"escrow:{t.id}",),
            (
                (
                    "REPORT_AND_KEEP_BLOCKED",
                    "Keep the funds blocked and file the blocked property report",
                ),
                (
                    "FALSE_POSITIVE",
                    "Document a false positive and reopen the hold with a second reviewer",
                ),
            ),
            None,
            None,
            "; ".join(hits),
            "A blocked property report has a deadline.",
            self._report_due(now),
        )
        self.decisions.raise_decision(t.escrow_officer, rec)
        return Outcome("BLOCKED", None, D(0), D(0), None, "; ".join(hits))

    def _accrued_open(self, hold_id: str, now: datetime) -> Decimal:
        st = self.state(hold_id)
        t = st.terms
        return interest(t.amount, t.rate, st.funded_at, now, t.day_count)

    # -- actions -----------------------------------------------------------------------------

    def open(self, actor: str, t: HoldTerms, now: datetime) -> None:
        """The payer's treasurer funds the hold. Both parties are screened first; an uninsured
        amount above the client's own limit needs that treasurer's acknowledgement."""
        with self.store.transaction():
            person = self.directory.require(actor, "stage")
            if t.payer.party not in self.directory.approve_for.get(person, frozenset()):
                raise AuthorityError(f"{actor} cannot commit funds for {t.payer.party}")
            if self._events(t.id):
                raise EscrowError(f"hold {t.id} already exists")
            officer = self.directory.person(t.escrow_officer)
            profile = self.directory.names.get(officer or "", {})
            if profile.get("org") != "Talvane Bank" or profile.get("role") != "Escrow officer":
                raise AuthorityError("a registered bank escrow officer is required")
            if self.directory.person(t.attestor) is None:
                raise AuthorityError("a registered attestor is required")
            if not t.amount.is_finite() or t.amount <= 0:
                raise EscrowError("the hold amount must be positive and finite")
            basis(t.day_count)
            if t.interest_to not in ("PAYER", "PAYEE"):
                raise EscrowError("the agreement must name who receives the interest")
            if not now < t.expires:
                raise EscrowError("the hold expires before it opens")
            hits = self._hits(t)
            if hits:
                raise EscrowError("refused at opening: " + "; ".join(hits))
            _insured, uninsured = insurance(t.amount, self.insurance_limit)
            if uninsured > t.client_uninsured_limit and t.client_ack_by != actor:
                raise EscrowError(
                    f"{uninsured:,.2f} would be uninsured, above the client's own limit of "
                    f"{t.client_uninsured_limit:,.2f}; the client treasurer must acknowledge it"
                )
            self._append(t.id, "HELD", now, terms=t.payload(), by=person)

    def attest(
        self, actor: str, hold_id: str, condition_id: str, evidence_digest: str, now: datetime
    ) -> None:
        with self.store.transaction():
            st = self.state(hold_id)
            t = st.terms
            if actor != t.attestor:
                raise AuthorityError(f"only {t.attestor} may attest {t.condition_id}")
            if condition_id != t.condition_id:
                raise EscrowError(
                    f"attestation is for {condition_id}, the hold needs {t.condition_id}"
                )
            if re.fullmatch(r"sha256:[0-9a-fA-F]{64}", evidence_digest) is None:
                raise EscrowError("an attestation needs an evidence digest")
            if st.status != "HELD":
                raise EscrowError(f"hold is {st.status}")
            if not st.funded_at <= now <= t.expires:
                raise EscrowError("attestation outside the hold's life")
            self._append(
                hold_id,
                "ATTESTED",
                now,
                by=actor,
                condition_id=condition_id,
                evidence=evidence_digest,
            )

    def dispute(self, actor: str, hold_id: str, reason: str, now: datetime) -> None:
        with self.store.transaction():
            st = self.state(hold_id)
            person = self.directory.require(actor, "recommend")
            t = st.terms
            allowed = {self.directory.person(t.escrow_officer)}
            if not (self.directory.entitled(person, t.payer.party) or person in allowed):
                raise AuthorityError(f"{actor} cannot dispute hold {hold_id}")
            if st.status != "HELD":
                raise EscrowError(f"hold is {st.status}")
            self._append(hold_id, "DISPUTED", now, by=person, reason=reason)

    def _two_people(self, first: str, second: str, t: HoldTerms) -> tuple[str, str]:
        a = self.directory.require(first, "approve")
        b = self.directory.require(second, "approve")
        if a == b:
            raise AuthorityError("two different people are needed")
        if a != self.directory.person(t.escrow_officer):
            raise AuthorityError(
                f"the first approver must be the escrow officer {t.escrow_officer}"
            )
        own = self.directory.entitled(b, t.payer.party)
        if own and "*" not in self.directory.approve_for.get(b, frozenset()):
            raise AuthorityError("the second approver cannot be the payer's own person")
        if self.directory.names.get(b, {}).get("org") != "Talvane Bank":
            raise AuthorityError("the second approver must be a registered bank person")
        return a, b

    def resolve(
        self, first: str, second: str, hold_id: str, outcome: str, note: str, now: datetime
    ) -> Outcome | None:
        with self.store.transaction():
            st = self.state(hold_id)
            if st.status != "DISPUTED":
                raise EscrowError("only a disputed hold is resolved")
            a, b = self._two_people(first, second, st.terms)
            self._append(hold_id, "RESUMED", now, by=[a, b], outcome=outcome, note=note)
            if outcome == "RESUME":
                return None
            if outcome == "RELEASE":
                return self.release(
                    first, hold_id, now, override=(second, f"dispute resolved: {note}")
                )
            if outcome == "REFUND":
                return self._refund(hold_id, now, f"dispute resolved: {note}")
            raise EscrowError(f"unknown outcome {outcome}")

    def release(
        self, actor: str, hold_id: str, now: datetime, override: tuple[str, str] | None = None
    ) -> Outcome:
        """The single commit point for paying the held money to the payee."""
        with self.store.transaction():
            st = self.state(hold_id)
            t = st.terms
            if st.status != "HELD":
                raise EscrowError(f"hold is {st.status}; it cannot be released")
            if now > t.expires:
                raise EscrowError("the hold has expired; it can only be refunded")
            officer = self.directory.require(actor, "approve")
            if officer != self.directory.person(t.escrow_officer):
                raise AuthorityError("only the named escrow officer releases the hold")
            audit: dict[str, Any] = {}
            if override is not None:
                second, reason = override
                if not reason.strip():
                    raise EscrowError("an override needs a reason")
                _, checker = self._two_people(actor, second, t)
                audit = {"checker": checker, "override_reason": reason}
            elif st.attested is None:
                raise EscrowError(f"{t.condition_id} has not been attested by {t.attestor}")
            hits = self._hits(t)
            if hits:
                return self._block(t, hits, now, "release")
            accrued = interest(t.amount, t.rate, st.funded_at, now, t.day_count)
            to = t.payee.party if t.interest_to == "PAYEE" else t.payer.party
            self._append(
                hold_id,
                "RELEASED",
                now,
                by=actor,
                principal=str(t.amount),
                principal_to=t.payee.party,
                interest=str(accrued),
                interest_to=to,
                override=override is not None,
                rail="ON_US_TOKEN",
                **audit,
            )
            return Outcome(
                "RELEASED",
                t.payee.party,
                t.amount,
                accrued,
                to,
                "attested" if override is None else "two-person override",
            )

    def refund(self, actor: str, hold_id: str, now: datetime) -> Outcome:
        """After expiry without release, the escrow officer returns the money to the payer."""
        with self.store.transaction():
            st = self.state(hold_id)
            t = st.terms
            if not self.directory.person(actor) or (
                self.directory.person(actor) != self.directory.person(t.escrow_officer)
            ):
                raise AuthorityError("only the escrow officer refunds an expired hold")
            if st.status != "HELD":
                raise EscrowError(f"hold is {st.status}")
            if now <= t.expires:
                raise EscrowError(
                    "the hold has not expired; a refund before expiry needs a dispute"
                )
            return self._refund(hold_id, now, "expired without attestation")

    def _refund(self, hold_id: str, now: datetime, why: str) -> Outcome:
        t = self.state(hold_id).terms
        hits = self._hits(t)
        if hits:
            return self._block(t, hits, now, "refund")
        accrued = self._accrued_open(hold_id, now)
        self._append(
            hold_id,
            "REFUNDED",
            now,
            principal=str(t.amount),
            principal_to=t.payer.party,
            interest=str(accrued),
            interest_to=t.payer.party,
            reason=why,
            rail="ON_US_TOKEN",
        )
        return Outcome("REFUNDED", t.payer.party, t.amount, accrued, t.payer.party, why)


# ---- the comparison ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Row:
    id: str
    label: str
    rate: Decimal
    interest: Decimal
    insured: Decimal
    uninsured: Decimal
    release: str
    credit: str


def compare(case: EscrowCase) -> tuple[Row, ...]:
    """The same amount held for the same days four ways, on the stated day count."""
    t, c = case.terms, case.compare
    start = t.opens
    end = start + timedelta(days=int(c["days"]))
    out = []
    for r in c["rows"]:
        rate = D(r["rate"])
        ins, unins = insurance(t.amount, case.insurance_limit) if r["insured"] else (D(0), t.amount)
        out.append(
            Row(
                r["id"],
                r["label"],
                rate,
                interest(t.amount, rate, start, end, c["day_count"]),
                ins,
                unins,
                r["release"],
                r["credit"],
            )
        )
    return tuple(out)
