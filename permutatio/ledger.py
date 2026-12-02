"""The ledger: double entry, separate books per legal entity, append-only events.

Charter rules B4 (position states), B17 (isolation by entity), B18 (event
history) and B29 (blocked property).

Design:

* Every change is an event in an append-only table. Database triggers refuse
  UPDATE and DELETE, so history cannot be edited, only reversed by new events.
* Posting lines are stored with their event and never changed. Balances are
  computed from those lines; no balance is stored as a second truth.
* Every posting set must balance within each legal entity and currency.
  A posting set may touch more than one entity only for a permitted pair.
* Every command carries an idempotency key. Repeating a key returns the
  original event and posts nothing.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from permutatio import SIMULATOR_MARKER
from permutatio.errors import (
    BlockedPropertyViolation,
    DisabledProduct,
    IdempotencyKeyReused,
    InterEntityNotPermitted,
    UnbalancedPosting,
    UnknownAccount,
)
from permutatio.money import Currency, quantum
from permutatio.refdata import ReferenceData


class AccountType(StrEnum):
    CLIENT_DDA = "CLIENT_DDA"
    TOKENIZED_DEPOSIT = "TOKENIZED_DEPOSIT"
    VOSTRO = "VOSTRO"
    NOSTRO = "NOSTRO"
    INTRAGROUP_NOSTRO = "INTRAGROUP_NOSTRO"
    CENTRAL_BANK_SETTLEMENT = "CENTRAL_BANK_SETTLEMENT"
    FUND_SHARES = "FUND_SHARES"
    INTRADAY_FACILITY = "INTRADAY_FACILITY"
    SUSPENSE = "SUSPENSE"
    BLOCKED_PROPERTY = "BLOCKED_PROPERTY"


CREDIT_NORMAL: frozenset[AccountType] = frozenset(
    {
        AccountType.CLIENT_DDA,
        AccountType.TOKENIZED_DEPOSIT,
        AccountType.VOSTRO,
        AccountType.BLOCKED_PROPERTY,
    }
)
"""Liabilities of the bank: a positive client balance is a credit."""


class PositionState(StrEnum):
    SETTLED_CASH = "SETTLED_CASH"
    RESERVED = "RESERVED"
    IN_FLIGHT = "IN_FLIGHT"
    UNRESOLVED = "UNRESOLVED"
    TOKEN_TRANSFER = "TOKEN_TRANSFER"
    REDEMPTION_PENDING = "REDEMPTION_PENDING"
    REDEMPTION_RECEIVABLE = "REDEMPTION_RECEIVABLE"
    BLOCKED = "BLOCKED"


AVAILABLE_STATES: frozenset[PositionState] = frozenset({PositionState.SETTLED_CASH})
"""Only settled cash counts as available (rule B4). Tokens moving, redemption
requests and redemption receivables are never cash."""


@dataclass(frozen=True)
class Account:
    id: str
    entity: str
    type: AccountType
    currency: Currency
    owner: str


@dataclass(frozen=True)
class Posting:
    """One line. Positive amount is a debit, negative is a credit."""

    account_id: str
    state: PositionState
    amount: Decimal


@dataclass(frozen=True)
class DispositionEvidence:
    """Authorized disposition of blocked property (rule B29): two different people."""

    case_id: str
    authorized_by: str
    approved_by: str


@dataclass(frozen=True)
class EventRecord:
    seq: int
    kind: str
    payload: dict[str, Any]
    replayed: bool


_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    idempotency_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    marker TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS posting_lines (
    event_seq INTEGER NOT NULL REFERENCES events(seq),
    account_id TEXT NOT NULL,
    entity TEXT NOT NULL,
    currency TEXT NOT NULL,
    state TEXT NOT NULL,
    amount TEXT NOT NULL,
    value_date TEXT
);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS lines_no_update BEFORE UPDATE ON posting_lines
BEGIN SELECT RAISE(ABORT, 'posting lines are append-only'); END;
CREATE TRIGGER IF NOT EXISTS lines_no_delete BEFORE DELETE ON posting_lines
BEGIN SELECT RAISE(ABORT, 'posting lines are append-only'); END;
"""


