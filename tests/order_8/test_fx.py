"""ORDER PERMUTATIO-8: corporate FX risk. Must-fail tests, each paired with the valid case.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from permutatio.fx import (
    Direction,
    FxBook,
    FxDesk,
    FxError,
    Kind,
    Proposal,
    eligible_counterparties,
    exposures,
    forecast_accuracy,
    options,
    propose,
)
from permutatio.ledger import EventStore
from permutatio.rails import Disposition
from permutatio.release import AuthorityError, Directory

NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
BOOK = FxBook.load()
US_APR = "FC:SIM-CLI-ORVANE-US:EUR:2027-04"
US_BS = "BS:SIM-CLI-ORVANE-US:EUR"


def _exp(eid: str, book: FxBook = BOOK) -> object:
    return next(e for e in exposures(book) if e.exposure_id == eid)


def _desk(book: FxBook = BOOK) -> FxDesk:
    return FxDesk(EventStore(), Directory.load(), book)


def _proposal(desk: FxDesk, eid: str) -> Proposal:
    return next(p for p in desk.propose_all("agent.fx") if p.exposure_id == eid)


def _ready(desk: FxDesk, eid: str = US_APR) -> Proposal:
    p = _proposal(desk, eid)
    desk.approve("orvane.moreau", p.proposal_id, p.digest())
    if p.kind is Kind.FORECAST:
        desk.designate("orvane.controller", p.proposal_id, p.digest(), NOW)
    return p


# ---- the exposure view ---------------------------------------------------------------------------
def test_x1_only_non_functional_currency_is_exposure_and_flows_net() -> None:
    ids = {e.exposure_id for e in exposures(BOOK)}  # type: ignore[attr-defined]
    assert "BS:SIM-CLI-ORVANE-UK:GBP" not in ids, "the borrower's loan is in its own currency"
    assert "BS:SIM-CLI-ORVANE-US:GBP" in ids, "the lender holds a sterling receivable"
    us = _exp(US_BS)
    assert us.amount == D("5000000.00")  # type: ignore[attr-defined]
    assert us.gross_in == D("8000000.00") and us.gross_out == D("-3000000.00")  # type: ignore[attr-defined]


def test_x2_disabled_currencies_are_reported_never_traded() -> None:
    disabled = [e for e in exposures(BOOK) if not e.enabled]
    assert {e.entity for e in disabled} == {"SIM-CLI-ORVANE-JP", "SIM-CLI-ORVANE-CH"}
    for e in disabled:
        assert propose(BOOK, e, [], 1) is None
        hedge = next(o for o in options(BOOK, e, []) if o.kind == "HEDGE")
        assert not hedge.within_policy and "disabled" in hedge.note
    report = _desk().report(BOOK.market)
    assert {
        r["status"] for r in report["exposures"] if r["entity"] in ("Orvane JP", "Orvane CH")
    } == {"UNHEDGEABLE"}
    assert D(report["unhedgeable_usd"]) == D("3802000.00")


def test_x3_an_unreliable_forecast_caps_the_hedge_and_needs_a_written_exception() -> None:
    acc = forecast_accuracy(BOOK)
    assert not acc[("SIM-CLI-ORVANE-DE", "USD")].reliable
    assert acc[("SIM-CLI-ORVANE-US", "EUR")].reliable
    desk = _desk()
    p = _proposal(desk, "FC:SIM-CLI-ORVANE-DE:USD:2027-04")
    assert p.target_ratio == D("0.25") < p.band_min and p.below_band_reason
    with pytest.raises(FxError, match="written exception"):
        desk.approve("orvane.moreau", p.proposal_id, p.digest())
    desk.approve("orvane.moreau", p.proposal_id, p.digest(), exception="forecast under review")


def test_x4_netting_shows_the_internal_offset() -> None:
    uk = _exp("FC:SIM-CLI-ORVANE-UK:EUR:2027-04")
    net = next(o for o in options(BOOK, uk, []) if o.kind == "NET")  # type: ignore[arg-type]
    assert net.amount == D("900000.00") and "offset" in net.note


def test_x5_below_materiality_nothing_is_proposed_and_accepting_is_within_policy() -> None:
    small = _exp("BS:SIM-CLI-ORVANE-UK:EUR")
    assert propose(BOOK, small, [], 1) is None  # type: ignore[arg-type]
    accept = next(o for o in options(BOOK, small, []) if o.kind == "ACCEPT")  # type: ignore[arg-type]
    assert accept.within_policy
    big = next(o for o in options(BOOK, _exp(US_APR), []) if o.kind == "ACCEPT")  # type: ignore[arg-type]
    assert not big.within_policy


def test_x6_hedge_option_states_cost_accounting_and_risk_removed() -> None:
    e = _exp(US_APR)
    hedge = next(o for o in options(BOOK, e, []) if o.kind == "HEDGE")  # type: ignore[arg-type]
    spot = BOOK.market.cross("EUR", "USD")
    assert hedge.amount == D("3900000")
    assert hedge.risk_before_usd == (D("6000000") * spot * D("0.10")).quantize(D("1"))
    assert hedge.risk_after_usd == (D("2100000") * spot * D("0.10")).quantize(D("1"))
    assert "ASC 815" in hedge.accounting and "inception" in hedge.accounting


# ---- counterparties ------------------------------------------------------------------------------
def test_x7_counterparty_needs_an_isda_a_csa_for_long_tenors_and_limit_headroom() -> None:
    ok, why = eligible_counterparties(BOOK, D("1000000"), 3, [])
    assert "SIM-BANK-CALDER" not in {c.id for c in ok}
    assert any("ISDA" in w for w in why)
    ok9, why9 = eligible_counterparties(BOOK, D("1000000"), 9, [])
    assert {c.id for c in ok9} == {"TB-NA"} and any("CSA" in w for w in why9)
    full = [{"counterparty": "SIM-BANK-NORDHAVEN", "notional_usd": "14500000"}]
    ok_full, _ = eligible_counterparties(BOOK, D("1000000"), 3, full)
    assert "SIM-BANK-NORDHAVEN" not in {c.id for c in ok_full}


def test_x8_a_batch_of_proposals_never_assumes_headroom_another_has_taken() -> None:
    desk = _desk()
    props = desk.propose_all("agent.fx")
    used: dict[str, D] = {}
    for p in props:
        used[p.counterparty] = used.get(p.counterparty, D(0)) + p.notional * BOOK.market.usd(
            p.currency
        )
    for cp, amount in used.items():
        assert amount <= BOOK.counterparties[cp].limit_usd, cp


# ---- segregated duties ---------------------------------------------------------------------------
@pytest.mark.parametrize("who", ["agent.fx", "orvane.trader", "orvane.ops", "orvane.ap"])
def test_x9_only_the_treasurer_approves(who: str) -> None:
    desk = _desk()
    p = _proposal(desk, US_APR)
    with pytest.raises(AuthorityError):
        desk.approve(who, p.proposal_id, p.digest())
    desk.approve("orvane.moreau", p.proposal_id, p.digest())


def test_x10_the_approver_never_executes_even_if_the_policy_lists_them_as_a_trader() -> None:
    traders = frozenset({"P-ORV-TREAS", "P-ORV-TRADER"})
    loose = replace(BOOK, policy=replace(BOOK.policy, traders=traders))
    desk = _desk(loose)
    p = _ready(desk)
    r = desk.execute("orvane.moreau", p.proposal_id, loose.market, NOW)
    assert r.disposition is Disposition.BLOCK and r.code == "SOD"
    assert desk.execute("orvane.trader", p.proposal_id, loose.market, NOW).disposition is (
        Disposition.PASS
    )


def test_x11_the_trader_never_confirms_their_own_trade() -> None:
    confirmers = frozenset({"P-ORV-TRADER", "P-ORV-OPS"})
    loose = replace(BOOK, policy=replace(BOOK.policy, confirmers=confirmers))
    desk = _desk(loose)
    p = _ready(desk)
    trade_id = desk.execute("orvane.trader", p.proposal_id, loose.market, NOW).trade_id
    assert trade_id
    theirs = dict(desk.trades()[0])
    assert desk.confirm("orvane.trader", trade_id, theirs, NOW).code == "SOD"
    assert desk.confirm("orvane.ops", trade_id, theirs, NOW).disposition is Disposition.PASS


def test_x12_an_approval_binds_the_exact_proposal() -> None:
    desk = _desk()
    p = _proposal(desk, US_APR)
    other = replace(p, notional=p.notional + 100000)
    with pytest.raises(FxError, match="different version"):
        desk.approve("orvane.moreau", p.proposal_id, other.digest())
    r = desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW)
    assert r.disposition is Disposition.HOLD and r.code == "AUTH"


# ---- hedge accounting and the trade --------------------------------------------------------------
def test_x13_a_cash_flow_hedge_is_designated_before_it_is_traded_never_after() -> None:
    desk = _desk()
    p = _proposal(desk, US_APR)
    desk.approve("orvane.moreau", p.proposal_id, p.digest())
    held = desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW)
    assert held.disposition is Disposition.HOLD and held.code == "DESIGNATE"
    with pytest.raises(AuthorityError):
        desk.designate("orvane.trader", p.proposal_id, p.digest(), NOW)
    desk.designate("orvane.controller", p.proposal_id, p.digest(), NOW)
    assert desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW).disposition is (
        Disposition.PASS
    )
    with pytest.raises(FxError, match="inception"):
        desk.designate("orvane.controller", p.proposal_id, p.digest(), NOW)


def test_x14_a_balance_sheet_hedge_needs_no_designation() -> None:
    desk = _desk()
    p = _proposal(desk, US_BS)
    desk.approve("orvane.moreau", p.proposal_id, p.digest())
    with pytest.raises(FxError, match="forecast"):
        desk.designate("orvane.controller", p.proposal_id, p.digest(), NOW)
    assert desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW).disposition is (
        Disposition.PASS
    )


@pytest.mark.parametrize("delta", [timedelta(minutes=16), timedelta(minutes=-1)])
def test_x15_stale_or_future_market_data_holds_the_trade(delta: timedelta) -> None:
    desk = _desk()
    p = _ready(desk)
    market = replace(BOOK.market, as_of=NOW - delta)
    r = desk.execute("orvane.trader", p.proposal_id, market, NOW)
    assert r.disposition is Disposition.HOLD and r.code == "RATE"
    fresh = replace(BOOK.market, as_of=NOW - timedelta(minutes=5))
    assert desk.execute("orvane.trader", p.proposal_id, fresh, NOW).disposition is Disposition.PASS


def test_x16_a_forecast_revised_down_after_approval_cannot_be_over_hedged() -> None:
    desk = _desk()
    p = _ready(desk)
    revised = tuple({**f, "amount": "2000000.00"} if f["entity"] == "SIM-CLI-ORVANE-US"
                    and f["month"] == "2027-04" else f for f in BOOK.forecasts)  # fmt: skip
    desk.book = replace(BOOK, forecasts=revised)
    r = desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW)
    assert r.disposition is Disposition.BLOCK and r.code == "OVERHEDGE"
    assert not desk.trades()


def test_x17_a_retry_returns_the_trade_and_nothing_is_proposed_twice() -> None:
    desk = _desk()
    p = _ready(desk)
    first = desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW)
    again = desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW)
    assert again.trade_id == first.trade_id and len(desk.trades()) == 1
    assert US_APR not in {q.exposure_id for q in desk.propose_all("agent.fx")}


def test_x18_the_halt_stops_trading_and_only_the_treasurer_sets_it() -> None:
    desk = _desk()
    p = _ready(desk)
    with pytest.raises(AuthorityError):
        desk.halt("agent.fx", True)
    desk.halt("orvane.moreau", True)
    assert desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW).code == "HALT"
    desk.halt("orvane.moreau", False)
    assert desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW).code == "TRADED"


# ---- confirmation and the report -----------------------------------------------------------------
def test_x19_a_confirmation_break_is_recorded_until_a_matching_confirmation() -> None:
    desk = _desk()
    p = _ready(desk)
    trade_id = desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW).trade_id
    assert trade_id
    trade = dict(desk.trades()[0])
    r = desk.confirm("orvane.ops", trade_id, {**trade, "value_date": "2027-05-01"}, NOW)
    assert r.code == "BREAK" and "value_date" in r.reason
    assert desk.report(BOOK.market)["unconfirmed"] == [trade_id]
    desk.confirm("orvane.ops", trade_id, trade, NOW)
    assert desk.report(BOOK.market)["unconfirmed"] == []


@pytest.mark.parametrize(("move", "sign"), [(D("-0.03"), 1), (D("0.03"), -1)])
def test_x20_selling_euros_forward_gains_when_the_euro_weakens(move: D, sign: int) -> None:
    desk = _desk()
    p = _ready(desk)
    assert p.direction is Direction.SELL
    desk.execute("orvane.trader", p.proposal_id, BOOK.market, NOW)
    mtm = D(desk.report(BOOK.market.moved({"EUR": move}, 60))["trades"][0]["mtm_usd"])
    assert mtm * sign > 0


def test_x21_the_narrated_month_runs_healthy() -> None:
    from permutatio.cli import run_fx

    result = run_fx()
    assert result["healthy"] and result["proposals"] == 10
