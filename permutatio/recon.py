"""Entry-level reconciliation with a published match rate (ORDER PERMUTATIO-12).

Amtrak reported near-100% reconciliation once real-time bank reporting fed its treasury
system. PERMUTATIO already reconciles balances (the message lab's statement against the
ledger, the nostros against the correspondent). This module reconciles entries: each
item the client's records expect against each line the bank reports, during the day from
debit and credit notifications (camt.054) and at the end of the day from the statement
(camt.053), which is validated against the ISO 20022 schema.

* **Matching, in order.** By reference first. A reference match with a different amount or
  value date is a break, never a match. Then, for items with no usable reference, a unique
  match on amount, direction and value date, recorded as matched without a reference so a
  person can see it was inferred.
* **Breaks are named and owned**: missing on the statement, missing in the records, amount,
  value date, duplicate. Each goes to the owner of the account's reconciliation. Nothing is
  posted, written off or forced to match.
* **The match rate is published** as matched items over all items on either side, with the
  share matched by reference shown apart.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum

from permutatio.messages.model import Bic, Camt053, StatementEntry
from permutatio.money import Currency

D = Decimal
BANK_BIC = "TALVUS30"


class BreakKind(StrEnum):
    MISSING_ON_STATEMENT = "MISSING_ON_STATEMENT"
    """The records expect it; the bank has not reported it."""
    MISSING_IN_RECORDS = "MISSING_IN_RECORDS"
    """The bank reported it; the records do not have it (a fee, an unexpected receipt)."""
    AMOUNT = "AMOUNT"
    VALUE_DATE = "VALUE_DATE"
    DUPLICATE = "DUPLICATE"


@dataclass(frozen=True)
class Item:
    """One expected or reported entry. Positive is a credit to the account."""

    ref: str
    amount: Decimal
    value_date: date
    what: str = ""


@dataclass(frozen=True)
class Match:
    expected: str
    reported: str
    how: str
    """REFERENCE, or AMOUNT_DATE where no usable reference existed."""


@dataclass(frozen=True)
class Break:
    kind: BreakKind
    ref: str
    detail: str
    owner: str


@dataclass(frozen=True)
class Reconciliation:
    account: str
    as_of: str
    channel: str
    matched: tuple[Match, ...]
    breaks: tuple[Break, ...]
    items: int
    pending: tuple[str, ...] = ()
    """Intraday only: expected items the bank has not reported yet. Not breaks until the
    end-of-day statement says they are missing."""

    @property
    def match_rate(self) -> Decimal:
        return (D(2 * len(self.matched)) / self.items).quantize(D("0.0001")) if self.items else D(1)

    @property
    def by_reference(self) -> Decimal:
        if not self.matched:
            return D(0)
        n = sum(1 for m in self.matched if m.how == "REFERENCE")
        return (D(n) / len(self.matched)).quantize(D("0.0001"))


def reconcile(
    account: str,
    expected: list[Item],
    reported: list[Item],
    owner: str,
    as_of: str,
    channel: str,
    final: bool = True,
) -> Reconciliation:
    """Match the records against the bank's lines. Pure: nothing is posted or changed.

    During the day (final False) an expected item the bank has not reported yet is pending,
    not a break, and the match rate is over what the bank has reported so far."""
    breaks: list[Break] = []
    seen: set[str] = set()
    lines: list[Item] = []
    for r in reported:
        if r.ref in seen:
            breaks.append(Break(BreakKind.DUPLICATE, r.ref, f"reported twice: {r.amount}", owner))
            continue
        seen.add(r.ref)
        lines.append(r)
    by_ref = {r.ref: r for r in lines}
    matched: list[Match] = []
    open_exp: list[Item] = []
    used: set[str] = set()
    for e in expected:
        hit = by_ref.get(e.ref)
        if hit is None:
            open_exp.append(e)
            continue
        r = hit
        used.add(r.ref)
        if r.amount != e.amount:
            breaks.append(
                Break(BreakKind.AMOUNT, e.ref, f"records {e.amount}, bank {r.amount}", owner)
            )
        elif r.value_date != e.value_date:
            breaks.append(
                Break(
                    BreakKind.VALUE_DATE,
                    e.ref,
                    f"records {e.value_date}, bank {r.value_date}",
                    owner,
                )
            )
        else:
            matched.append(Match(e.ref, r.ref, "REFERENCE"))
    rest = [r for r in lines if r.ref not in used]
    for e in list(open_exp):
        same = [r for r in rest if (r.amount, r.value_date) == (e.amount, e.value_date)]
        twins = [x for x in open_exp if (x.amount, x.value_date) == (e.amount, e.value_date)]
        if len(same) == 1 and len(twins) == 1:
            matched.append(Match(e.ref, same[0].ref, "AMOUNT_DATE"))
            rest.remove(same[0])
            open_exp.remove(e)
    if not final:
        return Reconciliation(
            account,
            as_of,
            channel,
            tuple(matched),
            tuple(
                breaks
                + [
                    Break(
                        BreakKind.MISSING_IN_RECORDS,
                        r.ref,
                        f"{r.what or 'reported'} {r.amount} on {r.value_date}",
                        owner,
                    )
                    for r in rest
                ]
            ),
            2 * len(reported),
            tuple(e.ref for e in open_exp),
        )
    for e in open_exp:
        breaks.append(
            Break(
                BreakKind.MISSING_ON_STATEMENT,
                e.ref,
                f"{e.what or 'expected'} {e.amount} on {e.value_date}",
                owner,
            )
        )
    for r in rest:
        breaks.append(
            Break(
                BreakKind.MISSING_IN_RECORDS,
                r.ref,
                f"{r.what or 'reported'} {r.amount} on {r.value_date}",
                owner,
            )
        )
    return Reconciliation(
        account, as_of, channel, tuple(matched), tuple(breaks), len(expected) + len(reported)
    )


def statement(
    account: str, day: date, opening: Decimal, lines: list[Item], msg_id: str = "SIM-STMT-0001"
) -> Camt053:
    """The end-of-day statement as an ISO 20022 camt.053 message."""
    entries = tuple(
        StatementEntry(r.ref, abs(r.amount), "CRDT" if r.amount > 0 else "DBIT", r.value_date)
        for r in lines
    )
    closing = opening + sum((e.signed_amount for e in entries), D(0))
    return Camt053(
        msg_id,
        datetime(day.year, day.month, day.day, 23, 0, tzinfo=UTC),
        Bic(BANK_BIC),
        Bic(BANK_BIC),
        account,
        Currency.USD,
        day,
        opening,
        closing,
        entries,
    )


@dataclass(frozen=True)
class Day:
    """A synthetic reconciliation day: what the records expect, what the bank reported by
    noon (camt.054 notifications) and by the end of the day (camt.053)."""

    account: str
    day: date
    expected: list[Item]
    noon: list[Item]
    eod: list[Item]


def synthetic_day(seed: int = 20270302, day: date = date(2027, 3, 2)) -> Day:
    """About 120 entries, with five planted breaks: a receipt keyed wrong in the records, a
    receipt the bank values a day later, a bank fee the records do not have, an expected
    receipt that has not arrived, and a duplicate notification."""
    rng = random.Random(seed)  # noqa: S311 - synthetic data, not security
    expected: list[Item] = []
    for i in range(70):
        amt = D(rng.randrange(5_000, 90_000)).quantize(D("0.01"))
        expected.append(Item(f"SIM-RCPT-{i:04d}", amt, day, "customer receipt"))
    for i in range(45):
        amt = -D(rng.randrange(10_000, 120_000)).quantize(D("0.01"))
        expected.append(Item(f"SIM-PAYT-{i:04d}", amt, day, "supplier payment"))
    for i in range(5):
        amt = D(rng.randrange(1_000, 9_000)).quantize(D("0.01"))
        expected.append(Item(f"SIM-NOREF-{i:02d}", amt, day, "card settlement, no reference"))
    eod = [
        Item(
            e.ref if not e.ref.startswith("SIM-NOREF") else f"SIM-BNK-{e.ref[-2:]}",
            e.amount,
            e.value_date,
            e.what,
        )
        for e in expected
    ]
    nxt = date.fromordinal(day.toordinal() + 1)
    eod[3] = Item(eod[3].ref, eod[3].amount + D("100.00"), day, "customer receipt")
    eod[10] = Item(eod[10].ref, eod[10].amount, nxt, "customer receipt")
    eod.pop(20)
    eod.append(Item("SIM-FEE-0001", D("-45.00"), day, "account maintenance fee"))
    noon = eod[: len(eod) // 2] + [eod[5]]
    return Day("SIM-DDA-ORVANE-US-USD", day, expected, noon, eod)


def run_day(d: Day, owner: str = "P-ORV-OPS") -> tuple[Reconciliation, Reconciliation]:
    """The noon view from notifications, then the end-of-day statement."""
    noon = reconcile(
        d.account, d.expected, d.noon, owner, f"{d.day} 12:00", "camt.054", final=False
    )
    eod = reconcile(d.account, d.expected, d.eod, owner, f"{d.day} end of day", "camt.053")
    return noon, eod
