"""The message lab: payments travel, the street answers, the books follow the answers.

ORDER PERMUTATIO-1 (WP3 to WP6) and ORDER PERMUTATIO-1H (H1 to H4). One synthetic bank
(Talvane Bank, N.A.), its client accounts, a deterministic street responder, and the
PERMUTATIO-0 ledger and reservation engine underneath.

**The event store is the only truth.** Payments, sent messages, held statuses,
cancellation cases, evidence, returns, exceptions and the lab's clock are all read
from append-only events, never held in memory. A lab reopened on the same store in a
new process therefore continues exactly where the last one stopped (H4).

Rules:

* One UETR per payment, derived from its end-to-end identifier. A second pacs.008
  with the same UETR is refused (WP3).
* The creditor the client instructed is the creditor paid (H1). ``trace`` shows the
  creditor and amount at every stage, so any divergence is visible.
* A message repeated with the same sender and identifier is recorded once (WP3).
* A status that arrives before its payment was sent is held, then applied once (WP3).
* The ledger moves only on the street's answers (WP4).
* A camt.029 confirming cancellation, or a rejection arriving after the payment went
  UNRESOLVED, is evidence, never authority: two different people still resolve (H3).
* Returns are capped at the amount still returnable; any excess goes to suspense for
  investigation (H2).

ORDER PERMUTATIO-2 (where did it stop). Talvane Bank reaches Fedwire through a USD
clearing bank, so a payment passes four hops: Talvane, the clearer, Fedwire, the
beneficiary's bank. Fedwire's reference (IMAD and OMAD) is the receipt that the Fed
accepted, and Fedwire settlement is final. So:

* No Fed reference means there is no evidence the payment reached the Fed: chase the
  clearer, and say only what is confirmed (the receipt may be late or lost). Only the
  clearer's written confirmation that it never released the payment lets two people
  resolve it; a Fed settlement that turns up later still goes to suspense, never lost.
* A Fed reference means the money left Talvane, finally: chase the beneficiary's bank.
  Resend and a not-executed resolution are refused; recovery is a return.
* A Fed settlement arriving after the client's cash was released is never lost: it goes
  to suspense as a named investigation, and the books still balance.

ORDER PERMUTATIO-7 (one release path). A reserved instruction is staged with the release
engine by the intake agent, with provenance, and screened by the screening service. Only
a person entitled for the client may authorize it, and ``send`` releases it at the
engine's single commit point under the client's mandate. No pacs.008 leaves without a
committed release intent for that exact order.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from permutatio.clock import Clock, Leg, LegStatus
from permutatio.errors import IdempotencyKeyReused, PermutatioError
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
from permutatio.rails import Disposition, Position
from permutatio.refdata import ReferenceData, load_reference_data
from permutatio.release import (
    BENEFICIARY_PROPOSED,
    BENEFICIARY_REVOKED,
    BENEFICIARY_VERIFIED,
    CALLBACK_CHANGED,
    CALLBACK_PROPOSED,
    AuthorityError,
    CallbackNumbers,
    Directory,
    Mandate,
    Order,
    Provenance,
    ReleaseEngine,
    ReleaseResult,
)
from permutatio.reservations import (
    Authority,
    RateQuote,
    ReservationEngine,
    ReservationRequest,
    ReservationStatus,
    TransitionRefused,
)
from permutatio.screening import Watchlist, screen_order

START = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
"""09:00 New York on Wednesday 3 March 2027, an open day on every calendar."""

BANK_BIC = "TALVUS30"
STREET_BIC = "STRTUS30"
PEOPLE: dict[str, str] = Directory.load().people
"""Logins resolve to people through the one register, data/people.json (B7; CTRL-1, F07)."""

CLEARER_BIC = "ASHGUS30"
CLEARER_NAME = "Ashgrove Clearing Bank"
BENEFICIARY_BANK_NAME = "the beneficiary's bank"
NEW_YORK = ZoneInfo("America/New_York")
HOPS = ("SENT", "CLEARER_ACCEPTED", "FED_SETTLED", "BENEFICIARY_CREDITED")
"""The four hops of a Fedwire payment sent through a USD clearer (ORDER PERMUTATIO-2)."""
CB_ACCOUNT = "SIM-CB-NA-USD"
SUSPENSE = "SIM-SUS-NA-USD"
RAIL_WINDOW = "FEDWIRE_FUNDS"
OPERATIONS = "Payments operations"

CLIENTS: dict[str, tuple[str, str, Decimal]] = {
    "SIM-CLI-BRIGHTWELL": ("Brightwell Tools Inc", "SIM-DDA-BRIGHTWELL-USD", Decimal("5000000.00")),
    "SIM-CLI-ANA": ("Ana R", "SIM-DDA-ANA-USD", Decimal("200000.00")),
}
MANDATES: dict[str, Mandate] = {
    "SIM-CLI-BRIGHTWELL": Mandate("SIM-MND-BRIGHTWELL", 1, "SIM-CLI-BRIGHTWELL",
                                  Decimal("5000000.00"), Decimal("10000000.00"),
                                  Decimal("250000.00")),
    "SIM-CLI-ANA": Mandate("SIM-MND-ANA", 1, "SIM-CLI-ANA", Decimal("200000.00"),
                           Decimal("200000.00"), Decimal("50000.00")),
}  # fmt: skip
"""Each client's payment mandate: per-payment and daily limits, and the amount above which
an approval must be confirmed on a second channel (B5). SYNTHETIC."""
AUTHORIZER: dict[str, str] = {"SIM-CLI-BRIGHTWELL": "brightwell.treasurer", "SIM-CLI-ANA": "ana.r"}
"""Who authorizes each client's payments in the scenario helpers. Tests choose their own."""
INTAKE = Provenance("agent.intake", "intake-1.0", "", "POL-8.2-INTAKE")


class NotReleased(PermutatioError):
    """The release engine did not release the payment; nothing was sent."""

    def __init__(self, result: ReleaseResult) -> None:
        self.result = result
        view = result.view("person")
        super().__init__(f"{result.disposition.value} ({view['code']}): {view['reason']}")


BANK_ADDRESS = PostalAddress("Exchange Place", "1", "07302", "Jersey City", "US")
STREET_PARTY = Party(
    "Hartley Steel Supply",
    PostalAddress("Furnace Road", "40", "15201", "Pittsburgh", "US"),
    "SIM-EXT-HARTLEY",
)
SECOND_SUPPLIER = Party(
    "Pellam Freight",
    PostalAddress("Harbor Road", "7", "07114", "Newark", "US"),
    "SIM-EXT-PELLAM",
)


