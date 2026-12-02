"""Currencies and exact money amounts.

Every amount is a ``decimal.Decimal``. Floats are refused, because binary
floating point cannot represent most decimal amounts exactly.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from enum import StrEnum


class Currency(StrEnum):
    USD = "USD"
    EUR = "EUR"
    GBP = "GBP"
    JPY = "JPY"
    CHF = "CHF"


MINOR_UNITS: dict[Currency, int] = {
    Currency.USD: 2,
    Currency.EUR: 2,
    Currency.GBP: 2,
    Currency.JPY: 0,
    Currency.CHF: 2,
}

ENABLED_CURRENCIES: frozenset[Currency] = frozenset({Currency.USD, Currency.EUR, Currency.GBP})
"""JPY and CHF stay disabled until their law rows are verified (charter rule B15)."""


def quantum(currency: Currency) -> Decimal:
    return Decimal(1).scaleb(-MINOR_UNITS[currency])


@dataclass(frozen=True, slots=True)
class Money:
    amount: Decimal
    currency: Currency

    def __post_init__(self) -> None:
        if not isinstance(self.amount, Decimal):
            raise TypeError("Money.amount must be a Decimal, never a float or int")
        if not self.amount.is_finite():
            raise ValueError("Money.amount must be finite")
        if self.amount != self.amount.quantize(quantum(self.currency)):
            raise ValueError(f"{self.amount} has more decimal places than {self.currency} allows")

    def __add__(self, other: Money) -> Money:
        self._same_currency(other)
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: Money) -> Money:
        self._same_currency(other)
        return Money(self.amount - other.amount, self.currency)

    def __neg__(self) -> Money:
        return Money(-self.amount, self.currency)

    def _same_currency(self, other: Money) -> None:
        if other.currency != self.currency:
            raise ValueError(f"currency mismatch: {self.currency} and {other.currency}")

    @staticmethod
    def zero(currency: Currency) -> Money:
        return Money(Decimal(0).quantize(quantum(currency)), currency)


def round_against_release(value: Decimal, currency: Currency) -> Decimal:
    """Round a converted limit-check amount upward (charter rule B23).

    Rounding up makes the amount counted against a limit never smaller than the
    true value, so rounding can never be what lets a payment fit under a limit.
    """
    return value.quantize(quantum(currency), rounding=ROUND_CEILING)
