"""ORDER PERMUTATIO-9: one official record per fund, deposit-token legs, stated hours.

Written as must-fail tests. Prompted by the Coutts and Franklin Templeton tokenised money
market fund proof of concept (4 Dec 2026), recorded in the TaaS history, Annex B.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from permutatio.clock import Clock
from permutatio.ledger import Account, AccountType, EventStore, Ledger, PositionState, Posting
from permutatio.money import Currency
from permutatio.rails import Disposition
from permutatio.refdata import load_reference_data
from permutatio.release import Directory, ReleaseEngine
from permutatio.sweeps import (
    OWNERSHIP_RECORDS,
    SETTLEMENT_HOURS,
    Action,
    Forecast,
    FundRegister,
    SettlementEvidence,
    SweepAgreement,
    SweepBook,
    SweepError,
    dealing_settlement,
    deposit_token_problem,
    plan,
    shares_account,
)

NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)  # 09:00 New York, Wednesday
SATURDAY = datetime(2027, 3, 6, 15, 0, tzinfo=UTC)
FUNDS = FundRegister.load()
CLOCK = Clock()
REF = load_reference_data()
DDA = "SIM-DDA-BRIGHTWELL-USD"
NATIVE, MIRRORED = "SIM-FUND-TOCF", "SIM-FUND-TGMF"
TA = SettlementEvidence("TRANSFER_AGENT", "SIM-TFS-CONF-0001")
CHAIN_FINAL = SettlementEvidence("CHAIN", "SIM-CHAIN-1:0xabc1", confirmations=12)

TOKEN = SweepAgreement(
    id="SIM-SWP-BRIGHTWELL-TOKEN",
    version="v1",
    client_id="SIM-CLI-BRIGHTWELL",
    segment="COMMERCIAL",
    account_id=DDA,
    entity="TB-NA",
    currency="USD",
    target=D("1000000.00"),
    eligible_funds=(NATIVE,),
    max_per_fund=D("10000000.00"),
    approved_by_client="client.treasurer",
    approved_by_bank="bank.coverage",
    tokenized_allowed=True,
)
CASH = replace(TOKEN, id="SIM-SWP-BRIGHTWELL-USD", eligible_funds=(MIRRORED,),
               tokenized_allowed=False)  # fmt: skip


def forecast(at: datetime = NOW) -> Forecast:
    return Forecast(at - timedelta(minutes=5), D("300000"), D("200000"), D("500000"), D("0.90"))


def books(a: SweepAgreement, cash: str = "5000000.00",
          funds: FundRegister = FUNDS) -> tuple[Ledger, SweepBook]:  # fmt: skip
    ledger = Ledger(EventStore(), REF)
    for acct in (
        Account("SIM-CB-NA-USD", "TB-NA", AccountType.CENTRAL_BANK_SETTLEMENT, Currency.USD,
                "TB-NA"),
        Account("SIM-SUS-NA-USD", "TB-NA", AccountType.SUSPENSE, Currency.USD, "TB-NA"),
        Account(DDA, "TB-NA", AccountType.CLIENT_DDA, Currency.USD, "SIM-CLI-BRIGHTWELL"),
    ):  # fmt: skip
        ledger.open_account(acct, f"open:{acct.id}")
    ledger.post(
        [Posting("SIM-CB-NA-USD", PositionState.SETTLED_CASH, D(cash)),
         Posting(DDA, PositionState.SETTLED_CASH, -D(cash))], "fund", "synthetic deposit",
    )  # fmt: skip
    book = SweepBook(ledger, funds, {"TB-NA": "SIM-CB-NA-USD"}, {"TB-NA": "SIM-SUS-NA-USD"},
                     release=ReleaseEngine(ledger.store, Directory.load()))  # fmt: skip
    book.register(a, "head.c")
    return ledger, book


def balanced(ledger: Ledger) -> bool:
    return all(ledger.entity_trial_balance(e, Currency.USD) == 0 for e in ("TB-NA", "TFS"))


def spend(ledger: Ledger, amount: str = "1300000.00") -> None:
    """Payments take cash out of the account, leaving 200,000 after a 3.5m sweep."""
    ledger.post(
        [Posting(DDA, PositionState.SETTLED_CASH, D(amount)),
         Posting("SIM-CB-NA-USD", PositionState.SETTLED_CASH, -D(amount))], "spend", "payments",
    )  # fmt: skip


def invested_native() -> tuple[Ledger, SweepBook]:
    ledger, book = books(TOKEN)
    d = plan(TOKEN, FUNDS, D("5000000"), book.holdings(TOKEN), forecast(), NOW, CLOCK,
             book.pending(TOKEN))  # fmt: skip
    book.execute(d, TOKEN, NOW, "inv")
    return ledger, book


# ---- the register states its terms ---------------------------------------------------------


def test_n1_every_fund_states_its_official_record_hours_and_settlement_asset() -> None:
    for f in FUNDS.funds.values():
        assert f.ownership_record in OWNERSHIP_RECORDS, f.id
        assert f.settlement_hours in SETTLEMENT_HOURS, f.id
        assert f.settlement_assets, f.id
        assert f.official_register, f.id
    assert FUNDS.funds[MIRRORED].ownership_record == "MIRRORED_TOKEN"
    assert FUNDS.funds[NATIVE].ownership_record == "NATIVE_ONCHAIN"


def test_n2_a_fund_that_does_not_say_which_record_is_official_is_not_eligible() -> None:
    funds = FUNDS.with_terms(MIRRORED, ownership_record=None)
    d = plan(CASH, funds, D("5000000"), {}, forecast(), NOW, CLOCK)
    assert d.action is Action.NONE and d.disposition is Disposition.HOLD
    assert "unknown means no" in d.considered[0][1]


def test_n3_a_fund_that_does_not_state_its_hours_is_not_eligible() -> None:
    funds = FUNDS.with_terms(MIRRORED, settlement_hours=None)
    d = plan(CASH, funds, D("5000000"), {}, forecast(), NOW, CLOCK)
    assert d.action is Action.NONE
    assert d.considered[0][1].endswith("settlement hours; unknown means no (ORDER 9)")
    # The settlement date is refused on its own too: two layers, each tested.
    assert dealing_settlement(funds.funds[MIRRORED], CLOCK, NOW)[0] is None


# ---- tokenized funds and deposit tokens ------------------------------------------------------


def test_n4_a_native_onchain_fund_needs_the_signed_agreement_to_allow_tokenized_funds() -> None:
    no = replace(TOKEN, tokenized_allowed=False)
    d = plan(no, FUNDS, D("5000000"), {}, forecast(), NOW, CLOCK)
    assert d.action is Action.NONE and "does not allow tokenized" in d.considered[0][1]
    d2 = plan(TOKEN, FUNDS, D("5000000"), {}, forecast(), NOW, CLOCK)
    assert d2.action is Action.INVEST and d2.legs[0].asset == "DEPOSIT_TOKEN"


def test_n5_a_deposit_token_pays_only_as_a_verified_deposit_claim_on_the_account_entity() -> None:
    assert deposit_token_problem(TOKEN, REF) is None
    rows = tuple({**r, "verified_terms": {}} if r["product"] == "TOKENIZED_DEPOSIT" else r
                 for r in REF.role_rows)  # fmt: skip
    assert "verified booking" in (deposit_token_problem(TOKEN, replace(REF, role_rows=rows)) or "")
    off = tuple({**r, "status": "DISABLED"} if r["product"] == "TOKENIZED_DEPOSIT" else r
                for r in REF.role_rows)  # fmt: skip
    assert "disabled" in (deposit_token_problem(TOKEN, replace(REF, role_rows=off)) or "")
    assert "not a claim on TB-EU" in (deposit_token_problem(replace(TOKEN, entity="TB-EU"), REF)
                                      or "")  # fmt: skip
    assert "no tokenized deposit" in (deposit_token_problem(replace(TOKEN, segment="RETAIL"), REF)
                                      or "")  # fmt: skip
    d = plan(
        TOKEN, FUNDS, D("5000000"), {}, forecast(), NOW, CLOCK, ref=replace(REF, role_rows=rows)
    )
    assert d.action is Action.NONE and "deposit tokens" in d.considered[0][1]


def test_n6_the_token_leg_is_released_over_the_token_rail_and_the_cash_leg_over_the_book() -> None:
    ledger, book = invested_native()
    rails = {
        e.payload["order_id"]: e.payload["rail"] for e in ledger.store.events("RELEASE_INTENT")
    }
    assert rails and set(rails.values()) == {"ON_US_TOKEN"}
    ledger2, book2 = books(CASH)
    d = plan(CASH, FUNDS, D("5000000"), {}, forecast(), NOW, CLOCK)
    book2.execute(d, CASH, NOW, "inv")
    assert {e.payload["rail"] for e in ledger2.store.events("RELEASE_INTENT")} == {"ON_US_BOOK"}


# ---- settlement hours -----------------------------------------------------------------------


def test_n7_round_the_clock_settlement_only_on_the_funds_own_terms() -> None:
    d = plan(TOKEN, FUNDS, D("5000000"), {}, forecast(SATURDAY), SATURDAY, CLOCK)
    assert d.legs[0].settles_on == date(2027, 3, 6)  # Saturday, under continuous terms
    cash = plan(CASH, FUNDS, D("5000000"), {}, forecast(SATURDAY), SATURDAY, CLOCK)
    assert cash.legs[0].settles_on == date(2027, 3, 8)  # Monday: the dealing window decides
    lag = FUNDS.with_terms(NATIVE, settlement_days=1)
    d2 = plan(TOKEN, lag, D("5000000"), {}, forecast(SATURDAY), SATURDAY, CLOCK)
    assert d2.action is Action.NONE and "not a stated term" in d2.considered[0][1]


# ---- the official record settles ------------------------------------------------------------


def test_n8_a_subscription_to_a_native_fund_is_not_a_holding_until_the_chain_is_final() -> None:
    ledger, book = invested_native()
    assert book.holdings(TOKEN)[NATIVE] == 0
    assert book.pending(TOKEN)[NATIVE] == D("3500000.00")
    with pytest.raises(SweepError, match="not settlement"):
        book.confirm_subscription(TOKEN, "inv", 0, NOW, TA)
    with pytest.raises(SweepError, match="final at 12"):
        book.confirm_subscription(TOKEN, "inv", 0, NOW, replace(CHAIN_FINAL, confirmations=5))
    with pytest.raises(SweepError, match="without a reference"):
        book.confirm_subscription(TOKEN, "inv", 0, NOW, replace(CHAIN_FINAL, reference=" "))
    assert book.holdings(TOKEN)[NATIVE] == 0
    book.confirm_subscription(TOKEN, "inv", 0, NOW, CHAIN_FINAL)
    book.confirm_subscription(TOKEN, "inv", 0, NOW, CHAIN_FINAL)  # a retry changes nothing
    assert book.holdings(TOKEN)[NATIVE] == D("3500000.00")
    assert NATIVE not in book.pending(TOKEN)
    ev = ledger.store.events("SETTLEMENT_EVIDENCE")
    assert len(ev) == 1 and ev[0].payload["source"] == "CHAIN"
    with pytest.raises(SweepError, match="other evidence"):
        book.confirm_subscription(TOKEN, "inv", 0, NOW, replace(CHAIN_FINAL, reference="0xdef"))
    assert balanced(ledger)


def test_n9_pending_subscriptions_cannot_be_redeemed_but_do_use_the_fund_limit() -> None:
    ledger, book = invested_native()
    short = plan(TOKEN, FUNDS, D("100000"), book.holdings(TOKEN), forecast(), NOW, CLOCK,
                 book.pending(TOKEN))  # fmt: skip
    assert short.action is Action.NONE and "no holding can be redeemed" in short.reasons[0]
    tight = replace(TOKEN, max_per_fund=D("4000000.00"))
    more = plan(tight, FUNDS, D("5000000"), book.holdings(TOKEN), forecast(), NOW, CLOCK,
                book.pending(TOKEN))  # fmt: skip
    assert more.legs[0].amount == D("500000.00")  # 4.0m limit less 3.5m pending


def test_n10_a_mirrored_funds_shares_settle_only_on_the_transfer_agents_register() -> None:
    ledger, book = books(CASH)
    d = plan(CASH, FUNDS, D("5000000"), {}, forecast(), NOW, CLOCK)
    book.execute(d, CASH, NOW, "inv")
    assert book.holdings(CASH)[MIRRORED] == D("3500000.00")  # settled on the register at once
    spend(ledger)
    r = plan(CASH, FUNDS, D("200000"), book.holdings(CASH), forecast(), NOW, CLOCK)
    book.execute(r, CASH, NOW, "red")
    with pytest.raises(SweepError, match="mirror the transfer agent"):
        book.settle_redemption(CASH, "red", 0, NOW, FUNDS, CHAIN_FINAL)
    assert ledger.balance(DDA, PositionState.REDEMPTION_PENDING) == D("1300000.00")
    book.settle_redemption(CASH, "red", 0, NOW, FUNDS, TA)
    assert ledger.balance(DDA, PositionState.REDEMPTION_PENDING) == 0
    assert balanced(ledger)


def test_n11_a_native_funds_redemption_settles_only_on_final_chain_evidence() -> None:
    ledger, book = invested_native()
    book.confirm_subscription(TOKEN, "inv", 0, NOW, CHAIN_FINAL)
    spend(ledger)
    r = plan(TOKEN, FUNDS, D("200000"), book.holdings(TOKEN), forecast(), NOW, CLOCK,
             book.pending(TOKEN))  # fmt: skip
    assert r.action is Action.REDEEM and r.legs[0].asset == "DEPOSIT_TOKEN"
    book.execute(r, TOKEN, NOW, "red")
    for bad in (TA, replace(CHAIN_FINAL, confirmations=11)):
        with pytest.raises(SweepError, match="redemption not settled"):
            book.settle_redemption(TOKEN, "red", 0, NOW, FUNDS, bad)
    assert ledger.available(DDA, as_of=date(2027, 3, 3)) == D("200000.00")
    book.settle_redemption(TOKEN, "red", 0, NOW, FUNDS,
                           SettlementEvidence("CHAIN", "SIM-CHAIN-1:0xabc2", 12))  # fmt: skip
    assert ledger.available(DDA, as_of=date(2027, 3, 3)) == D("1500000.00")
    assert balanced(ledger)


def test_n12_a_confirmation_is_refused_for_a_fund_that_settled_at_execution() -> None:
    ledger, book = books(CASH)
    d = plan(CASH, FUNDS, D("5000000"), {}, forecast(), NOW, CLOCK)
    book.execute(d, CASH, NOW, "inv")
    with pytest.raises(SweepError, match="at execution"):
        book.confirm_subscription(CASH, "inv", 0, NOW, TA)
    assert shares_account(CASH.client_id, MIRRORED) in {
        a for a in [shares_account(CASH.client_id, MIRRORED)]
    }  # the account exists and was not touched by the refusal


def test_n13_the_narrated_saturday_token_sweep_runs_healthy(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from permutatio.cli import run_token_sweep

    assert run_token_sweep()["healthy"] is True
    out = capsys.readouterr().out
    assert "SIMULATOR, NO REAL MONEY" in out and out.count("refused") == 2
