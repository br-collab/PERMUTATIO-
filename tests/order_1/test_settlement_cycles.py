"""ADR-002, folded into ORDER PERMUTATIO-1 v0.3 (decision V2): settlement-cycle agnostic.

T+0 ready, T+2 compliant: the cycle is data, the value date is one function, every
posting carries a value date, and two-legged settlement is all or nothing.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from permutatio.clock import Clock
from permutatio.errors import UnbalancedPosting
from permutatio.ledger import Ledger, PositionState, Posting
from permutatio.settlement import (
    SettlementCycles,
    SettlementLeg,
    ValueDateUnresolved,
    joint_business_day,
    settle_atomically,
    value_date,
    value_date_for,
)

D = Decimal
CLOCK = Clock()
CYCLES = SettlementCycles()


# ADR-002 test 1 --------------------------------------------------------------------------
def test_v1_value_date_skips_a_holiday_in_either_currency() -> None:
    # Good Friday and Easter Monday 2027 close TARGET but not the Federal Reserve.
    vd, cycle = value_date_for(CLOCK, CYCLES, "FX_SPOT", "EUR/USD", date(2027, 3, 24))
    assert cycle.cycle_days == 2
    assert vd == date(2027, 3, 30)
    # Memorial Day 2027 closes the Federal Reserve but not TARGET.
    vd, _ = value_date_for(CLOCK, CYCLES, "FX_SPOT", "EUR/USD", date(2027, 5, 27))
    assert vd == date(2027, 6, 1)


# ADR-002 test 2 --------------------------------------------------------------------------
def test_v2_eu_and_uk_move_to_t_plus_1_on_11_october_2027_by_data_alone() -> None:
    before, c_before = value_date_for(CLOCK, CYCLES, "SECURITIES", "EU", date(2027, 10, 8))
    after, c_after = value_date_for(CLOCK, CYCLES, "SECURITIES", "EU", date(2027, 10, 11))
    assert (c_before.cycle_days, c_after.cycle_days) == (2, 1)
    assert before == date(2027, 10, 12)
    assert after == date(2027, 10, 12)
    assert c_after.status == "SOURCED" and c_after.source.startswith("https://")
    _, uk = value_date_for(CLOCK, CYCLES, "SECURITIES", "UK", date(2027, 10, 11))
    assert uk.cycle_days == 1


# ADR-002 test 3 --------------------------------------------------------------------------
CALENDAR_SETS = [
    ("USD_FED",),
    ("EUR_TARGET",),
    ("USD_FED", "EUR_TARGET"),
    ("USD_FED", "GBP_UK"),
    (),
]


@settings(max_examples=1000, deadline=None)
@given(
    offset=st.integers(min_value=0, max_value=330),
    cycle=st.integers(min_value=0, max_value=3),
    calendars=st.sampled_from(CALENDAR_SETS),
)
def test_v3_every_cycle_lands_on_a_joint_business_day(
    offset: int, cycle: int, calendars: tuple[str, ...]
) -> None:
    trade = date(2027, 1, 4) + timedelta(days=offset)
    vd = value_date(CLOCK, calendars, trade, cycle)
    assert vd >= trade
    assert joint_business_day(CLOCK, calendars, vd)
    open_days_after = sum(
        1
        for n in range(1, (vd - trade).days + 1)
        if joint_business_day(CLOCK, calendars, trade + timedelta(days=n))
    )
    assert open_days_after == cycle or (cycle == 0 and open_days_after == 1)


def test_v3b_t0_is_the_same_path_and_on_us_never_waits() -> None:
    saturday = date(2027, 3, 6)
    vd, cycle = value_date_for(CLOCK, CYCLES, "ON_US_TOKEN", "ANY", saturday)
    assert (cycle.cycle_days, vd) == (0, saturday)
    assert value_date(CLOCK, ("USD_FED",), saturday, 0) == date(2027, 3, 8)


def test_v3c_unknown_dates_fail_closed() -> None:
    with pytest.raises(ValueDateUnresolved):
        value_date(CLOCK, ("USD_FED",), date(2028, 6, 1), 2)
    with pytest.raises(ValueDateUnresolved):
        value_date(CLOCK, ("JPY_JP",), date(2027, 3, 3), 2)


# ADR-002 test 4 --------------------------------------------------------------------------
def _pvp_legs(eur_side_amount: Decimal) -> tuple[SettlementLeg, SettlementLeg]:
    usd = SettlementLeg(
        "USD leg at TB-NA",
        (
            Posting("SIM-DDA-ORVANE-US-USD", PositionState.SETTLED_CASH, D("108000.00")),
            Posting("SIM-IGN-EU-USD", PositionState.SETTLED_CASH, D("-108000.00")),
        ),
    )
    eur = SettlementLeg(
        "EUR leg at TB-EU",
        (
            Posting("SIM-IGV-EU-EUR", PositionState.SETTLED_CASH, D("100000.00")),
            Posting("SIM-DDA-ORVANE-DE-EUR", PositionState.SETTLED_CASH, -eur_side_amount),
        ),
    )
    return usd, eur


def test_v4_pvp_settles_both_legs_or_neither(ledger: Ledger) -> None:
    before = len(ledger.store.events("POSTING"))
    us_before = ledger.available("SIM-DDA-ORVANE-US-USD")
    with pytest.raises(UnbalancedPosting):
        settle_atomically(
            ledger, _pvp_legs(D("99999.99")), "pvp-bad", "EUR/USD spot", date(2027, 3, 5)
        )
    assert len(ledger.store.events("POSTING")) == before
    assert ledger.available("SIM-DDA-ORVANE-US-USD") == us_before
    settle_atomically(ledger, _pvp_legs(D("100000.00")), "pvp-ok", "EUR/USD spot", date(2027, 3, 5))
    assert len(ledger.store.events("POSTING")) == before + 1
    assert ledger.entity_trial_balance("TB-NA", ledger.account("SIM-CB-NA-USD").currency) == 0


# ADR-002 test 5 --------------------------------------------------------------------------
def test_v5_cash_with_a_future_value_date_is_not_available_today(ledger: Ledger) -> None:
    today, spot = date(2027, 3, 3), date(2027, 3, 5)
    dda = "SIM-DDA-BRIGHTWELL-USD"
    start = ledger.available(dda, as_of=today)
    ledger.post(
        [
            Posting("SIM-CB-NA-USD", PositionState.SETTLED_CASH, D("75000.00")),
            Posting(dda, PositionState.SETTLED_CASH, D("-75000.00")),
        ],
        "incoming-spot",
        "incoming FX proceeds, value spot",
        value_date=spot,
    )
    assert ledger.available(dda, as_of=today) == start
    assert ledger.available(dda) == ledger.available(dda, as_of=date(2027, 3, 2))
    assert ledger.available(dda, as_of=spot) == start + D("75000.00")


# ADR-002 test 6 --------------------------------------------------------------------------
def test_v6_cash_ladder_is_settled_cash_plus_dated_postings(ledger: Ledger) -> None:
    dda = "SIM-DDA-BRIGHTWELL-USD"
    days = [date(2027, 3, 3), date(2027, 3, 4), date(2027, 3, 5)]
    base = ledger.balance(dda, PositionState.SETTLED_CASH, days[0])
    for n, (amount, vd) in enumerate([(D("10.00"), days[1]), (D("-4.00"), days[2])]):
        ledger.post(
            [
                Posting("SIM-CB-NA-USD", PositionState.SETTLED_CASH, amount),
                Posting(dda, PositionState.SETTLED_CASH, -amount),
            ],
            f"ladder-{n}",
            "dated flow",
            value_date=vd,
        )
    ladder = ledger.cash_ladder(dda, days)
    assert ladder == {days[0]: base, days[1]: base + D("10.00"), days[2]: base + D("6.00")}