class EventStore:
    """Append-only event store on SQLite, with idempotency and atomic transactions."""

    def __init__(self, path: str = ":memory:") -> None:
        self.path = path
        self.conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=30)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(_SCHEMA)
        self._depth = 0
        self.fault_hook: Callable[[str], None] | None = None
        """Test hook: called at named points inside a transaction to simulate a crash."""

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """One atomic unit. Nested calls join the outer transaction."""
        if self._depth == 0:
            self.conn.execute("BEGIN IMMEDIATE")
        self._depth += 1
        try:
            yield self.conn
        except BaseException:
            self._depth -= 1
            if self._depth == 0:
                self.conn.execute("ROLLBACK")
            raise
        else:
            self._depth -= 1
            if self._depth == 0:
                self.conn.execute("COMMIT")

    def fault(self, point: str) -> None:
        if self.fault_hook is not None:
            self.fault_hook(point)

    def find(self, idempotency_key: str) -> EventRecord | None:
        row = self.conn.execute(
            "SELECT seq, kind, payload FROM events WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if row is None:
            return None
        return EventRecord(int(row[0]), str(row[1]), json.loads(row[2]), replayed=True)

    def append(self, idempotency_key: str, kind: str, payload: dict[str, Any]) -> EventRecord:
        existing = self.find(idempotency_key)
        if existing is not None:
            return existing
        cursor = self.conn.execute(
            "INSERT INTO events (idempotency_key, kind, payload, recorded_at, marker) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                idempotency_key,
                kind,
                json.dumps(payload, sort_keys=True, default=str),
                datetime.now(UTC).isoformat(),
                SIMULATOR_MARKER,
            ),
        )
        seq = cursor.lastrowid
        assert seq is not None
        return EventRecord(seq, kind, payload, replayed=False)

    def events(self, kind: str | None = None) -> list[EventRecord]:
        query = "SELECT seq, kind, payload FROM events"
        params: tuple[Any, ...] = ()
        if kind is not None:
            query += " WHERE kind = ?"
            params = (kind,)
        query += " ORDER BY seq"
        return [
            EventRecord(int(r[0]), str(r[1]), json.loads(r[2]), replayed=False)
            for r in self.conn.execute(query, params).fetchall()
        ]