class DuplicateUetr(PermutatioError):
    """A second pacs.008 with a UETR already sent."""


class Errors:
    """The refusals a caller can expect, in one place."""

    UnstructuredAddress = m.UnstructuredAddress
    InvalidAmount = m.InvalidAmount
    WouldTruncate = m.WouldTruncate
    NotATestBic = m.NotATestBic
    TransitionRefused = TransitionRefused
    DuplicateUetr = DuplicateUetr
    NotReleased = NotReleased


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
    creditor: Party
    remittance: str


@dataclass(frozen=True)
class ExceptionItem:
    kind: str
    detail: str
    owner: str = OPERATIONS
    uetr: str | None = None


@dataclass(frozen=True)
class FedReference:
    """Fedwire's receipt. Synthetic identifiers; the real layout is pinned in ORDER 2, P6."""

    imad: str
    omad: str
    at: datetime


@dataclass(frozen=True)
class Location:
    """Where a payment is, who acts next, and what the client is told (ORDER PERMUTATIO-2)."""

    last_hop: str | None
    place: str
    fed: FedReference | None
    owner: str
    action: str
    client_text: str


@dataclass(frozen=True)
class Reconciliation:
    breaks: tuple[str, ...]


def uetr_for(seed: int, end_to_end_id: str) -> str:
    """A version 4 UETR derived from the instruction, so a restart never reissues one."""
    digest = uuid.uuid5(uuid.NAMESPACE_URL, f"permutatio:{seed}:{end_to_end_id}")
    return str(uuid.UUID(bytes=digest.bytes, version=4))


@dataclass
class SimClock:
    """The lab's own time, persisted as events. Advancing past a deadline sweeps."""

    lab: MessageLab

    @property
    def now(self) -> datetime:
        events = self.lab.store.events("CLOCK")
        return datetime.fromisoformat(events[-1].payload["now"]) if events else START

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
        sent = self.lab.sent().get(pay.uetr)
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
        case = self.lab.cases()[pay.uetr]["case_id"]
        answer = Camt029(
            self._id("RSL"), self.lab.clock.now, Bic(STREET_BIC), Bic(BANK_BIC),
            case, pay.uetr, status,
        )  # fmt: skip
        return self.lab.receive(answer)

    def return_funds(
        self, pay: Payment, reason: str, amount: str | None = None, return_id: str | None = None
    ) -> Pacs004:
        return Pacs004(
            self._id("RTN"), self.lab.clock.now, Bic(STREET_BIC), Bic(BANK_BIC),
            return_id or f"SIM-RTR-{pay.key}", pay.uetr,
            Decimal(amount) if amount is not None else pay.amount, pay.currency,
            self.lab.clock.today, reason,
        )  # fmt: skip

    def return_funds_unknown_uetr(self, amount: str, currency: str) -> Pacs004:
        rid = self._id("RTN")
        return Pacs004(
            rid, self.lab.clock.now, Bic(STREET_BIC), Bic(BANK_BIC),
            f"SIM-RTR-STRAY-{self.counter}", uetr_for(self.lab.seed, rid),
            Decimal(amount), Currency(currency), self.lab.clock.today, "AC03",
        )  # fmt: skip


