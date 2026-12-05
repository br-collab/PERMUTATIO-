"""ORDER PERMUTATIO-4: the sweep engine. Written as must-fail tests.

Charter section 5 (sweep policy), section 8.4 (forecasts), rules B4, B6, B15, B16
and Annex C tests 14, 17, 18, 21 and 24.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from permutatio.clock import Clock
from permutatio.ledger import Account, AccountType, EventStore, Ledger, PositionState, Posting
from permutatio.money import Currency
from permutatio.rails import Disposition, Funding, funding
from permutatio.refdata import load_reference_data
from permutatio.release import Directory, ReleaseEngine
from permutatio.sweeps import (
    Action,
    Forecast,
    FundListChange,
    FundRegister,
    SettlementEvidence,
    SweepAgreement,
    SweepBook,
    SweepError,
    plan,
    position,
    shares_account,
)

NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)  # 09:00 New York, Wednesday
LATE = datetime(2027, 3, 3, 22, 30, tzinfo=UTC)  # 17:30 New York, after the USD dealing cut-off
FUNDS = FundRegister.load()
CLOCK = Clock()
DDA = "SIM-DDA-BRIGHTWELL-USD"
TA = SettlementEvidence("TRANSFER_AGENT", "SIM-TFS-CONF-0001")

AGREEMENT = SweepAgreement(
    id="SIM-SWP-BRIGHTWELL-USD",
    version="v1",
    client_id="SIM-CLI-BRIGHTWELL",
    segment="COMMERCIAL",
    account_id=DDA,
    entity="TB-NA",
    currency="USD",
    target=D("1000000.00"),
    eligible_funds=("SIM-FUND-TGMF",),
    max_per_fund=D("10000000.00"),
    approved_by_client="client.treasurer",
    approved_by_bank="bank.coverage",
)
FORECAST = Forecast(
    NOW - timedelta(minutes=5), D("300000.00"), D("200000.00"), D("500000.00"), D("0.90")
)


def books(cash: str = "5000000.00") -> tuple[Ledger, SweepBook]:
    ledger = Ledger(EventStore(), load_reference_data())
    for acct in (
        Account(
            "SIM-CB-NA-USD", "TB-NA", AccountType.CENTRAL_BANK_SETTLEMENT, Currency.USD, "TB-NA"
        ),
        Account("SIM-SUS-NA-USD", "TB-NA", AccountType.SUSPENSE, Currency.USD, "TB-NA"),
        Account(DDA, "TB-NA", AccountType.CLIENT_DDA, Currency.USD, "SIM-CLI-BRIGHTWELL"),
    ):
        ledger.open_account(acct, f"open:{acct.id}")
    ledger.post(
        [Posting("SIM-CB-NA-USD", PositionState.SETTLED_CASH, D(cash)),
         Posting(DDA, PositionState.SETTLED_CASH, -D(cash))],
        "fund", "synthetic opening deposit",
    )  # fmt: skip
    release = ReleaseEngine(ledger.store, Directory.load())
    book = SweepBook(ledger, FUNDS, {"TB-NA": "SIM-CB-NA-USD"}, {"TB-NA": "SIM-SUS-NA-USD"},
                     release=release)  # fmt: skip
    book.register(AGREEMENT, "head.c")  # a person sets the sweep mandate (ORDER 7)
    return ledger, book


def balanced(ledger: Ledger) -> bool:
    return all(ledger.entity_trial_balance(e, Currency.USD) == 0 for e in ("TB-NA", "TFS"))


def decide(
    a: SweepAgreement = AGREEMENT,
    cash: str = "5000000.00",
    holdings=None,  # type: ignore[no-untyped-def]
    forecast: Forecast | None = FORECAST,
    now: datetime = NOW,
):
    return plan(a, FUNDS, D(cash), holdings or {}, forecast, now, CLOCK)


# S1 invest --------------------------------------------------------------------------------------
def test_s1_excess_over_target_plus_forecast_high_is_invested_with_evidence() -> None:
    ledger, book = books()
    d = decide()
    assert (d.action, d.disposition) == (Action.INVEST, Disposition.PASS)
    assert d.total == D("3500000.00") and d.required_balance == D("1500000.00")
    book.execute(d, AGREEMENT, NOW, "k1")
    assert ledger.balance(DDA, PositionState.SETTLED_CASH) == D("1500000.00")
    shares = ledger.balance(
        shares_account(AGREEMENT.client_id, "SIM-FUND-TGMF"), PositionState.SETTLED_CASH
    )
    assert shares == D("3500000.00")
    assert balanced(ledger)
    ev = ledger.store.find("sweep-evidence:k1")
    assert ev is not None
    p = ev.payload
    assert (p["agreement_version"], p["balance_before"], p["balance_after"]) == (
        "v1",
        "5000000.00",
        "1500000.00",
    )
    assert p["legs"][0]["shares"] == "3500000.0000" and p["legs"][0]["nav"] == "1.0000"


def test_s1_executing_twice_with_the_same_key_moves_money_once() -> None:
    ledger, book = books()
    d = decide()
    book.execute(d, AGREEMENT, NOW, "k1")
    book.execute(d, AGREEMENT, NOW, "k1")
    assert ledger.balance(DDA, PositionState.SETTLED_CASH) == D("1500000.00")


def test_s1_only_pass_decisions_execute() -> None:
    _, book = books()
    with pytest.raises(SweepError):
        book.execute(decide(forecast=None), AGREEMENT, NOW, "k1")


# S2 forecast gates (section 8.4, B16, Annex C test 14) ---------------------------------------
def test_s2_a_point_estimate_alone_is_refused() -> None:
    d = decide(forecast=Forecast(NOW, D("300000"), None, None, None))
    assert d.disposition is Disposition.BLOCK and "point estimate" in d.reasons[0]


def test_s2_missing_payroll_source_stops_automatic_sizing() -> None:
    d = decide(forecast=replace(FORECAST, sources=frozenset({"tax", "fx_funding"})))
    assert d.disposition is Disposition.HOLD and "payroll" in d.reasons[0]


def test_s2_a_stale_forecast_holds_the_sweep() -> None:
    d = decide(forecast=replace(FORECAST, as_of=NOW - timedelta(hours=3)))
    assert d.disposition is Disposition.HOLD and "freshness" in d.reasons[0]


# S3 authority (rule B6, Annex C test 24) -------------------------------------------------------
def test_s3_one_person_cannot_sign_both_sides() -> None:
    d = decide(replace(AGREEMENT, approved_by_bank="client.treasurer"))
    assert d.disposition is Disposition.BLOCK


def test_s3_agent_changed_fund_list_without_second_human_blocks_the_next_sweep() -> None:
    changed = replace(
        AGREEMENT, fund_list_changes=(FundListChange("agent.liquidity", "AGENT", None),)
    )
    assert decide(changed).disposition is Disposition.BLOCK
    approved = replace(
        AGREEMENT, fund_list_changes=(FundListChange("agent.liquidity", "AGENT", "risk.b"),)
    )
    assert decide(approved).disposition is Disposition.PASS


# S4 eligibility (section 5 rules 2, 3, 6; B15; Annex C test 21) ------------------------------
def test_s4_prime_fund_needs_an_explicit_election() -> None:
    a = replace(AGREEMENT, segment="INSTITUTIONAL", eligible_funds=("SIM-FUND-TPIF",))
    d = decide(a)
    assert d.disposition is Disposition.HOLD and "liquidity fee" in d.considered[0][1]
    assert decide(replace(a, prime_election=True)).action is Action.INVEST
    # A commercial client cannot reach an institutional-only fund even with the election.
    commercial = decide(replace(a, segment="COMMERCIAL", prime_election=True))
    assert "INSTITUTIONAL_ONLY" in commercial.considered[0][1]


def test_s4_retail_sweep_into_an_accredited_only_vehicle_is_blocked() -> None:
    retail = replace(
        AGREEMENT, segment="RETAIL", client_id="SIM-CLI-ANA", retail_distributor="TSEC",
        eligible_funds=("SIM-FUND-TECF",),
    )  # fmt: skip
    d = decide(retail)
    assert d.disposition is Disposition.BLOCK and "ACCREDITED_ONLY" in d.reasons[0]
    ok = decide(replace(retail, eligible_funds=("SIM-FUND-TGMF",)))
    assert ok.action is Action.INVEST
    no_distributor = decide(
        replace(retail, eligible_funds=("SIM-FUND-TGMF",), retail_distributor=None)
    )
    assert no_distributor.disposition is Disposition.BLOCK


def test_s4_per_fund_limit_is_hard_and_spills_or_stays_on_deposit() -> None:
    two = replace(
        AGREEMENT, eligible_funds=("SIM-FUND-TGMF", "SIM-FUND-TPIF"), prime_election=True,
        max_per_fund=D("2000000.00"), segment="INSTITUTIONAL",
    )  # fmt: skip
    d = decide(two)
    assert [(leg.fund, leg.amount) for leg in d.legs] == [
        ("SIM-FUND-TGMF", D("2000000.00")),
        ("SIM-FUND-TPIF", D("1500000.00")),
    ]
    one = decide(replace(AGREEMENT, max_per_fund=D("2000000.00")))
    assert one.total == D("2000000.00") and "stays on deposit" in one.reasons[1]


def test_s4_currencies_without_a_fund_stay_on_deposit() -> None:
    d = decide(replace(AGREEMENT, currency="JPY"))
    assert d.action is Action.NONE and "no eligible fund" in d.reasons[0]


def test_s4_a_suspended_fund_takes_no_sweep() -> None:
    suspended = FUNDS.with_status("SIM-FUND-TGMF", "SUSPENDED")
    d = plan(AGREEMENT, suspended, D("5000000"), {}, FORECAST, NOW, CLOCK)
    assert d.disposition is Disposition.HOLD and "SUSPENDED" in d.considered[0][1]


# S5 redemption and funding (section 5 rules 4, 5; B4; Annex C tests 17, 18) -----------------
def invested(cash_after: str = "200000.00") -> tuple[Ledger, SweepBook]:
    ledger, book = books()
    book.execute(decide(), AGREEMENT, NOW, "inv")
    # Payments drain the account down to cash_after.
    spend = ledger.balance(DDA, PositionState.SETTLED_CASH) - D(cash_after)
    ledger.post(
        [Posting(DDA, PositionState.SETTLED_CASH, spend),
         Posting("SIM-CB-NA-USD", PositionState.SETTLED_CASH, -spend)],
        "spend", "payments out",
    )  # fmt: skip
    return ledger, book


def test_s5_shortfall_triggers_a_redemption_that_is_not_cash_until_it_settles() -> None:
    ledger, book = invested()
    d = plan(AGREEMENT, FUNDS, D("200000.00"), book.holdings(AGREEMENT), FORECAST, NOW, CLOCK)
    assert d.action is Action.REDEEM and d.total == D("1300000.00")
    assert d.legs[0].settles_on == date(2027, 3, 3)
    book.execute(d, AGREEMENT, NOW, "red")
    assert ledger.available(DDA, as_of=date(2027, 3, 3)) == D("200000.00")
    assert ledger.balance(DDA, PositionState.REDEMPTION_PENDING) == D("1300000.00")
    pos = position(ledger, DDA, date(2027, 3, 3))
    assert funding(pos, D("1000000.00"))[0] is Funding.SWEEP_PENDING  # test 17: not FUNDED
    book.settle_redemption(AGREEMENT, "red", 0, NOW, FUNDS, TA)
    assert ledger.available(DDA, as_of=date(2027, 3, 3)) == D("1500000.00")
    assert ledger.balance(DDA, PositionState.REDEMPTION_PENDING) == 0
    assert funding(position(ledger, DDA, date(2027, 3, 3)), D("1000000.00"))[0] is Funding.FUNDED
    assert balanced(ledger)


def test_s5_a_suspended_funds_accepted_redemption_is_never_cash() -> None:
    ledger, book = invested()
    d = plan(AGREEMENT, FUNDS, D("200000.00"), book.holdings(AGREEMENT), FORECAST, NOW, CLOCK)
    book.execute(d, AGREEMENT, NOW, "red")
    with pytest.raises(SweepError, match="not cash"):
        book.settle_redemption(
            AGREEMENT, "red", 0, NOW, FUNDS.with_status("SIM-FUND-TGMF", "SUSPENDED"), TA
        )
    assert ledger.available(DDA, as_of=date(2027, 3, 3)) == D("200000.00")


def test_s5_after_the_dealing_cut_off_a_redemption_settles_next_business_day() -> None:
    ledger, book = invested()
    d = plan(AGREEMENT, FUNDS, D("200000.00"), book.holdings(AGREEMENT),
             replace(FORECAST, as_of=LATE), LATE, CLOCK)  # fmt: skip
    assert d.legs[0].settles_on == date(2027, 3, 4)
    assert "cut-off has passed" in d.considered[0][1]
    book.execute(d, AGREEMENT, LATE, "red")
    with pytest.raises(SweepError, match="not before"):
        book.settle_redemption(AGREEMENT, "red", 0, LATE, FUNDS, TA)


def test_s5_eur_lmnc_sweeps_into_the_eur_fund() -> None:
    eur = replace(AGREEMENT, currency="EUR", segment="LMNC", entity="TB-EU",
                  eligible_funds=("SIM-FUND-TELF",), client_id="SIM-CLI-ORVANE-DE")  # fmt: skip
    d = plan(eur, FUNDS, D("5000000"), {}, FORECAST, NOW, CLOCK)
    assert d.action is Action.INVEST and d.legs[0].fund == "SIM-FUND-TELF"


# S6 property: a sweep never breaks the target plus the forecast high, or a fund limit -------
@settings(max_examples=200, deadline=None)
@given(
    cash=st.integers(0, 50_000_000),
    held=st.integers(0, 20_000_000),
    high=st.integers(0, 5_000_000),
    limit=st.integers(1, 30_000_000),
)
def test_s6_sweeps_respect_target_interval_and_limits(
    cash: int, held: int, high: int, limit: int
) -> None:
    a = replace(AGREEMENT, max_per_fund=D(limit))
    f = replace(
        FORECAST, low=D(0), point=D(min(high, 300000)) if high >= 300000 else D(high), high=D(high)
    )
    d = plan(a, FUNDS, D(cash), {"SIM-FUND-TGMF": D(held)}, f, NOW, CLOCK)
    required = a.target + D(high)
    if d.action is Action.INVEST:
        assert D(cash) - d.total >= required
        assert held + d.total <= limit
    if d.action is Action.REDEEM:
        assert d.total <= held and D(cash) + d.total <= required


def test_s7_sweep_command_narrates_and_balances(capsys: pytest.CaptureFixture[str]) -> None:
    from permutatio.cli import main

    assert main(["sweep"]) == 0
    out = capsys.readouterr().out
    assert "SWEEP_PENDING" in out and "FUNDED" in out and "both balance: True" in out