class Ledger:
    """Double-entry books for every legal entity, on one event store."""

    def __init__(self, store: EventStore, refdata: ReferenceData) -> None:
        self.store = store
        self.refdata = refdata

    # ---- accounts -------------------------------------------------------
    def open_account(self, account: Account, idempotency_key: str) -> EventRecord:
        if not self.refdata.entity_enabled(account.entity):
            raise DisabledProduct(f"entity {account.entity} is disabled (rule B15)")
        entity = self.refdata.entities[account.entity]
        if account.currency.value not in entity["currencies"] and account.type not in (
            AccountType.FUND_SHARES,
        ):
            raise DisabledProduct(
                f"{account.entity} does not hold {account.currency} accounts (rule B28)"
            )
        with self.store.transaction():
            return self.store.append(
                idempotency_key,
                "ACCOUNT_OPENED",
                {
                    "id": account.id,
                    "entity": account.entity,
                    "type": account.type.value,
                    "currency": account.currency.value,
                    "owner": account.owner,
                },
            )

    def account(self, account_id: str) -> Account:
        for event in self.store.events("ACCOUNT_OPENED"):
            p = event.payload
            if p["id"] == account_id:
                return Account(
                    p["id"],
                    p["entity"],
                    AccountType(p["type"]),
                    Currency(p["currency"]),
                    p["owner"],
                )
        raise UnknownAccount(account_id)

    # ---- postings -------------------------------------------------------
    def post(
        self,
        postings: list[Posting],
        idempotency_key: str,
        memo: str,
        disposition: DispositionEvidence | None = None,
        value_date: date | None = None,
    ) -> EventRecord:
        """Post a balanced set of lines atomically, or refuse and post nothing.

        ``value_date`` is when the money is good (ADR-002). ``None`` means the lines
        take effect when booked. Booking time is always the event's own record time.
        """
        with self.store.transaction():
            existing = self.store.find(idempotency_key)
            if existing is not None:
                same_lines = existing.payload.get("lines") == [
                    {"account_id": p.account_id, "state": p.state.value, "amount": str(p.amount)}
                    for p in postings
                ]
                same_date = existing.payload.get("value_date") == (
                    None if value_date is None else value_date.isoformat()
                )
                if existing.kind != "POSTING" or not (same_lines and same_date):
                    raise IdempotencyKeyReused(
                        f"key {idempotency_key} was already used for different postings"
                    )
                return existing
            accounts = {p.account_id: self.account(p.account_id) for p in postings}
            self._validate(postings, accounts, disposition)
            event = self.store.append(
                idempotency_key,
                "POSTING",
                {
                    "memo": memo,
                    "value_date": None if value_date is None else value_date.isoformat(),
                    "lines": [
                        {
                            "account_id": p.account_id,
                            "state": p.state.value,
                            "amount": str(p.amount),
                        }
                        for p in postings
                    ],
                    "disposition": None
                    if disposition is None
                    else {
                        "case_id": disposition.case_id,
                        "authorized_by": disposition.authorized_by,
                        "approved_by": disposition.approved_by,
                    },
                },
            )
            for index, p in enumerate(postings):
                if index == 1:
                    self.store.fault("ledger.post.mid_lines")
                acct = accounts[p.account_id]
                self.store.conn.execute(
                    "INSERT INTO posting_lines"
                    " (event_seq, account_id, entity, currency, state, amount, value_date)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        event.seq,
                        acct.id,
                        acct.entity,
                        acct.currency.value,
                        p.state.value,
                        str(p.amount),
                        None if value_date is None else value_date.isoformat(),
                    ),
                )
            return event

    def _validate(
        self,
        postings: list[Posting],
        accounts: dict[str, Account],
        disposition: DispositionEvidence | None,
    ) -> None:
        if len(postings) < 2:
            raise UnbalancedPosting("a posting set needs at least two lines")
        totals: dict[tuple[str, Currency], Decimal] = {}
        for p in postings:
            if not isinstance(p.amount, Decimal):
                raise TypeError("posting amounts must be Decimal")
            acct = accounts[p.account_id]
            if p.amount != p.amount.quantize(quantum(acct.currency)):
                raise UnbalancedPosting(f"{p.amount} has too many decimals for {acct.currency}")
            key = (acct.entity, acct.currency)
            totals[key] = totals.get(key, Decimal(0)) + p.amount
        for (entity, currency), total in totals.items():
            if total != 0:
                raise UnbalancedPosting(
                    f"lines for {entity} in {currency} sum to {total}, not zero (rule B17)"
                )
        entities = sorted({acct.entity for acct in accounts.values()})
        for i, a in enumerate(entities):
            for b in entities[i + 1 :]:
                if not self.refdata.inter_entity_permitted(a, b):
                    raise InterEntityNotPermitted(
                        f"{a} and {b} are not a permitted pair (rule B17)"
                    )
        reduces_blocked = any(
            (
                accounts[p.account_id].type is AccountType.BLOCKED_PROPERTY
                or p.state is PositionState.BLOCKED
            )
            and self._reduces(accounts[p.account_id], p.amount)
            for p in postings
        )
        if reduces_blocked and (
            disposition is None or disposition.authorized_by == disposition.approved_by
        ):
            raise BlockedPropertyViolation(
                "blocked property can leave its state only with authorized disposition evidence "
                "from two different people (rule B29)"
            )

    @staticmethod
    def _reduces(account: Account, amount: Decimal) -> bool:
        """True when the line lowers the account's normal-side balance."""
        if account.type in CREDIT_NORMAL:
            return amount > 0
        return amount < 0

    # ---- balances -------------------------------------------------------
    def balance(self, account_id: str, state: PositionState, as_of: date | None = None) -> Decimal:
        """Balance on the account's normal side, derived from posting lines.

        Without ``as_of`` every line counts, whatever its value date (the booked view).
        With ``as_of`` only undated lines and lines valued on or before that date count.
        """
        acct = self.account(account_id)
        query = "SELECT amount FROM posting_lines WHERE account_id = ? AND state = ?"
        params: tuple[str, ...] = (account_id, state.value)
        if as_of is not None:
            query += " AND (value_date IS NULL OR value_date <= ?)"
            params = (*params, as_of.isoformat())
        rows = self.store.conn.execute(query, params).fetchall()
        total = sum((Decimal(r[0]) for r in rows), Decimal(0))
        return -total if acct.type in CREDIT_NORMAL else total

    def available(self, account_id: str, as_of: date | None = None) -> Decimal:
        """Spendable balance: settled cash only (rule B4).

        Cash arriving with a value date after ``as_of`` is never available (ADR-002).
        Cash leaving is unavailable from the moment it is committed, whatever its value
        date, in both views (review CTRL-1, F03: one spendable-cash rule everywhere).
        """
        if as_of is None:
            rows = self.store.conn.execute(
                "SELECT amount FROM posting_lines WHERE account_id = ? AND state = ?"
                " AND value_date IS NULL",
                (account_id, PositionState.SETTLED_CASH.value),
            ).fetchall()
            total = sum((Decimal(r[0]) for r in rows), Decimal(0))
            acct = self.account(account_id)
            undated = -total if acct.type in CREDIT_NORMAL else total
            dated_out = self._dated_outflows(account_id)
            return undated + dated_out
        matured = sum((self.balance(account_id, s, as_of) for s in AVAILABLE_STATES), Decimal(0))
        return matured + self._dated_outflows(account_id, after=as_of)

    def _dated_outflows(self, account_id: str, after: date | None = None) -> Decimal:
        """Dated lines that reduce settled cash count at once, whatever their date.

        Money leaving is unavailable from the moment it is committed; money arriving
        becomes available only on its value date. This asymmetry is deliberate: it
        fails closed in both directions.
        """
        acct = self.account(account_id)
        query = (
            "SELECT amount FROM posting_lines WHERE account_id = ? AND state = ?"
            " AND value_date IS NOT NULL"
        )
        params: tuple[str, ...] = (account_id, PositionState.SETTLED_CASH.value)
        if after is not None:
            query += " AND value_date > ?"
            params = (*params, after.isoformat())
        rows = self.store.conn.execute(query, params).fetchall()
        total = Decimal(0)
        for (raw,) in rows:
            amount = Decimal(raw)
            normal = -amount if acct.type in CREDIT_NORMAL else amount
            if normal < 0:
                total += normal
        return total

    def cash_ladder(self, account_id: str, dates: list[date]) -> dict[date, Decimal]:
        """Projected settled cash on each value date (ADR-002 rule 3)."""
        return {d: self.balance(account_id, PositionState.SETTLED_CASH, d) for d in dates}

    def entity_trial_balance(self, entity: str, currency: Currency) -> Decimal:
        rows = self.store.conn.execute(
            "SELECT amount FROM posting_lines WHERE entity = ? AND currency = ?",
            (entity, currency.value),
        ).fetchall()
        return sum((Decimal(r[0]) for r in rows), Decimal(0))
