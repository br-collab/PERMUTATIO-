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
        if r.ref and r.ref in seen:
            breaks.append(Break(BreakKind.DUPLICATE, r.ref, f"reported twice: {r.amount}", owner))
            continue
        seen.add(r.ref)
        lines.append(r)
    by_ref = {r.ref: r for r in lines}
    matched: list[Match] = []
    open_exp: list[Item] = []
    used: set[str] = set()
    expected_refs: set[str] = set()
    for e in expected:
        if e.ref and e.ref in expected_refs:
            breaks.append(Break(BreakKind.DUPLICATE, e.ref, f"expected twice: {e.amount}", owner))
            continue
        expected_refs.add(e.ref)
        hit = by_ref.get(e.ref) if e.ref else None
        if hit is None:
            open_exp.append(e)
            continue
        r = hit
        used.add(r.ref)
        if r.amount != e.amount:
            breaks.append(
                Break(BreakKind.AMOUNT, e.ref, f"records {e.amount}, statement {r.amount}", owner)
            )
        elif r.value_date != e.value_date:
            breaks.append(
                Break(
                    BreakKind.VALUE_DATE,
                    e.ref,
                    f"records {e.value_date}, statement {r.value_date}",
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
    account: str,
    day: date,
    opening: Decimal,
    lines: list[Item],
    msg_id: str = "SIM-STMT-0001",
    currency: str = "USD",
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
        Currency(currency),
        day,
        opening,
        closing,
        entries,
    )


@dataclass(frozen=True)
class Day:
    """A synthetic reconciliation day: what the records expect, what the statement source
    reported by noon (notifications) and by the end of the day (the statement)."""

    account: str
    day: date
    expected: list[Item]
    noon: list[Item]
    eod: list[Item]
    currency: str = "USD"
    planted: tuple[str, ...] = ()
    """The breaks planted in the synthetic day, so a test can prove each is found and that
    nothing else is reported."""


ALL_BREAKS = ("AMOUNT", "VALUE_DATE", "MISSING_ON_STATEMENT", "MISSING_IN_RECORDS", "DUPLICATE")


def synthetic_day(
    seed: int = 20270302,
    day: date = date(2027, 3, 2),
    account: str = "SIM-DDA-ORVANE-US-USD",
    currency: str = "USD",
    breaks: tuple[str, ...] = ALL_BREAKS,
    prefix: str = "SIM",
    receipts: int = 70,
    payments: int = 45,
    labels: tuple[str, str] = ("customer receipt", "supplier payment"),
) -> Day:
    """About 120 entries, with the named breaks planted: AMOUNT (a receipt keyed wrong),
    VALUE_DATE (a receipt the statement values a day later), MISSING_ON_STATEMENT (an
    expected receipt that has not arrived), MISSING_IN_RECORDS (a charge the records do not
    have), DUPLICATE (a notification sent twice during the day)."""
    unknown = set(breaks) - set(ALL_BREAKS)
    if unknown:
        raise ValueError(f"unknown break kinds {sorted(unknown)}")
    rng = random.Random(seed)  # noqa: S311 - synthetic data, not security
    expected: list[Item] = []
    for i in range(receipts):
        amt = D(rng.randrange(5_000, 90_000)).quantize(D("0.01"))
        expected.append(Item(f"{prefix}-RCPT-{i:04d}", amt, day, labels[0]))
    for i in range(payments):
        amt = -D(rng.randrange(10_000, 120_000)).quantize(D("0.01"))
        expected.append(Item(f"{prefix}-PAYT-{i:04d}", amt, day, labels[1]))
    for i in range(5):
        amt = D(rng.randrange(1_000, 9_000)).quantize(D("0.01"))
        expected.append(Item(f"{prefix}-NOREF-{i:02d}", amt, day, "card settlement, no reference"))
    eod = [
        Item(
            e.ref if "-NOREF-" not in e.ref else f"{prefix}-BNK-{e.ref[-2:]}",
            e.amount,
            e.value_date,
            e.what,
        )
        for e in expected
    ]
    nxt = date.fromordinal(day.toordinal() + 1)
    if "AMOUNT" in breaks:
        eod[3] = Item(eod[3].ref, eod[3].amount + D("100.00"), day, eod[3].what)
    if "VALUE_DATE" in breaks:
        eod[10] = Item(eod[10].ref, eod[10].amount, nxt, eod[10].what)
    if "MISSING_ON_STATEMENT" in breaks:
        eod.pop(20)
    if "MISSING_IN_RECORDS" in breaks:
        eod.append(Item(f"{prefix}-FEE-0001", D("-45.00"), day, "account charge"))
    noon = eod[: len(eod) // 2] + ([eod[5]] if "DUPLICATE" in breaks else [])
    return Day(account, day, expected, noon, eod, currency, tuple(breaks))


def run_day(d: Day, owner: str = "P-ORV-OPS") -> tuple[Reconciliation, Reconciliation]:
    """The noon view from notifications, then the end-of-day statement."""
    noon = reconcile(
        d.account, d.expected, d.noon, owner, f"{d.day} 12:00", "camt.054", final=False
    )
    eod = reconcile(d.account, d.expected, d.eod, owner, f"{d.day} end of day", "camt.053")
    return noon, eod


# ---- every account, not only Orvane's dollar account (ORDER PERMUTATIO-13) -------------------


@dataclass(frozen=True)
class ReconAccount:
    """One account that is reconciled, by whom, and against which external record."""

    account: str
    currency: str
    holder: str
    side: str
    """CLIENT: the client's records against Talvane's statement. BANK: Talvane's own books
    against an outside record (a central bank or a correspondent)."""
    against: str
    owner: str
    breaks: tuple[str, ...]
    """The synthetic day's planted breaks (none is a clean day)."""
    prefix: str


ACCOUNTS: tuple[ReconAccount, ...] = (
    ReconAccount(
        "SIM-DDA-ORVANE-US-USD",
        "USD",
        "Orvane Industries US",
        "CLIENT",
        "Talvane's statement (camt.053) and notifications (camt.054)",
        "P-ORV-OPS",
        ALL_BREAKS,
        "SIM",
    ),
    ReconAccount(
        "SIM-DDA-ORVANE-UK-GBP",
        "GBP",
        "Orvane Industries UK",
        "CLIENT",
        "Talvane's statement (camt.053) and notifications (camt.054)",
        "P-ORV-OPS",
        (),
        "SIM-OUK",
    ),
    ReconAccount(
        "SIM-DDA-ORVANE-DE-EUR",
        "EUR",
        "Orvane Industries DE",
        "CLIENT",
        "Talvane's statement (camt.053) and notifications (camt.054)",
        "P-ORV-OPS",
        ("VALUE_DATE",),
        "SIM-ODE",
    ),
    ReconAccount(
        "SIM-DDA-BRIGHTWELL-USD",
        "USD",
        "Brightwell Tools",
        "CLIENT",
        "Talvane's statement (camt.053) and notifications (camt.054)",
        "P-BW-AP",
        ("AMOUNT", "MISSING_IN_RECORDS"),
        "SIM-BWT",
    ),
    ReconAccount(
        "SIM-DDA-QUILLFERN-USD",
        "USD",
        "Quillfern Capital",
        "CLIENT",
        "Talvane's statement (camt.053) and notifications (camt.054)",
        "P-QF-OFFICER",
        ("DUPLICATE",),
        "SIM-QFC",
    ),
    ReconAccount(
        "SIM-CB-NA-USD",
        "USD",
        "Talvane Bank NA",
        "BANK",
        "the central bank's account statement (simulated, in camt.053 form)",
        "P-ALICE",
        ("MISSING_ON_STATEMENT",),
        "SIM-CBNA",
    ),
    ReconAccount(
        "SIM-CB-EU-EUR",
        "EUR",
        "Talvane Bank EU",
        "BANK",
        "the central bank's account statement (simulated, in camt.053 form)",
        "P-ALICE",
        (),
        "SIM-CBEU",
    ),
    ReconAccount(
        "SIM-CB-UK-GBP",
        "GBP",
        "Talvane Bank UK",
        "BANK",
        "the central bank's account statement (simulated, in camt.053 form)",
        "P-ALICE",
        (),
        "SIM-CBUK",
    ),
    ReconAccount(
        "SIM-NOS-EUR",
        "EUR",
        "Talvane Bank NA, euro nostro",
        "BANK",
        "the correspondent's statement (camt.053)",
        "P-ALICE",
        ("AMOUNT", "MISSING_IN_RECORDS"),
        "SIM-NOS",
    ),
)


@dataclass(frozen=True)
class AccountRecon:
    account: ReconAccount
    day: Day
    noon: Reconciliation
    eod: Reconciliation
    schema_valid: bool


def reconcile_all(day: date = date(2027, 3, 2)) -> tuple[AccountRecon, ...]:
    """Every account in ``ACCOUNTS`` reconciled for the day, each against its own outside
    record and owned by its own person. The end-of-day statement is schema-checked."""
    from permutatio.messages.schema import schema_errors

    out = []
    for n, a in enumerate(ACCOUNTS):
        bank = a.side == "BANK"
        d = synthetic_day(
            seed=20270302 + n * 101,
            day=day,
            account=a.account,
            currency=a.currency,
            breaks=a.breaks,
            prefix=a.prefix,
            receipts=70 if n == 0 else 40 + 7 * n,
            payments=45 if n == 0 else 30 + 3 * n,
            labels=("incoming payment", "outgoing payment")
            if bank
            else ("customer receipt", "supplier payment"),
        )
        noon, eod = run_day(d, a.owner)
        stmt = statement(
            d.account, d.day, D("5000000.00"), d.eod, f"SIM-STMT-{n + 1:04d}", a.currency
        )
        out.append(AccountRecon(a, d, noon, eod, not schema_errors(stmt.render())))
    return tuple(out)


def overall_rate(results: tuple[AccountRecon, ...]) -> Decimal:
    """Matched items over all items, end of day, across every account."""
    items = sum(r.eod.items for r in results)
    matched = sum(2 * len(r.eod.matched) for r in results)
    return (D(matched) / items).quantize(D("0.0001")) if items else D(1)
