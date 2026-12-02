"""Shared fixtures: a fresh store, the reference data, and funded synthetic accounts."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from permutatio.ledger import Account, AccountType, EventStore, Ledger, PositionState, Posting
from permutatio.money import Currency, Money
from permutatio.refdata import ReferenceData, load_reference_data
from permutatio.reservations import (
    Authority,
    RateQuote,
    ReservationEngine,
    ReservationRequest,
)

NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)  # a Wednesday, open on every calendar


@pytest.fixture
def refdata() -> ReferenceData:
    return load_reference_data()


@pytest.fixture
def db_path(tmp_path: Path) -> str:
    return str(tmp_path / "permutatio.sqlite")


@pytest.fixture
def store(db_path: str) -> EventStore:
    return EventStore(db_path)


@pytest.fixture
def ledger(store: EventStore, refdata: ReferenceData) -> Ledger:
    led = Ledger(store, refdata)
    accounts = [
        Account(
            "SIM-CB-NA-USD", "TB-NA", AccountType.CENTRAL_BANK_SETTLEMENT, Currency.USD, "TB-NA"
        ),
        Account(
            "SIM-CB-EU-EUR", "TB-EU", AccountType.CENTRAL_BANK_SETTLEMENT, Currency.EUR, "TB-EU"
        ),
        Account("SIM-IGN-EU-USD", "TB-NA", AccountType.INTRAGROUP_NOSTRO, Currency.USD, "TB-EU"),
        Account("SIM-IGV-EU-EUR", "TB-EU", AccountType.INTRAGROUP_NOSTRO, Currency.EUR, "TB-NA"),
        Account("SIM-DDA-ANA-USD", "TB-NA", AccountType.CLIENT_DDA, Currency.USD, "SIM-CLI-ANA"),
        Account(
            "SIM-DDA-BRIGHTWELL-USD",
            "TB-NA",
            AccountType.CLIENT_DDA,
            Currency.USD,
            "SIM-CLI-BRIGHTWELL",
        ),
        Account(
            "SIM-DDA-ORVANE-US-USD",
            "TB-NA",
            AccountType.CLIENT_DDA,
            Currency.USD,
            "SIM-CLI-ORVANE-US",
        ),
        Account(
            "SIM-DDA-ORVANE-DE-EUR",
            "TB-EU",
            AccountType.CLIENT_DDA,
            Currency.EUR,
            "SIM-CLI-ORVANE-DE",
        ),
        Account(
            "SIM-DDA-QUILLFERN-USD",
            "TB-NA",
            AccountType.CLIENT_DDA,
            Currency.USD,
            "SIM-CLI-QUILLFERN",
        ),
        Account("SIM-BLK-NA-USD", "TB-NA", AccountType.BLOCKED_PROPERTY, Currency.USD, "TB-NA"),
        Account("SIM-SUS-NA-USD", "TB-NA", AccountType.SUSPENSE, Currency.USD, "TB-NA"),
    ]
    for acct in accounts:
        led.open_account(acct, idempotency_key=f"open:{acct.id}")
    fund(led, "SIM-DDA-ANA-USD", "SIM-CB-NA-USD", Decimal("200000.00"))
    fund(led, "SIM-DDA-BRIGHTWELL-USD", "SIM-CB-NA-USD", Decimal("5000000.00"))
    fund(led, "SIM-DDA-ORVANE-US-USD", "SIM-CB-NA-USD", Decimal("100000000.00"))
    fund(led, "SIM-DDA-ORVANE-DE-EUR", "SIM-CB-EU-EUR", Decimal("100000000.00"))
    fund(led, "SIM-DDA-QUILLFERN-USD", "SIM-CB-NA-USD", Decimal("900000000.00"))
    return led


def fund(led: Ledger, dda: str, cb: str, amount: Decimal) -> None:
    """Credit a client deposit against the entity's central bank settlement account."""
    led.post(
        [
            Posting(cb, PositionState.SETTLED_CASH, amount),
            Posting(dda, PositionState.SETTLED_CASH, -amount),
        ],
        idempotency_key=f"fund:{dda}",
        memo="synthetic opening deposit",
    )


@pytest.fixture
def engine(store: EventStore, ledger: Ledger, refdata: ReferenceData) -> ReservationEngine:
    return ReservationEngine(store, ledger, refdata)


def usd_rate(at: datetime = NOW) -> RateQuote:
    return RateQuote(Currency.USD, Decimal("1"), at, "SYNTHETIC-REF")


def eur_rate(at: datetime = NOW, usd_per_eur: str = "1.0800") -> RateQuote:
    return RateQuote(Currency.EUR, Decimal(usd_per_eur), at, "SYNTHETIC-REF")


RequestFactory = Callable[..., ReservationRequest]


@pytest.fixture
def make_request() -> RequestFactory:
    def _make(
        key: str,
        client: str,
        account: str,
        amount: str,
        currency: Currency = Currency.USD,
        beneficiary: str = "SIM-BEN-1",
        obligation: str | None = None,
        debtor: str | None = None,
        creditor: str = "SIM-CRED-1",
        authority: Authority = Authority.STANDING,
        **extra: object,
    ) -> ReservationRequest:
        payment_id = str(extra.pop("payment_id", f"PAY-{key}"))
        return ReservationRequest(
            request_key=key,
            payment_id=payment_id,
            obligation_id=obligation or f"OBL-{key}",
            client_id=client,
            debit_account_id=account,
            beneficiary_id=beneficiary,
            underlying_debtor=debtor or client,
            underlying_creditor=creditor,
            amount=Money(Decimal(amount), currency),
            authority=authority,
            **extra,  # type: ignore[arg-type]
        )

    return _make
