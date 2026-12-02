"""The message lab: payments travel, the street answers, the books follow the answers.

ORDER PERMUTATIO-1, WP3 to WP6. One synthetic bank (Talvane Bank, N.A.), its client
accounts, a deterministic street responder, and the PERMUTATIO-0 ledger and
reservation engine underneath. Every message in or out, and every human or clock
action, is an append-only event, so the whole day can be replayed from the log.

Rules carried from the order:

* One UETR per payment. A second pacs.008 with the same UETR is refused (WP3).
* A message repeated with the same sender and identifier is recorded once (WP3).
* A status that arrives before its payment was sent is held, then applied once (WP3).
* The ledger moves only on the street's answers (WP4): ACSC settles, RJCT releases,
  silence past the rail's deadline makes the payment UNRESOLVED.
* A camt.029 confirming cancellation is evidence, never authority: two different
  people still resolve the payment (WP4, test 6).
* A settlement that arrives after a cancellation request wins; the cancellation fails.
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from permutatio.clock import Clock, Leg, LegStatus
from permutatio.errors import PermutatioError
from permutatio.ledger import Account, AccountType, EventStore, Ledger, PositionState, Posting
from permutatio.messages import model as m
from permutatio.messages.model import (
    Bic,
    Camt029,
    Camt053,
    Camt054,
    Camt056,
    Message,
    Pacs002,
    Pacs004,
    Pacs008,
    Pain001,
    Party,
    PostalAddress,
    StatementEntry,
)
from permutatio.money import Currency, Money
from permutatio.refdata import ReferenceData, load_reference_data
from permutatio.reservations import (
    Authority,
    RateQuote,
    ReservationEngine,
    ReservationRequest,
    ReservationStatus,
    TransitionRefused,
)

START = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
"""09:00 New York on Wednesday 3 March 2027, an open day on every calendar."""

BANK_BIC = "TALVUS30"
STREET_BIC = "STRTUS30"
CB_ACCOUNT = "SIM-CB-NA-USD"
SUSPENSE = "SIM-SUS-NA-USD"
RAIL_WINDOW = "FEDWIRE_FUNDS"

CLIENTS: dict[str, tuple[str, str, Decimal]] = {
    "SIM-CLI-BRIGHTWELL": ("Brightwell Tools Inc", "SIM-DDA-BRIGHTWELL-USD", Decimal("5000000.00")),
    "SIM-CLI-ANA": ("Ana R", "SIM-DDA-ANA-USD", Decimal("200000.00")),
}
BANK_ADDRESS = PostalAddress("Exchange Place", "1", "07302", "Jersey City", "US")
STREET_PARTY = Party(
    "Hartley Steel Supply",
    PostalAddress("Furnace Road", "40", "15201", "Pittsburgh", "US"),
    "SIM-EXT-HARTLEY",
)


class Errors:
    """The refusals a caller can expect, in one place."""

    UnstructuredAddress = m.UnstructuredAddress
    InvalidAmount = m.InvalidAmount
    WouldTruncate = m.WouldTruncate
    NotATestBic = m.NotATestBic
    TransitionRefused = TransitionRefused


class DuplicateUetr(PermutatioError):
    """A second pacs.008 with a UETR already sent."""


Errors.DuplicateUetr = DuplicateUetr  # type: ignore[attr-defined]


@dataclass(frozen=True)
class Receipt:
    event_seq: int
    duplicate_of: int | None


@dataclass(frozen=True)
class Payment:
    key: str
    payment_id: str
    reservation_id: str
    uetr: str
    end_to_end_id: str
    client: str
    account: str
    amount: Decimal
    currency: Currency
    outcome: str


@dataclass(frozen=True)
class ExceptionItem:
    kind: str
    detail: str


@dataclass(frozen=True)
class Reconciliation:
    breaks: tuple[str, ...]


@dataclass
class SimClock:
    """The lab's own time. Advancing it past a rail's deadline sweeps silent payments."""

    lab: MessageLab
    now: datetime = START

    @property
    def today(self) -> date:
        return self.now.date()

    def advance_past_deadline(self, pay: Payment) -> None:
        self.lab._action({"type": "advance", "to": "past_deadline", "uetr": pay.uetr})

    def advance_to(self, when: datetime) -> None:
        self.lab._action({"type": "advance", "to": when.isoformat()})


@dataclass
class Street:
    """A deterministic stand-in for the other banks and market infrastructures."""

    lab: MessageLab
    counter: int = 0

    def _id(self, prefix: str) -> str:
        self.counter += 1
        return f"SIM-{prefix}-{self.counter:05d}"

    def status_for(self, pay: Payment, status: str, reason: str | None = None) -> Pacs002:
        sent = self.lab._sent.get(pay.uetr)
        original = sent.msg_id if sent else f"SIM-UNSEEN-{pay.key}"
        return Pacs002(
            self._id("STS"),
            self.lab.clock.now,
            Bic(STREET_BIC),
            Bic(BANK_BIC),
            original,
            pay.uetr,
            status,
            reason,
            self.lab.clock.today if status == "ACSC" else None,
        )

    def reply(self, pay: Payment, status: str, reason: str | None = None) -> Receipt:
        return self.lab.receive(self.status_for(pay, status, reason))

    def answer_cancellation(self, pay: Payment, status: str) -> Receipt:
        case = self.lab._cancellations[pay.uetr]["case_id"]
        answer = Camt029(
            self._id("RSL"),
            self.lab.clock.now,
            Bic(STREET_BIC),
            Bic(BANK_BIC),
            case,
            pay.uetr,
            status,
        )
        return self.lab.receive(answer)

    def return_funds(self, pay: Payment, reason: str) -> Pacs004:
        return Pacs004(
            self._id("RTN"),
            self.lab.clock.now,
            Bic(STREET_BIC),
            Bic(BANK_BIC),
            f"SIM-RTR-{pay.key}",
            pay.uetr,
            pay.amount,
            pay.currency,
            self.lab.clock.today,
            reason,
        )

    def return_funds_unknown_uetr(self, amount: str, currency: str) -> Pacs004:
        stray = str(uuid.UUID(int=self.lab._rng.getrandbits(128), version=4))
        return Pacs004(
            self._id("RTN"),
            self.lab.clock.now,
            Bic(STREET_BIC),
            Bic(BANK_BIC),
            f"SIM-RTR-STRAY-{self.counter}",
            stray,
            Decimal(amount),
            Currency(currency),
            self.lab.clock.today,
            "AC03",
        )


@dataclass
class MessageLab:
    seed: int
    refdata: ReferenceData
    store: EventStore
    ledger: Ledger
    engine: ReservationEngine
    rail_clock: Clock
    clock: SimClock = field(init=False)
    street: Street = field(init=False)
    errors: type[Errors] = Errors
    _rng: random.Random = field(init=False)
    _counter: int = 0
    _payments: dict[str, Payment] = field(default_factory=dict)
    _sent: dict[str, Pacs008] = field(default_factory=dict)
    _orphans: dict[str, Pacs002] = field(default_factory=dict)
    _cancellations: dict[str, dict[str, Any]] = field(default_factory=dict)
    _exceptions: list[ExceptionItem] = field(default_factory=list)
    _day_start_seq: int = 0
    _replaying: bool = False

    def __post_init__(self) -> None:
        self.clock = SimClock(self)
        self.street = Street(self)
        self._rng = random.Random(self.seed)

    # ---- construction -------------------------------------------------------------------------
    @classmethod
    def fresh(cls, seed: int = 7, path: str = ":memory:") -> MessageLab:
        refdata = load_reference_data()
        store = EventStore(path)
        ledger = Ledger(store, refdata)
        lab = cls(seed, refdata, store, ledger, ReservationEngine(store, ledger, refdata), Clock())
        accounts = [
            Account(
                CB_ACCOUNT, "TB-NA", AccountType.CENTRAL_BANK_SETTLEMENT, Currency.USD, "TB-NA"
            ),
            Account(SUSPENSE, "TB-NA", AccountType.SUSPENSE, Currency.USD, "TB-NA"),
        ] + [
            Account(acct, "TB-NA", AccountType.CLIENT_DDA, Currency.USD, client)
            for client, (_name, acct, _amt) in CLIENTS.items()
        ]
        for acct in accounts:
            ledger.open_account(acct, f"open:{acct.id}")
        for _client, (_name, dda, amount) in CLIENTS.items():
            ledger.post(
                [
                    Posting(CB_ACCOUNT, PositionState.SETTLED_CASH, amount),
                    Posting(dda, PositionState.SETTLED_CASH, -amount),
                ],
                f"fund:{dda}",
                "synthetic opening deposit",
            )
        lab._day_start_seq = store.events()[-1].seq + 1
        return lab

    # ---- identifiers --------------------------------------------------------------------------
    def _next(self, prefix: str) -> str:
        self._counter += 1
        return f"SIM-{prefix}-{self._counter:05d}"

    def _uetr(self) -> str:
        return str(uuid.UUID(int=self._rng.getrandbits(128), version=4))

    def bic(self, code: str) -> Bic:
        return Bic(code)

    # ---- client side --------------------------------------------------------------------------
    def pain001(
        self,
        client: str,
        amount: str,
        currency: str,
        address_lines: list[str] | None = None,
        remittance: str = "Invoice settlement",
        creditor: Party = STREET_PARTY,
    ) -> Pain001:
        if address_lines:
            raise m.UnstructuredAddress(
                "free-text address lines are refused; give street, town and country (M5)"
            )
        name, account, _ = CLIENTS[client]
        return Pain001(
            self._next("PAIN"),
            self.clock.now,
            Bic(BANK_BIC),
            Bic(BANK_BIC),
            self._next("E2E"),
            Decimal(amount),
            Currency(currency),
            self.clock.today,
            Party(name, BANK_ADDRESS, account),
            creditor,
            Bic(STREET_BIC),
            remittance,
        )

    def instruct_and_reserve(
        self, client: str, amount: str, currency: str, replaces: Payment | None = None
    ) -> Payment:
        msg = self.pain001(client, amount, currency)
        self.receive(msg)
        return self._reserve(msg, client, replaces)

    def _reserve(self, msg: Pain001, client: str, replaces: Payment | None) -> Payment:
        key = msg.end_to_end_id
        uetr = self._uetr()
        request = ReservationRequest(
            request_key=key,
            payment_id=f"PAY-{key}",
            obligation_id=f"OBL-{key}",
            client_id=client,
            debit_account_id=msg.debtor.account,
            beneficiary_id=msg.creditor.account,
            underlying_debtor=client,
            underlying_creditor=msg.creditor.account,
            amount=Money(msg.amount, msg.currency),
            authority=Authority.STANDING,
            replaces_payment_id=replaces.payment_id if replaces else None,
        )
        decision = self.engine.reserve(
            request,
            RateQuote(msg.currency, Decimal("1"), self.clock.now, "SYNTHETIC-REF"),
            self.clock.now,
        )
        pay = Payment(
            key,
            request.payment_id,
            f"RSV-{key}",
            uetr,
            key,
            client,
            msg.debtor.account,
            msg.amount,
            msg.currency,
            decision.outcome.value,
        )
        self._payments[uetr] = pay
        self._action(
            {
                "type": "reserved",
                "e2e": key,
                "client": client,
                "uetr": uetr,
                "replaces": replaces.uetr if replaces else None,
                "outcome": pay.outcome,
            },
            apply=False,
        )
        return pay

    # ---- outbound -----------------------------------------------------------------------------
    def send(self, pay: Payment) -> Pacs008:
        if pay.uetr in self._sent:
            raise DuplicateUetr(f"UETR {pay.uetr} was already sent; nothing is sent twice")
        name, _, _ = CLIENTS[pay.client]
        msg = Pacs008(
            self._next("PACS"),
            self.clock.now,
            Bic(BANK_BIC),
            Bic(STREET_BIC),
            pay.uetr,
            pay.end_to_end_id,
            self._next("INSTR"),
            pay.amount,
            pay.currency,
            self.clock.today,
            Party(name, BANK_ADDRESS, pay.account),
            STREET_PARTY,
            Bic(BANK_BIC),
            Bic(STREET_BIC),
            "Invoice settlement",
        )
        from permutatio.messages.schema import schema_errors

        problems = schema_errors(msg.render())
        if problems:
            raise m.MessageError(f"pacs.008 fails its official schema, not sent: {problems[0]}")
        self._apply_send(msg)
        return msg

    def _apply_send(self, msg: Pacs008) -> None:
        pay = self._payments[msg.uetr]
        with self.store.transaction():
            self.store.append(f"out:{msg.msg_id}", "MESSAGE_OUT", {"xml": msg.render()})
            self.engine.transition(
                pay.reservation_id, ReservationStatus.IN_FLIGHT, f"sent:{pay.uetr}"
            )
        self._sent[msg.uetr] = msg
        held = self._orphans.pop(msg.uetr, None)
        if held is not None:
            self.store.append(
                f"orphan-applied:{held.msg_id}", "ORPHAN_APPLIED", {"msg_id": held.msg_id}
            )
            self._apply_status(held)

    def request_cancellation(self, pay: Payment, reason: str = "DUPL") -> Camt056:
        msg = Camt056(
            self._next("CXL"),
            self.clock.now,
            Bic(BANK_BIC),
            Bic(STREET_BIC),
            self._next("CASE"),
            pay.uetr,
            reason,
        )
        self._apply_cancel_request(msg)
        return msg

    def _apply_cancel_request(self, msg: Camt056) -> None:
        self.store.append(f"out:{msg.msg_id}", "MESSAGE_OUT", {"xml": msg.render()})
        self._cancellations[msg.original_uetr] = {"case_id": msg.case_id, "status": "REQUESTED"}

    # ---- inbound ------------------------------------------------------------------------------
    def receive(self, msg: Message) -> Receipt:
        """Record an inbound message once, then apply it once."""
        with self.store.transaction():
            key = f"in:{msg.sender.code}:{msg.msg_id}"
            prior = self.store.find(key)
            if prior is not None:
                return Receipt(prior.seq, prior.seq)
            event = self.store.append(key, "MESSAGE_IN", {"xml": msg.render()})
            self._apply_inbound(msg)
            return Receipt(event.seq, None)

    def _apply_inbound(self, msg: Message) -> None:
        if isinstance(msg, Pain001):
            self.store.append(
                f"instr:{msg.end_to_end_id}", "INSTRUCTION", {"e2e": msg.end_to_end_id}
            )
        elif isinstance(msg, Pacs002):
            if msg.uetr not in self._sent:
                self._orphans[msg.uetr] = msg
                self.store.append(f"orphan:{msg.msg_id}", "ORPHAN_HELD", {"msg_id": msg.msg_id})
                return
            self._apply_status(msg)
        elif isinstance(msg, Camt029):
            case = self._cancellations.get(msg.original_uetr)
            if case is not None and case["status"] == "REQUESTED":
                case["status"] = "CONFIRMED_NOT_EXECUTED" if msg.status == "CNCL" else "REFUSED"
                case["evidence"] = msg.msg_id
        elif isinstance(msg, Pacs004):
            self._apply_return(msg)

    def _apply_status(self, msg: Pacs002) -> None:
        pay = self._payments[msg.uetr]
        current = ReservationStatus(self.status(pay))
        if msg.status == "ACSC" and current in (
            ReservationStatus.IN_FLIGHT,
            ReservationStatus.UNRESOLVED,
        ):
            self.engine.transition(
                pay.reservation_id,
                ReservationStatus.SETTLED,
                f"acsc:{msg.msg_id}",
                settlement_account=CB_ACCOUNT,
                value_date=msg.settlement_date or self.clock.today,
            )
            case = self._cancellations.get(pay.uetr)
            if case is not None:
                case["status"] = "FAILED_ALREADY_SETTLED"
        elif msg.status == "RJCT" and current is ReservationStatus.IN_FLIGHT:
            self.engine.transition(
                pay.reservation_id, ReservationStatus.RELEASED, f"rjct:{msg.msg_id}"
            )

    def _apply_return(self, msg: Pacs004) -> None:
        pay = self._payments.get(msg.original_uetr)
        settled = pay is not None and self.status(pay) == ReservationStatus.SETTLED.value
        target = pay.account if (pay is not None and settled) else SUSPENSE
        self.ledger.post(
            [
                Posting(CB_ACCOUNT, PositionState.SETTLED_CASH, msg.amount),
                Posting(target, PositionState.SETTLED_CASH, -msg.amount),
            ],
            f"return-post:{msg.return_id}",
            f"return {msg.return_id} for UETR {msg.original_uetr}",
            value_date=msg.settlement_date,
        )
        if target == SUSPENSE:
            self._exceptions.append(
                ExceptionItem(
                    "UNMATCHED_RETURN", f"{msg.return_id}: no settled payment {msg.original_uetr}"
                )
            )
            self.store.append(
                f"exc:{msg.return_id}",
                "EXCEPTION",
                {"kind": "UNMATCHED_RETURN", "return_id": msg.return_id},
            )

    # ---- actions (clock and people) -----------------------------------------------------------
    def _action(self, payload: dict[str, Any], apply: bool = True) -> None:
        self._counter += 1
        self.store.append(f"action:{self._counter}", "ACTION", payload)
        if apply:
            self._apply_action(payload)

    def _apply_action(self, payload: dict[str, Any]) -> None:
        if payload["type"] == "advance":
            if payload["to"] == "past_deadline":
                pay = self._payments[payload["uetr"]]
                leg = self.rail_clock.leg_status(
                    Leg(RAIL_WINDOW, self._sent[pay.uetr].settlement_date), self.clock.now
                )
                assert leg.deadline_utc is not None
                self.clock.now = leg.deadline_utc + timedelta(minutes=1)
            else:
                self.clock.now = datetime.fromisoformat(payload["to"])
            self._sweep_deadlines()
        elif payload["type"] == "resolve":
            pay = self._payments[payload["uetr"]]
            self.engine.transition(
                pay.reservation_id,
                ReservationStatus.RESOLVED_NOT_EXECUTED,
                f"resolve:{pay.uetr}",
                evidence=payload["evidence"],
                authorized_by=payload["authorized_by"],
                approved_by=payload["approved_by"],
            )
        elif payload["type"] == "release_resolved":
            pay = self._payments[payload["uetr"]]
            self.engine.transition(
                pay.reservation_id, ReservationStatus.RELEASED, f"resolved-release:{pay.uetr}"
            )

    def _sweep_deadlines(self) -> None:
        """Every payment still in flight after its rail's deadline becomes UNRESOLVED."""
        for uetr, msg in self._sent.items():
            pay = self._payments[uetr]
            if self.status(pay) != ReservationStatus.IN_FLIGHT.value:
                continue
            leg = self.rail_clock.leg_status(Leg(RAIL_WINDOW, msg.settlement_date), self.clock.now)
            if leg.status is not LegStatus.REACHABLE:
                self.engine.transition(
                    pay.reservation_id, ReservationStatus.UNRESOLVED, f"silent:{uetr}"
                )

    def resolve_not_executed(self, pay: Payment, authorized_by: str, approved_by: str) -> None:
        """Two different people resolve an UNRESOLVED payment, on confirmed evidence only."""
        case = self._cancellations.get(pay.uetr)
        if case is None or case["status"] != "CONFIRMED_NOT_EXECUTED":
            raise TransitionRefused(
                "no confirmed non-execution from the street; nothing to resolve"
            )
        if authorized_by == approved_by:
            raise TransitionRefused("resolution needs two different people (Annex G3)")
        self._action(
            {
                "type": "resolve",
                "uetr": pay.uetr,
                "evidence": f"camt.029 {case['evidence']}",
                "authorized_by": authorized_by,
                "approved_by": approved_by,
            }
        )

    def release_resolved(self, pay: Payment) -> None:
        """Return the money of a payment proven not executed to the client's settled cash."""
        self._action({"type": "release_resolved", "uetr": pay.uetr})

    # ---- read side ----------------------------------------------------------------------------
    def status(self, pay: Payment) -> str:
        return self.engine.status(pay.reservation_id).value

    def cancellation_status(self, pay: Payment) -> str | None:
        case = self._cancellations.get(pay.uetr)
        return None if case is None else str(case["status"])

    def available(self, account: str) -> Decimal:
        return self.ledger.available(account, as_of=self.clock.today)

    def balance(self, account: str, state: str) -> Decimal:
        return self.ledger.balance(account, PositionState(state))

    def ledger_balance(self, account: str) -> Decimal:
        """The client's booked balance across every position state (what a statement shows)."""
        return sum((self.ledger.balance(account, s) for s in PositionState), Decimal(0))

    def count_payments(self, end_to_end_id: str) -> int:
        return sum(1 for e in self.store.events("INSTRUCTION") if e.payload["e2e"] == end_to_end_id)

    def postings_for(self, uetr: str, distinct: bool = False) -> list[int]:
        rid = self._payments[uetr].reservation_id
        seqs = [e.seq for e in self.store.events("POSTING") if rid in e.payload["memo"]]
        return sorted(set(seqs)) if distinct else seqs

    def release_count(self, pay: Payment) -> int:
        return sum(
            1
            for e in self.store.events("POSTING")
            if e.payload["memo"] == f"release {pay.reservation_id}"
        )

    def all_entity_trial_balances_zero(self) -> bool:
        rows = self.store.conn.execute(
            "SELECT DISTINCT entity, currency FROM posting_lines"
        ).fetchall()
        return all(self.ledger.entity_trial_balance(e, Currency(c)) == 0 for e, c in rows)

    def exceptions(self) -> list[ExceptionItem]:
        return list(self._exceptions)

    def orphans(self) -> list[str]:
        return [msg.msg_id for msg in self._orphans.values()]

    def reservations(self) -> list[dict[str, Any]]:
        return sorted(self.engine.reservations(), key=lambda r: str(r["reservation_id"]))

    def postings(self) -> list[tuple[str, str | None, list[dict[str, str]]]]:
        return [
            (e.payload["memo"], e.payload.get("value_date"), e.payload["lines"])
            for e in self.store.events("POSTING")
        ]

    # ---- reporting (WP6) ----------------------------------------------------------------------
    def _account_entries(self, account: str) -> tuple[Decimal, list[StatementEntry]]:
        """Opening balance and the entries that changed the client's booked balance."""
        acct = self.ledger.account(account)
        rows = self.store.conn.execute(
            "SELECT event_seq, amount, value_date FROM posting_lines"
            " WHERE account_id = ? ORDER BY event_seq",
            (account,),
        ).fetchall()
        sign = Decimal(-1) if acct.type in (AccountType.CLIENT_DDA,) else Decimal(1)
        opening = Decimal(0)
        per_event: dict[int, tuple[Decimal, str | None]] = {}
        for seq, amount, vdate in rows:
            value = sign * Decimal(amount)
            if seq < self._day_start_seq:
                opening += value
            else:
                prior = per_event.get(seq, (Decimal(0), vdate))
                per_event[seq] = (prior[0] + value, vdate or prior[1])
        entries = [
            StatementEntry(
                f"SIM-ENT-{seq}",
                abs(net),
                "CRDT" if net > 0 else "DBIT",
                date.fromisoformat(vdate) if vdate else self.clock.today,
            )
            for seq, (net, vdate) in per_event.items()
            if net != 0
        ]
        return opening, entries

    def camt053(self, account: str) -> Camt053:
        opening, entries = self._account_entries(account)
        closing = opening + sum((e.signed_amount for e in entries), Decimal(0))
        return Camt053(
            self._next("STMT"),
            self.clock.now,
            Bic(BANK_BIC),
            Bic(BANK_BIC),
            account,
            Currency.USD,
            self.clock.today,
            opening,
            closing,
            tuple(entries),
        )

    def camt054s(self, account: str) -> list[Camt054]:
        _opening, entries = self._account_entries(account)
        return [
            Camt054(
                self._next("NTFN"),
                self.clock.now,
                Bic(BANK_BIC),
                Bic(BANK_BIC),
                account,
                e.ref,
                e.amount,
                Currency.USD,
                e.credit_debit,
                e.value_date,
            )
            for e in entries
        ]

    def reconcile(self, statement: Camt053) -> Reconciliation:
        breaks: list[str] = []
        summed = statement.opening + sum((e.signed_amount for e in statement.entries), Decimal(0))
        if summed != statement.closing:
            breaks.append(
                f"opening plus entries is {summed}, statement closing is {statement.closing}"
            )
        booked = self.ledger_balance(statement.account)
        if statement.closing != booked:
            breaks.append(f"statement closing {statement.closing} differs from the ledger {booked}")
        return Reconciliation(tuple(breaks))

    def schema_errors(self, xml: str) -> list[str]:
        """Errors against the official ISO 20022 schemas held in schemas/iso20022 (M1)."""
        from permutatio.messages.schema import schema_errors

        return schema_errors(xml)

    # ---- helpers for scenarios ----------------------------------------------------------------
    def settled_payment(self, client: str, amount: str, currency: str) -> Payment:
        pay = self.instruct_and_reserve(client, amount, currency)
        self.send(pay)
        self.street.reply(pay, "ACSC")
        return pay

    def unresolved_payment(self) -> Payment:
        pay = self.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
        self.send(pay)
        self.clock.advance_past_deadline(pay)
        return pay

    def sample_of_every_message_type(self) -> list[Message]:
        pay = self.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "250.00", "USD")
        pacs008 = self.send(pay)
        return [
            self.pain001("SIM-CLI-ANA", "10.00", "USD"),
            pacs008,
            self.street.status_for(pay, "ACSC"),
            self.street.return_funds(pay, "AC03"),
            self.request_cancellation(pay),
            Camt029(
                self._next("RSL"),
                self.clock.now,
                Bic(STREET_BIC),
                Bic(BANK_BIC),
                "SIM-CASE-X",
                pay.uetr,
                "RJCR",
            ),
            *self.camt054s("SIM-DDA-BRIGHTWELL-USD")[:1],
            self.camt053("SIM-DDA-BRIGHTWELL-USD"),
        ]

    def run_scenario(self, name: str) -> None:
        if name != "busy_day":
            raise ValueError(f"unknown scenario {name}")
        a = self.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "126400.00", "USD")
        b = self.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "248900.00", "USD")
        c = self.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "41250.75", "USD")
        d = self.instruct_and_reserve("SIM-CLI-ANA", "1850.00", "USD")
        for pay in (a, b, c, d):
            self.send(pay)
        self.street.reply(a, "ACSC")
        self.street.reply(b, "RJCT", "AC04")
        self.street.reply(d, "ACSC")
        self.receive(self.street.return_funds(d, "AC03"))
        self.clock.advance_past_deadline(c)

    # ---- replay (test 18) ---------------------------------------------------------------------
    def replay_from_message_log(self) -> MessageLab:
        """Rebuild the day in a fresh lab from the recorded messages and actions only."""
        twin = MessageLab.fresh(self.seed)
        twin._replaying = True
        for event in self.store.events():
            if event.seq < self._day_start_seq:
                continue
            if event.kind == "MESSAGE_IN":
                msg = m.parse(event.payload["xml"])
                if isinstance(msg, Pain001):
                    twin.receive(msg)
                    twin._counter = max(twin._counter, _serial(msg.end_to_end_id))
                else:
                    if isinstance(msg, (Pacs002, Camt029)):
                        twin.street.counter = max(twin.street.counter, _serial(msg.msg_id))
                    twin.receive(msg)
            elif event.kind == "MESSAGE_OUT":
                msg = m.parse(event.payload["xml"])
                if isinstance(msg, Pacs008):
                    twin._apply_send(msg)
                elif isinstance(msg, Camt056):
                    twin._apply_cancel_request(msg)
            elif event.kind == "ACTION":
                payload = event.payload
                if payload["type"] == "reserved":
                    instruction = next(
                        mm
                        for mm in (
                            m.parse(e.payload["xml"]) for e in twin.store.events("MESSAGE_IN")
                        )
                        if isinstance(mm, Pain001) and mm.end_to_end_id == payload["e2e"]
                    )
                    replaces = (
                        twin._payments.get(payload["replaces"]) if payload["replaces"] else None
                    )
                    pay = twin._reserve(instruction, payload["client"], replaces)
                    if pay.uetr != payload["uetr"]:
                        twin._payments.pop(pay.uetr)
                        twin._payments[payload["uetr"]] = Payment(
                            **{**pay.__dict__, "uetr": payload["uetr"]}
                        )
                else:
                    twin._action(payload)
        return twin


def _serial(identifier: str) -> int:
    tail = identifier.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else 0
