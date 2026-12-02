"""Settlement cycles as data, one value-date function, atomic two-leg settlement (ADR-002).

T+0, T+1 and T+2 run through the same code: the cycle is a number in
``data/settlement_cycles.json`` with an effective date, so a market's move from
T+2 to T+1 is a dated data row, not a release. T+0 is simply cycle 0.

The value date is always a business day on every calendar involved. Anything the
calendars cannot answer (a date outside coverage, an unsourced calendar) raises
``ValueDateUnresolved``: the function fails closed, like the clock.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from permutatio.clock import Clock, LegStatus
from permutatio.errors import PermutatioError
from permutatio.ledger import DispositionEvidence, EventRecord, Ledger, Posting
from permutatio.refdata import DEFAULT_DATA_DIR

MAX_ROLL_DAYS = 15
"""A value date further than this from the trade date means the calendars are wrong."""


class ValueDateUnresolved(PermutatioError):
    """The calendars cannot say which day the money is good."""


class UnknownCycle(PermutatioError):
    """No settlement cycle is defined for this product and market on this date."""


@dataclass(frozen=True)
class Cycle:
    product: str
    market: str
    cycle_days: int
    calendars: tuple[str, ...]
    effective_from: date
    effective_to: date | None
    status: str
    source: str


class SettlementCycles:
    """Versioned settlement cycles, looked up by product, market and trade date."""

    def __init__(self, data_dir: Path = DEFAULT_DATA_DIR) -> None:
        doc: dict[str, Any] = json.loads(
            (data_dir / "settlement_cycles.json").read_text(encoding="utf-8")
        )
        self.version: str = doc["version"]
        self.cycles: tuple[Cycle, ...] = tuple(
            Cycle(
                product=c["product"],
                market=c["market"],
                cycle_days=int(c["cycle_days"]),
                calendars=tuple(c["calendars"]),
                effective_from=date.fromisoformat(c["effective_from"]),
                effective_to=date.fromisoformat(c["effective_to"]) if c["effective_to"] else None,
                status=c["status"],
                source=c["source"],
            )
            for c in doc["cycles"]
        )

    def cycle(self, product: str, market: str, trade_date: date) -> Cycle:
        matches = [
            c
            for c in self.cycles
            if c.product == product
            and c.market == market
            and c.effective_from <= trade_date
            and (c.effective_to is None or trade_date <= c.effective_to)
        ]
        if len(matches) != 1:
            raise UnknownCycle(
                f"{len(matches)} cycles for {product} {market} on {trade_date}; exactly one needed"
            )
        return matches[0]


def joint_business_day(clock: Clock, calendars: tuple[str, ...], day: date) -> bool:
    """True when ``day`` is open on every calendar; raises if any calendar cannot say."""
    for calendar_id in calendars:
        if calendar_id not in clock.calendars:
            raise ValueDateUnresolved(f"unknown calendar {calendar_id}")
        status, reason = clock.calendars[calendar_id].business_day(day)
        if status is LegStatus.NOT_REACHABLE:
            return False
        if status is not LegStatus.REACHABLE:
            raise ValueDateUnresolved(reason)
    return True


def value_date(clock: Clock, calendars: tuple[str, ...], trade_date: date, cycle_days: int) -> date:
    """The day the money is good: ``cycle_days`` joint business days after the trade date.

    For cycle 0 the trade date itself, or the next joint business day if the trade
    date is closed on any calendar. With no calendars (on-us), every day is open.
    """
    if cycle_days < 0:
        raise ValueError("a settlement cycle cannot be negative")
    day = trade_date
    counted = 0
    for _ in range(MAX_ROLL_DAYS + cycle_days):
        if counted == cycle_days and joint_business_day(clock, calendars, day):
            return day
        day += timedelta(days=1)
        if counted < cycle_days and joint_business_day(clock, calendars, day):
            counted += 1
            if counted == cycle_days:
                return day
    raise ValueDateUnresolved(f"no value date within {MAX_ROLL_DAYS} days of {trade_date}")


def value_date_for(
    clock: Clock, cycles: SettlementCycles, product: str, market: str, trade_date: date
) -> tuple[date, Cycle]:
    """Look up the cycle in force on the trade date and compute the value date."""
    cycle = cycles.cycle(product, market, trade_date)
    return value_date(clock, cycle.calendars, trade_date, cycle.cycle_days), cycle


@dataclass(frozen=True)
class SettlementLeg:
    """One side of a two-legged settlement: balanced lines within one entity."""

    name: str
    lines: tuple[Posting, ...]


def settle_atomically(
    ledger: Ledger,
    legs: tuple[SettlementLeg, ...],
    idempotency_key: str,
    memo: str,
    value_date_: date,
    disposition: DispositionEvidence | None = None,
) -> EventRecord:
    """Payment versus payment, or delivery versus payment: every leg or none (ADR-002 rule 4).

    All legs post as one ledger event. If any leg is invalid (unbalanced, a disabled
    entity, a pair of entities that may not post together) nothing posts at all.
    """
    if len(legs) < 2:
        raise ValueError("atomic settlement needs at least two legs")
    lines = [line for leg in legs for line in leg.lines]
    return ledger.post(
        lines,
        idempotency_key=idempotency_key,
        memo=f"{memo} [{' + '.join(leg.name for leg in legs)}]",
        disposition=disposition,
        value_date=value_date_,
    )