@dataclass
class UsdClearer:
    """Talvane's USD clearing bank: the hop between Talvane and Fedwire (ORDER 2, P1).

    Its acknowledgements are recorded as actions so a replay reproduces them exactly.
    """

    lab: MessageLab

    def _sent(self, pay: Payment) -> None:
        if pay.uetr not in self.lab.sent():
            raise TransitionRefused(f"{pay.payment_id} was never sent; no hop can see it")

    def accept(self, pay: Payment) -> None:
        """The clearer acknowledges receipt; it has not yet released to Fedwire."""
        self._sent(pay)
        self.lab._action({"type": "clearer_accept", "uetr": pay.uetr})

    def settle_at_fed(self, pay: Payment) -> FedReference:
        """The clearer releases to Fedwire and the Fed accepts: settled, final."""
        self._sent(pay)
        existing = self.lab.fed_reference(pay)
        if existing is not None:
            return existing
        n = len([e for e in self.lab.store.events("HOP") if e.payload["hop"] == "FED_SETTLED"])
        stamp = f"{self.lab.clock.today:%Y%m%d}"
        self.lab._action(
            {
                "type": "fed_settled",
                "uetr": pay.uetr,
                "imad": f"SIM-IMAD-{stamp}-{CLEARER_BIC}-{n + 1:06d}",
                "omad": f"SIM-OMAD-{stamp}-{STREET_BIC}-{n + 1:06d}",
                "at": self.lab.clock.now.isoformat(),
            }
        )
        found = self.lab.fed_reference(pay)
        assert found is not None
        return found

    def confirm_not_released(self, pay: Payment) -> None:
        """The clearer confirms in writing it never released the payment to Fedwire."""
        self._sent(pay)
        self.lab._action({"type": "clearer_not_released", "uetr": pay.uetr})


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
    clearer: UsdClearer = field(init=False)
    release: ReleaseEngine = field(init=False)
    watchlist: Watchlist = field(init=False)
    errors: type[Errors] = Errors
    _counter: int = 0

    def __post_init__(self) -> None:
        self.clock = SimClock(self)
        self.street = Street(self)
        self.clearer = UsdClearer(self)
        self.release = ReleaseEngine(
            self.store,
            Directory.load(),
            clock=self.rail_clock,
            require_verified_beneficiary=True,
            callback_numbers=CallbackNumbers.load(),
        )
        self.watchlist = Watchlist.load()

    # ---- construction -------------------------------------------------------------------------
    @classmethod
    def _bare(cls, seed: int, path: str) -> MessageLab:
        refdata = load_reference_data()
        store = EventStore(path)
        ledger = Ledger(store, refdata)
        return cls(seed, refdata, store, ledger, ReservationEngine(store, ledger, refdata), Clock())

    @classmethod
    def fresh(cls, seed: int = 7, path: str = ":memory:") -> MessageLab:
        lab = cls._bare(seed, path)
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
            lab.ledger.open_account(acct, f"open:{acct.id}")
        for _client, (_name, dda, amount) in CLIENTS.items():
            lab.ledger.post(
                [
                    Posting(CB_ACCOUNT, PositionState.SETTLED_CASH, amount),
                    Posting(dda, PositionState.SETTLED_CASH, -amount),
                ],
                f"fund:{dda}",
                "synthetic opening deposit",
            )
        for mandate in MANDATES.values():
            lab.release.set_mandate("head.c", mandate)
        lab.store.append("day-start", "DAY_START", {"seed": seed, "at": START.isoformat()})
        return lab

    @classmethod
    def open(cls, path: str) -> MessageLab:
        """Reopen a lab on an existing store in a new process and carry on (H4)."""
        start = EventStore(path).events("DAY_START")
        if not start:
            raise PermutatioError(f"{path} holds no simulator day")
        lab = cls._bare(int(start[0].payload["seed"]), path)
        keys = [str(r[0]) for r in lab.store.conn.execute("SELECT idempotency_key FROM events")]
        lab._counter = max(
            (_serial(k) for k in keys if not k.startswith(f"in:{STREET_BIC}")), default=0
        )
        lab.street.counter = max(
            (_serial(k) for k in keys if k.startswith(f"in:{STREET_BIC}")), default=0
        )
        return lab

    @property
    def day_start_seq(self) -> int:
        return self.store.events("DAY_START")[0].seq

    # ---- identifiers --------------------------------------------------------------------------
    def _next(self, prefix: str) -> str:
        self._counter += 1
        return f"SIM-{prefix}-{self._counter:05d}"

    def bic(self, code: str) -> Bic:
        return Bic(code)

    # ---- state, read from the store (H4) ------------------------------------------------------
    def _messages(self, kind: str) -> list[Message]:
        return [m.parse(e.payload["xml"]) for e in self.store.events(kind)]

    def instructions(self) -> dict[str, Pain001]:
        return {
            msg.end_to_end_id: msg
            for msg in self._messages("MESSAGE_IN")
            if isinstance(msg, Pain001)
        }

    def payments(self) -> dict[str, Payment]:
        found = self.instructions()
        out: dict[str, Payment] = {}
        for event in self.store.events("ACTION"):
            p = event.payload
            if p["type"] != "reserved":
                continue
            msg = found[p["e2e"]]
            key = msg.end_to_end_id
            out[p["uetr"]] = Payment(
                key, f"PAY-{key}", f"RSV-{key}", p["uetr"], key, p["client"],
                msg.debtor.account, msg.amount, msg.currency, p["outcome"],
                msg.creditor, msg.remittance,
            )  # fmt: skip
        return out

    def payment(self, uetr: str) -> Payment:
        return self.payments()[uetr]

    def original_of(self, pay: Payment) -> str | None:
        """The UETR this payment replaces, if it is a replacement."""
        for event in self.store.events("ACTION"):
            p = event.payload
            if p["type"] == "reserved" and p["uetr"] == pay.uetr:
                return p.get("replaces")
        return None

    def replacements_of(self, pay: Payment) -> list[str]:
        """UETRs of payments created to replace this one."""
        return [
            e.payload["uetr"] for e in self.store.events("ACTION")
            if e.payload["type"] == "reserved" and e.payload.get("replaces") == pay.uetr
        ]  # fmt: skip

    def sent(self) -> dict[str, Pacs008]:
        return {msg.uetr: msg for msg in self._messages("MESSAGE_OUT") if isinstance(msg, Pacs008)}

    def held(self) -> dict[str, Pacs002]:
        applied = {e.payload["msg_id"] for e in self.store.events("ORPHAN_APPLIED")}
        out: dict[str, Pacs002] = {}
        for event in self.store.events("ORPHAN_HELD"):
            msg = m.parse(event.payload["xml"])
            assert isinstance(msg, Pacs002)
            if msg.msg_id not in applied:
                out[msg.uetr] = msg
        return out

    def cases(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for event in self.store.events("CASE"):
            out.setdefault(event.payload["uetr"], {}).update(event.payload)
        return out

    def evidence(self, uetr: str) -> str | None:
        found = [
            str(e.payload["evidence"])
            for e in self.store.events("EVIDENCE")
            if e.payload["uetr"] == uetr
        ]
        return found[-1] if found else None

    def returned(self, uetr: str) -> Decimal:
        return sum(
            (
                Decimal(e.payload["amount"])
                for e in self.store.events("RETURN_APPLIED")
                if e.payload["uetr"] == uetr
            ),
            Decimal(0),
        )

    def exceptions(self) -> list[ExceptionItem]:
        return [
            ExceptionItem(
                e.payload["kind"], e.payload["detail"], e.payload["owner"], e.payload.get("uetr")
            )
            for e in self.store.events("EXCEPTION")
        ]

    def hops(self, pay: Payment) -> list[str]:
        """The hops this payment is proven to have reached, in order."""
        reached = {
            e.payload["hop"] for e in self.store.events("HOP") if e.payload["uetr"] == pay.uetr
        }
        if pay.uetr in self.sent():
            reached.add("SENT")
        return [h for h in HOPS if h in reached]

    def fed_reference(self, pay: Payment) -> FedReference | None:
        for e in self.store.events("HOP"):
            p = e.payload
            if p["uetr"] == pay.uetr and p["hop"] == "FED_SETTLED":
                return FedReference(p["imad"], p["omad"], datetime.fromisoformat(p["at"]))
        return None

    def _hop(self, uetr: str, hop: str, **values: Any) -> None:
        self.store.append(f"hop:{uetr}:{hop}", "HOP", {"uetr": uetr, "hop": hop, **values})

    def orphans(self) -> list[str]:
        return [msg.msg_id for msg in self.held().values()]

    def _case(self, uetr: str, key: str, **values: Any) -> None:
        self.store.append(f"case:{uetr}:{key}", "CASE", {"uetr": uetr, **values})

    def _evidence(self, uetr: str, evidence: str) -> None:
        self.store.append(
            f"evidence:{uetr}:{evidence}", "EVIDENCE", {"uetr": uetr, "evidence": evidence}
        )

    def _exception(self, key: str, kind: str, detail: str, uetr: str | None) -> None:
        self.store.append(
            f"exc:{key}",
            "EXCEPTION",
            {"kind": kind, "detail": detail, "owner": OPERATIONS, "uetr": uetr},
        )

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
            self._next("PAIN"), self.clock.now, Bic(BANK_BIC), Bic(BANK_BIC), self._next("E2E"),
            Decimal(amount), Currency(currency), self.clock.today,
            Party(name, BANK_ADDRESS, account), creditor, Bic(STREET_BIC), remittance,
        )  # fmt: skip

    def instruct_and_reserve(
        self,
        client: str,
        amount: str,
        currency: str,
        replaces: Payment | None = None,
        creditor: Party = STREET_PARTY,
        remittance: str = "Invoice settlement",
    ) -> Payment:
        msg = self.pain001(client, amount, currency, creditor=creditor, remittance=remittance)
        self.receive(msg)
        return self._reserve(msg, client, replaces)

    def _reserve(self, msg: Pain001, client: str, replaces: Payment | None) -> Payment:
        key = msg.end_to_end_id
        if replaces is not None and self.fed_reference(replaces) is not None:
            # The original executed at the Fed: a replacement would pay twice (CTRL-1, F01).
            uetr = uetr_for(self.seed, key)
            self._action(
                {"type": "reserved", "e2e": key, "client": client, "uetr": uetr,
                 "replaces": replaces.uetr, "outcome": "REFUSED_ORIGINAL_EXECUTED"},
                apply=False,
            )  # fmt: skip
            return self.payment(uetr)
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
        uetr = uetr_for(self.seed, key)
        if decision.outcome.value == "RESERVED":
            self._stage(msg, client)
        self._action(
            {
                "type": "reserved",
                "e2e": key,
                "client": client,
                "uetr": uetr,
                "replaces": replaces.uetr if replaces else None,
                "outcome": decision.outcome.value,
            },
            apply=False,
        )
        return self.payment(uetr)

    # ---- release (ORDER PERMUTATIO-7) ----------------------------------------------------------
    def _instruction_order(self, msg: Pain001, client: str) -> Order:
        return Order(
            order_id=f"PAY-{msg.end_to_end_id}", principal=client, debit_account=msg.debtor.account,
            account_owner=client, beneficiary_name=msg.creditor.name,
            beneficiary_account=msg.creditor.account, beneficiary_bank_rails=(RAIL_WINDOW,),
            amount=msg.amount, currency=msg.currency.value, value_date=msg.requested_date,
            named_rail=RAIL_WINDOW, parties=(msg.debtor.account,),
        )  # fmt: skip

    def _stage(self, msg: Pain001, client: str) -> None:
        """Stage and screen the order derived from the reserved instruction."""
        order = self._instruction_order(msg, client)
        inputs = hashlib.sha256(msg.render().encode("utf-8")).hexdigest()
        prov = Provenance(INTAKE.agent, INTAKE.version, f"sha256:{inputs}", INTAKE.policy_row)
        digest = self.release.stage(INTAKE.agent, order, prov)
        screen_order(self.release, order, digest, self.watchlist)

    def order_of(self, pay: Payment) -> Order:
        """The order staged for this payment, as the release engine holds it."""
        return self.release.order(pay.payment_id)

    def digest_of(self, pay: Payment) -> str:
        return self.order_of(pay).digest()

    def authorize(self, pay: Payment, by: str, second_channel: bool = False) -> None:
        """A person signs the exact staged order. The engine decides whether it counts."""
        self.release.approve(by, pay.payment_id, self.digest_of(pay), second_channel)

    def verify_beneficiary(
        self, pay: Payment, by: str = "ops.a", callback_reference: str | None = None
    ) -> None:
        """The call-back step for a new beneficiary (charter 8.7, 8.8 rule 3): the intake agent
        proposes the creditor, and a different human records the call-back they made on a
        number already on file. Nothing happens if the creditor is already verified."""
        order = self.order_of(pay)
        known = self.release.beneficiary_verified(
            order.principal, order.beneficiary_account, order.beneficiary_name
        )
        if known:
            return
        self.release.propose_beneficiary(
            "agent.intake", order.principal, order.beneficiary_account, order.beneficiary_name
        )
        self.release.verify_beneficiary(
            by,
            order.principal,
            order.beneficiary_account,
            order.beneficiary_name,
            callback_reference or self._on_file_number(order.principal),
        )

    def _on_file_number(self, principal: str) -> str:
        if self.release.callback_numbers is None:
            return f"SIM-CALLBACK-{principal}"
        found = sorted(self.release.numbers_on_file(principal))
        if not found:
            raise AuthorityError(f"no call-back number is on file for {principal}")
        return found[0]

    def halt(self, by: str, on: bool = True) -> None:
        """A person freezes (or resumes) every release from the lab (8.3 rule 7)."""
        self.release.halt(by, on)

    def release_decisions(self, pay: Payment) -> list[dict[str, Any]]:
        return [
            e.payload for e in self.store.events("RELEASE_DECISION")
            if e.payload["order_id"] == pay.payment_id
        ]  # fmt: skip

    # ---- outbound -----------------------------------------------------------------------------
    def send(self, pay: Payment) -> Pacs008:
        if pay.uetr in self.sent():
            raise DuplicateUetr(f"UETR {pay.uetr} was already sent; nothing is sent twice")
        original = self.original_of(pay)
        if original is not None and self.fed_reference(self.payment(original)) is not None:
            raise DuplicateUetr(
                f"{pay.payment_id} replaces a payment the Fed has since settled; sending it "
                "would pay twice (CTRL-1, F01)"
            )
        if pay.outcome != "RESERVED":
            raise TransitionRefused(f"{pay.payment_id} was {pay.outcome}; only RESERVED sends")
        if self.status(pay) != ReservationStatus.RESERVED.value:
            raise TransitionRefused(f"{pay.payment_id} is {self.status(pay)}; only RESERVED sends")
        if self.release.halted():
            # Even a payment already committed is not sent while the halt is on (8.3 rule 7).
            raise TransitionRefused("the emergency halt is on; nothing is sent")
        # Funded by its own reservation: the cash is already held for this payment.
        result = self.release.release(
            "release-engine", pay.payment_id, MANDATES[pay.client].mandate_id,
            Position(pay.amount), self.clock.now,
        )  # fmt: skip
        if result.disposition is not Disposition.PASS:
            raise NotReleased(result)
        if result.rail != RAIL_WINDOW:
            raise NotReleased(result)
        order = self.order_of(pay)
        instructed = self.instructions()[pay.end_to_end_id]
        msg = Pacs008(
            self._next("PACS"), self.clock.now, Bic(BANK_BIC), Bic(STREET_BIC), pay.uetr,
            pay.end_to_end_id, self._next("INSTR"), order.amount, Currency(order.currency),
            order.value_date, instructed.debtor, instructed.creditor,
            Bic(BANK_BIC), Bic(STREET_BIC), instructed.remittance,
        )  # fmt: skip
        from permutatio.messages.schema import schema_errors

        problems = schema_errors(msg.render())
        if problems:
            raise m.MessageError(f"pacs.008 fails its official schema, not sent: {problems[0]}")
        self._apply_send(msg)
        return msg

    def _apply_send(self, msg: Pacs008) -> None:
        with self.store.transaction():
            pay = self.payment(msg.uetr)
            # Rechecked under the write lock: a second writer cannot send the same UETR (F09).
            if msg.uetr in self.sent():
                raise DuplicateUetr(f"UETR {msg.uetr} was already sent; nothing is sent twice")
            intent = self.store.find(f"intent:{pay.payment_id}")
            if intent is None:
                raise TransitionRefused(
                    f"{pay.payment_id} has no committed release intent; nothing is sent (B22)"
                )
            if self.release.halted():
                raise TransitionRefused("the emergency halt is on; nothing is sent")
            original = self.original_of(pay)
            if original is not None and self.fed_reference(self.payment(original)) is not None:
                raise DuplicateUetr("the original payment settled before replacement dispatch")
            instruction = self.instructions()[pay.end_to_end_id]
            order = self._instruction_order(instruction, pay.client)
            if (
                intent.payload["digest"] != order.digest()
                or self.digest_of(pay) != intent.payload["digest"]
                or intent.payload["rail"] != RAIL_WINDOW
                or msg.end_to_end_id != instruction.end_to_end_id
                or msg.debtor != instruction.debtor
                or msg.creditor != instruction.creditor
                or msg.remittance != instruction.remittance
                or msg.amount != order.amount
                or msg.currency.value != order.currency
                or msg.settlement_date != order.value_date
            ):
                raise m.MessageError("outbound payment differs from its committed instruction")
            window = self.rail_clock.leg_status(Leg(RAIL_WINDOW, order.value_date), self.clock.now)
            if window.status is not LegStatus.REACHABLE:
                raise TransitionRefused(f"approved value date unavailable: {window.reason}")
            self.store.append(f"out:{msg.msg_id}", "MESSAGE_OUT", {"xml": msg.render()})
            self.engine.transition(
                pay.reservation_id, ReservationStatus.IN_FLIGHT, f"sent:{pay.uetr}"
            )
        early = self.held().get(msg.uetr)
        if early is not None:
            self.store.append(
                f"orphan-applied:{early.msg_id}", "ORPHAN_APPLIED", {"msg_id": early.msg_id}
            )
            self._apply_status(early)

    def request_cancellation(self, pay: Payment, reason: str = "DUPL") -> Camt056:
        msg = Camt056(
            self._next("CXL"), self.clock.now, Bic(BANK_BIC), Bic(STREET_BIC),
            self._next("CASE"), pay.uetr, reason,
        )  # fmt: skip
        self._apply_cancel_request(msg)
        return msg

    def _apply_cancel_request(self, msg: Camt056) -> None:
        from permutatio.messages.schema import schema_errors

        problems = schema_errors(msg.render())
        if problems:  # every outbound type passes the same boundary (review CTRL-1, F10)
            raise m.MessageError(f"camt.056 fails its official schema, not sent: {problems[0]}")
        self.store.append(f"out:{msg.msg_id}", "MESSAGE_OUT", {"xml": msg.render()})
        self._case(msg.original_uetr, msg.msg_id, case_id=msg.case_id, status="REQUESTED")

    # ---- inbound ------------------------------------------------------------------------------
    def receive(self, msg: Message) -> Receipt:
        """Record an inbound message once, then apply it once."""
        with self.store.transaction():
            key = f"in:{msg.sender.code}:{msg.msg_id}"
            prior = self.store.find(key)
            if prior is not None:
                if prior.payload.get("xml") != msg.render():
                    raise IdempotencyKeyReused(
                        f"{msg.sender.code} reused message id {msg.msg_id} for different content; "
                        "the first stands (review CTRL-1, F05)"
                    )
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
            if msg.uetr not in self.sent():
                self.store.append(
                    f"orphan:{msg.msg_id}",
                    "ORPHAN_HELD",
                    {"xml": msg.render(), "msg_id": msg.msg_id},
                )
                return
            self._apply_status(msg)
        elif isinstance(msg, Camt029):
            case = self.cases().get(msg.original_uetr)
            if case is not None and case["status"] == "REQUESTED":
                confirmed = msg.status == "CNCL"
                self._case(
                    msg.original_uetr,
                    msg.msg_id,
                    status="CONFIRMED_NOT_EXECUTED" if confirmed else "REFUSED",
                )
                if confirmed:
                    self._evidence(msg.original_uetr, f"camt.029 CNCL {msg.msg_id}")
        elif isinstance(msg, Pacs004):
            self._apply_return(msg)

    def _apply_status(self, msg: Pacs002) -> None:
        pay = self.payment(msg.uetr)
        current = ReservationStatus(self.status(pay))
        if msg.status == "ACSC":
            self._hop(pay.uetr, "BENEFICIARY_CREDITED", msg_id=msg.msg_id)
        if msg.status == "RJCT" and self.fed_reference(pay) is not None:
            # After Fedwire settled, a rejection cannot undo the payment: only a return can.
            self._exception(
                msg.msg_id,
                "REJECTED_AFTER_FED_SETTLEMENT",
                f"{pay.payment_id}: rejected ({msg.reason}) after Fedwire settled it; "
                "the money left Talvane finally, so recovery is a return (pacs.004)",
                pay.uetr,
            )
            return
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
            if pay.uetr in self.cases():
                self._case(pay.uetr, msg.msg_id, status="FAILED_ALREADY_SETTLED")
        elif msg.status == "RJCT" and current is ReservationStatus.IN_FLIGHT:
            self.engine.transition(
                pay.reservation_id, ReservationStatus.RELEASED, f"rjct:{msg.msg_id}"
            )
        elif msg.status == "RJCT" and current is ReservationStatus.UNRESOLVED:
            # H3: definitive evidence after the timeout opens a named investigation. The
            # money stays held until two different people resolve on that evidence.
            self._evidence(pay.uetr, f"pacs.002 RJCT {msg.reason} {msg.msg_id}")
            self._exception(
                msg.msg_id,
                "REJECTED_AFTER_TIMEOUT",
                f"{pay.payment_id}: rejected ({msg.reason}) after it went UNRESOLVED; "
                "two approvers resolve to release the client's cash",
                pay.uetr,
            )

    def _apply_return(self, msg: Pacs004) -> None:
        pay = self.payments().get(msg.original_uetr)
        if pay is not None and msg.currency != pay.currency:
            # Never credit one currency's amount as another's (review CTRL-1, F06).
            self._exception(
                msg.return_id,
                "RETURN_CURRENCY_MISMATCH",
                f"{msg.return_id}: returns {msg.currency} {msg.amount} for {pay.payment_id}, "
                f"which was paid in {pay.currency}; nothing booked, investigate",
                pay.uetr,
            )
            return
        settled = pay is not None and self.status(pay) == ReservationStatus.SETTLED.value
        remaining = Decimal(0)
        if pay is not None and settled:
            remaining = pay.amount - self.returned(pay.uetr)
        fits = pay is not None and settled and msg.amount <= remaining
        target = pay.account if (fits and pay is not None) else SUSPENSE
        with self.store.transaction():
            self.ledger.post(
                [
                    Posting(CB_ACCOUNT, PositionState.SETTLED_CASH, msg.amount),
                    Posting(target, PositionState.SETTLED_CASH, -msg.amount),
                ],
                f"return-post:{msg.return_id}",
                f"return {msg.return_id} for UETR {msg.original_uetr}",
                value_date=msg.settlement_date,
            )
            if fits and pay is not None:
                self.store.append(
                    f"return:{msg.return_id}",
                    "RETURN_APPLIED",
                    {"uetr": pay.uetr, "amount": str(msg.amount), "return_id": msg.return_id},
                )
            elif pay is not None and settled:
                self._exception(
                    msg.return_id,
                    "EXCESS_RETURN",
                    f"{msg.return_id}: {msg.amount} exceeds the {remaining} still returnable on "
                    f"{pay.payment_id}; held in suspense for investigation",
                    pay.uetr,
                )
            else:
                self._exception(
                    msg.return_id,
                    "UNMATCHED_RETURN",
                    f"{msg.return_id}: no settled payment {msg.original_uetr}",
                    msg.original_uetr,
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
                sent = self.sent()[payload["uetr"]]
                leg = self.rail_clock.leg_status(
                    Leg(RAIL_WINDOW, sent.settlement_date), self.clock.now
                )
                assert leg.deadline_utc is not None
                target = leg.deadline_utc + timedelta(minutes=1)
            else:
                target = datetime.fromisoformat(payload["to"])
            self.store.append(f"clock:{self._counter}", "CLOCK", {"now": target.isoformat()})
            self._sweep_deadlines()
        elif payload["type"] == "resolve":
            pay = self.payment(payload["uetr"])
            self.engine.transition(
                pay.reservation_id,
                ReservationStatus.RESOLVED_NOT_EXECUTED,
                f"resolve:{pay.uetr}",
                evidence=payload["evidence"],
                authorized_by=payload["authorized_by"],
                approved_by=payload["approved_by"],
            )
        elif payload["type"] == "clearer_accept":
            self._hop(payload["uetr"], "CLEARER_ACCEPTED")
        elif payload["type"] == "clearer_not_released":
            self._apply_not_released(payload["uetr"])
        elif payload["type"] == "fed_settled":
            self._apply_fed_settled(payload)
        elif payload["type"] == "release_resolved":
            pay = self.payment(payload["uetr"])
            self.engine.transition(
                pay.reservation_id, ReservationStatus.RELEASED, f"resolved-release:{pay.uetr}"
            )

    def _apply_not_released(self, uetr: str) -> None:
        pay = self.payment(uetr)
        if self.fed_reference(pay) is not None:
            self._exception(
                f"contradiction:{uetr}",
                "CONTRADICTORY_EVIDENCE",
                f"{pay.payment_id}: the clearer says it never released the payment, but "
                "Fedwire's reference shows it settled; the Fed's receipt stands",
                uetr,
            )
            return
        self._evidence(uetr, f"{CLEARER_NAME} confirms not released to Fedwire")

    def _apply_fed_settled(self, payload: dict[str, Any]) -> None:
        pay = self.payment(payload["uetr"])
        at = datetime.fromisoformat(payload["at"])
        with self.store.transaction():
            self._hop(pay.uetr, "CLEARER_ACCEPTED")
            self._hop(
                pay.uetr,
                "FED_SETTLED",
                imad=payload["imad"],
                omad=payload["omad"],
                at=payload["at"],
            )
            current = ReservationStatus(self.status(pay))
            if current is ReservationStatus.RESOLVED_NOT_EXECUTED:
                # The cash is still held: the Fed's receipt overrides the resolution.
                self.engine.transition(
                    pay.reservation_id,
                    ReservationStatus.SETTLED,
                    f"fed:{pay.uetr}",
                    settlement_account=CB_ACCOUNT,
                    value_date=at.astimezone(NEW_YORK).date(),
                )
                self._exception(
                    f"fed-contradicts:{pay.uetr}",
                    "RESOLUTION_CONTRADICTED",
                    f"{pay.payment_id}: resolved as not executed, but Fedwire settled it (IMAD "
                    f"{payload['imad']}); settled from the held cash, nothing released; review "
                    "the evidence and the two approvers",
                    pay.uetr,
                )
            elif current in (ReservationStatus.IN_FLIGHT, ReservationStatus.UNRESOLVED):
                self.engine.transition(
                    pay.reservation_id,
                    ReservationStatus.SETTLED,
                    f"fed:{pay.uetr}",
                    settlement_account=CB_ACCOUNT,
                    value_date=at.astimezone(NEW_YORK).date(),
                )
            elif current is ReservationStatus.RELEASED:
                # The client already has the cash back; the Fed debited Talvane anyway.
                # Talvane carries it in suspense, named, until it is recovered.
                self.ledger.post(
                    [
                        Posting(CB_ACCOUNT, PositionState.SETTLED_CASH, -pay.amount),
                        Posting(SUSPENSE, PositionState.SETTLED_CASH, pay.amount),
                    ],
                    f"fed-after-release:{pay.uetr}",
                    f"Fedwire settled {pay.payment_id} after its cash was released",
                    value_date=at.astimezone(NEW_YORK).date(),
                )
                self._exception(
                    f"fed-after-release:{pay.uetr}",
                    "FED_SETTLED_AFTER_RESOLUTION",
                    f"{pay.payment_id}: Fedwire settled it (IMAD {payload['imad']}) after the "
                    "client's cash was released; held in suspense, recover from the beneficiary",
                    pay.uetr,
                )
                for rep_uetr in self.replacements_of(pay):
                    if rep_uetr in self.sent():
                        self._exception(
                            f"dup-risk:{rep_uetr}",
                            "POSSIBLE_DUPLICATE_PAYOUT",
                            f"replacement {rep_uetr} was already sent and the original has now "
                            f"settled at the Fed (IMAD {payload['imad']}); recover one of them",
                            rep_uetr,
                        )

    def _sweep_deadlines(self) -> None:
        """Every payment still in flight after its rail's deadline becomes UNRESOLVED."""
        payments = self.payments()
        for uetr, msg in self.sent().items():
            pay = payments[uetr]
            if self.status(pay) != ReservationStatus.IN_FLIGHT.value:
                continue
            leg = self.rail_clock.leg_status(Leg(RAIL_WINDOW, msg.settlement_date), self.clock.now)
            if leg.status is not LegStatus.REACHABLE:
                self.engine.transition(
                    pay.reservation_id, ReservationStatus.UNRESOLVED, f"silent:{uetr}"
                )

    def resolve_not_executed(self, pay: Payment, authorized_by: str, approved_by: str) -> None:
        """Two different people resolve an UNRESOLVED payment, on the street's evidence only."""
        fed = self.fed_reference(pay)
        if fed is not None:
            raise TransitionRefused(
                f"Fedwire settled this payment (IMAD {fed.imad}); it executed and is final. "
                "Recover with a return, never a not-executed resolution"
            )
        evidence = self.evidence(pay.uetr)
        if evidence is None:
            raise TransitionRefused(
                "no evidence from the street that the payment did not execute; nothing to resolve"
            )
        first, second = PEOPLE.get(authorized_by), PEOPLE.get(approved_by)
        if first is None or second is None:
            raise TransitionRefused("both resolvers must be registered people (review CTRL-1, F07)")
        if first == second:
            raise TransitionRefused("resolution needs two different people (Annex G3)")
        self._action(
            {
                "type": "resolve",
                "uetr": pay.uetr,
                "evidence": evidence,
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
        case = self.cases().get(pay.uetr)
        return None if case is None else str(case["status"])

    def next_action(self, pay: Payment) -> tuple[str, str]:
        """Who owns the next step, and what it is, in words a treasurer can use."""
        here = self.where(pay)
        return (here.owner, here.action)

    def where(self, pay: Payment) -> Location:
        """Where the payment stopped, read from the hops it is proven to have reached.

        The Fed's reference decides which side of Fedwire the payment is on (ORDER 2).
        """
        status = self.status(pay)
        hops = self.hops(pay)
        last = hops[-1] if hops else None
        fed = self.fed_reference(pay)
        supplier = pay.creditor.name
        if status in (ReservationStatus.RELEASED.value,) and fed is None:
            return Location(
                last, "Returned to the client", None, "No one", "Complete",
                "This payment did not go. Your money is back in your account.",
            )  # fmt: skip
        if status == ReservationStatus.RESOLVED_NOT_EXECUTED.value and fed is None:
            return Location(
                last, "Proven not executed", None, OPERATIONS,
                "Release the held cash to the client",
                "We have proof this payment never went. Your money is being returned.",
            )  # fmt: skip
        if fed is not None and status == ReservationStatus.RELEASED.value:
            return Location(
                last, "Settled at the Fed after the cash was returned", fed, OPERATIONS,
                f"Recover from the beneficiary's bank (IMAD {fed.imad}); held in suspense",
                "This payment was returned to you. Nothing more is needed from you.",
            )  # fmt: skip
        if "BENEFICIARY_CREDITED" in hops:
            return Location(
                last, "Credited to the supplier", fed, "No one", "Complete",
                f"Paid. {supplier} has been credited.",
            )  # fmt: skip
        if fed is not None:
            when = fed.at.astimezone(NEW_YORK).strftime("%H:%M")
            return Location(
                last, "Settled at Fedwire; credit to the supplier unconfirmed", fed, OPERATIONS,
                f"Settled at the Fed (IMAD {fed.imad}); chase the beneficiary's bank with the "
                "IMAD and OMAD; do not resend, the money has already left",
                f"Your payment settled at the Federal Reserve at {when} New York time "
                f"(reference {fed.imad}). The receiving bank has not yet confirmed the credit "
                f"to {supplier}. Nothing will be sent twice.",
            )  # fmt: skip
        if status == ReservationStatus.UNRESOLVED.value:
            if self.evidence(pay.uetr):
                return Location(
                    last, f"Not executed, on written evidence ({self.evidence(pay.uetr)})",
                    None, OPERATIONS,
                    "Two approvers resolve on the written evidence that it did not execute; "
                    "do not resend",
                    "We have written confirmation that this payment was not executed. Two "
                    "people are checking it before your money is returned.",
                )  # fmt: skip
            # Review UX-1, finding UX-01: a missing Fed reference is evidence, not proof.
            # The receipt may be late or lost, so the wording states only what is known.
            seen = (
                f"Last confirmed at our USD clearer ({CLEARER_NAME})"
                if "CLEARER_ACCEPTED" in hops
                else f"Sent to our USD clearer ({CLEARER_NAME}), not yet acknowledged"
            )
            return Location(
                last, f"{seen}; Fedwire settlement unconfirmed", None, OPERATIONS,
                f"No Fed reference (IMAD) received. Ask {CLEARER_NAME} whether it released "
                "the payment to Fedwire and, if it did, for the IMAD; do not resend",
                "Your payment was last confirmed at our US dollar clearing bank. We have no "
                "confirmation from the Federal Reserve yet, and our payments team is tracing "
                "it. Your money is held, not lost, and will not be sent twice.",
            )  # fmt: skip
        if status in (ReservationStatus.RESERVED.value, ReservationStatus.IN_FLIGHT.value):
            place = "At Talvane Bank" if last is None else f"With {CLEARER_NAME}"
            return Location(
                last, place, None, "Talvane Bank", "Awaiting the Fed reference",
                "Your payment is on its way.",
            )  # fmt: skip
        return Location(last, status.title(), fed, "No one", "Complete", "Complete.")

    def trace(self, pay: Payment) -> dict[str, dict[str, str]]:
        """The creditor and amount at every stage of one payment (H1)."""
        instruction = self.instructions()[pay.end_to_end_id]
        reservation = next(
            r for r in self.engine.reservations() if r["reservation_id"] == pay.reservation_id
        )
        stages: dict[str, dict[str, str]] = {
            "instruction": {
                "creditor": instruction.creditor.account,
                "amount": str(instruction.amount),
            },
            "reservation": {
                "creditor": str(reservation["beneficiary_id"]),
                "amount": str(reservation["amount"]),
            },
        }
        sent = self.sent().get(pay.uetr)
        if sent is not None:
            stages["outbound"] = {"creditor": sent.creditor.account, "amount": str(sent.amount)}
            settle = [
                e
                for e in self.store.events("POSTING")
                if e.payload["memo"] == f"settle {pay.reservation_id}"
            ]
            if settle:
                line = next(x for x in settle[0].payload["lines"] if x["account_id"] == pay.account)
                stages["settlement"] = {"creditor": sent.creditor.account, "amount": line["amount"]}
        stages["returned"] = {"creditor": "", "amount": str(self.returned(pay.uetr))}
        return stages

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
        rid = self.payment(uetr).reservation_id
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
        start = self.day_start_seq
        opening = Decimal(0)
        per_event: dict[int, tuple[Decimal, str | None]] = {}
        for seq, amount, vdate in rows:
            value = sign * Decimal(amount)
            if seq < start:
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
            self._next("STMT"), self.clock.now, Bic(BANK_BIC), Bic(BANK_BIC), account,
            Currency.USD, self.clock.today, opening, closing, tuple(entries),
        )  # fmt: skip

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
            )  # fmt: skip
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
    def approve_as_client(self, pay: Payment) -> None:
        """The scenario helpers' authorization: the client's own authorizer, with a second
        channel confirmation only where the mandate requires one."""
        needs_second = pay.amount > MANDATES[pay.client].checker_above
        self.verify_beneficiary(pay)
        self.authorize(pay, AUTHORIZER[pay.client], second_channel=needs_second)

    def authorized_send(self, pay: Payment) -> Pacs008:
        self.approve_as_client(pay)
        return self.send(pay)

    def settled_payment(self, client: str, amount: str, currency: str) -> Payment:
        pay = self.instruct_and_reserve(client, amount, currency)
        self.authorized_send(pay)
        self.street.reply(pay, "ACSC")
        return pay

    def unresolved_payment(self) -> Payment:
        pay = self.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
        self.authorized_send(pay)
        self.clock.advance_past_deadline(pay)
        return pay

    def sample_of_every_message_type(self) -> list[Message]:
        self.settled_payment("SIM-CLI-BRIGHTWELL", "100.00", "USD")  # so a camt.054 exists
        pay = self.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "250.00", "USD")
        pacs008 = self.authorized_send(pay)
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
            ),  # fmt: skip
            *self.camt054s("SIM-DDA-BRIGHTWELL-USD")[:1],
            self.camt053("SIM-DDA-BRIGHTWELL-USD"),
        ]

    def run_scenario(self, name: str) -> None:
        if name != "busy_day":
            raise ValueError(f"unknown scenario {name}")
        a = self.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "126400.00", "USD")
        b = self.instruct_and_reserve(
            "SIM-CLI-BRIGHTWELL", "248900.00", "USD", creditor=SECOND_SUPPLIER
        )
        c = self.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "41250.75", "USD")
        d = self.instruct_and_reserve("SIM-CLI-ANA", "1850.00", "USD")
        for pay in (a, b, c, d):
            self.authorized_send(pay)
        self.street.reply(a, "ACSC")
        self.street.reply(b, "RJCT", "AC04")
        self.street.reply(d, "ACSC")
        self.receive(self.street.return_funds(d, "AC03"))
        self.clock.advance_past_deadline(c)

    # ---- replay (test 18) ---------------------------------------------------------------------
    def replay_from_message_log(self) -> MessageLab:
        """Rebuild the day in a fresh lab from the recorded messages and actions only."""
        twin = MessageLab.fresh(self.seed)
        twin._counter = self._counter
        for event in self.store.events():
            if event.seq <= self.day_start_seq:
                continue
            if event.kind == "MESSAGE_IN":
                twin.receive(m.parse(event.payload["xml"]))
            elif event.kind == "MESSAGE_OUT":
                msg = m.parse(event.payload["xml"])
                if isinstance(msg, Pacs008):
                    twin._apply_send(msg)
                elif isinstance(msg, Camt056):
                    twin._apply_cancel_request(msg)
            elif event.kind in (
                "APPROVAL",
                "RELEASE_INTENT",
                "HALT",
                "RELEASE_DECISION",
                "MANDATE",
                "MANDATE_REVOKED",
                "AGENT_PAYMENT_GRANT",
                "AGENT_PAYMENT_VERIFIED",
                "AGENT_PAYMENT_REVOKED",
                BENEFICIARY_PROPOSED,
                BENEFICIARY_VERIFIED,
                BENEFICIARY_REVOKED,
                CALLBACK_PROPOSED,
                CALLBACK_CHANGED,
            ):
                # People's approvals and the engine's commits are recorded facts, copied as is.
                row = self.store.conn.execute(
                    "SELECT idempotency_key FROM events WHERE seq = ?", (event.seq,)
                ).fetchone()
                twin.store.append(str(row[0]), event.kind, event.payload)
            elif event.kind == "ACTION":
                payload = event.payload
                if payload["type"] == "reserved":
                    instruction = twin.instructions()[payload["e2e"]]
                    replaces = (
                        twin.payments().get(payload["replaces"]) if payload["replaces"] else None
                    )
                    twin._reserve(instruction, payload["client"], replaces)
                else:
                    twin._action(payload)
        return twin


def _serial(identifier: str) -> int:
    tail = identifier.rsplit("-", 1)[-1].rsplit(":", 1)[-1]
    return int(tail) if tail.isdigit() else 0
