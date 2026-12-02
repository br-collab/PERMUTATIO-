"""Review CTRL-1 (Daybreak controls review, 2026-12-02): one regression check per fixed finding.

Each test names the finding it closes. The three acceptance tests the reviewer supplied are
in ``test_f01_late_settlement.py`` and ``test_f03_spendable_cash.py``. These cover the source
findings that had no test.
SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from permutatio.clock import Clock
from permutatio.correspondent import InboundPayment, Party, RespondentRegister, admit
from permutatio.errors import IdempotencyKeyReused, PermutatioError
from permutatio.ledger import EventStore, Ledger, PositionState, Posting
from permutatio.rails import (
    Disposition,
    Funding,
    Position,
    RailRegister,
    RouteRequest,
    decide,
    funding,
    submission_date,
)
from permutatio.release import (
    Directory,
    Mandate,
    Order,
    Provenance,
    ReleaseEngine,
    Tier,
)
from permutatio.reservations import Outcome, ReservationEngine
from permutatio.sweeps import Forecast, FundListChange, FundRegister, SweepAgreement, plan

NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
CASH = PositionState.SETTLED_CASH


# ---- F04 invalid amounts are refused at every gate ----------------------------------------------
@pytest.mark.parametrize("amount", ["0", "-250.00", "NaN", "Infinity"])
def test_f04_rails_never_routes_a_non_positive_or_non_finite_amount(amount: str) -> None:
    req = RouteRequest("SIM-PAY-F04", "USD", D(amount), date(2027, 3, 3))
    d = decide(req, Position(D("1000000")), RailRegister.load(), Clock(), NOW)
    assert d.disposition is Disposition.BLOCK
    result, _ = funding(Position(D("1000000")), D(amount))
    assert result is Funding.INDETERMINATE


@pytest.mark.parametrize("amount", ["0", "-1.00"])
def test_f04_reservation_refuses_a_non_positive_amount(
    engine: ReservationEngine, make_request: Any, amount: str
) -> None:
    from tests.conftest import usd_rate

    req = make_request("F04", "SIM-CLI-BRIGHTWELL", "SIM-DDA-BRIGHTWELL-USD", amount)
    assert engine.reserve(req, usd_rate(), NOW).outcome is Outcome.REFUSED_INVALID_AMOUNT


def test_f04_correspondent_refuses_nan_and_holds_on_unreadable_vostro() -> None:
    reg = RespondentRegister.load()
    bic = next(b for b, r in reg.respondents.items() if r.status == "APPROVED")
    party = Party("SIM Name", "SIM-ACC-1", "SIM address")
    pay = InboundPayment("SIM-MSG-F04", "pacs.008", bic, bic, D("NaN"), "USD", party, party)
    assert admit(pay, reg, D("1000000"), date(2027, 3, 3)).disposition is Disposition.BLOCK
    ok = replace(pay, amount=D("100.00"))
    unread = admit(ok, reg, D("NaN"), date(2027, 3, 3))
    assert unread.disposition is Disposition.INDETERMINATE


# ---- F05 a key reused with different content is refused, not silently answered --------------
def test_f05_ledger_idempotency_key_reused_with_different_lines(ledger: Ledger) -> None:
    lines = [Posting("SIM-DDA-ANA-USD", CASH, D("10.00")), Posting("SIM-CB-NA-USD", CASH, D("-10"))]
    ledger.post(lines, "F05-key", "first")
    ledger.post(lines, "F05-key", "first")  # a true retry is answered once
    other = [Posting("SIM-DDA-ANA-USD", CASH, D("99.00")), Posting("SIM-CB-NA-USD", CASH, D("-99"))]
    with pytest.raises(IdempotencyKeyReused):
        ledger.post(other, "F05-key", "different")


# ---- F02, F04, F08, F12 the release engine -------------------------------------------------------
DIRECTORY = Directory(
    people={"ops.a": "P-ALICE", "alice.mobile": "P-ALICE", "risk.b": "P-BOB", "head.c": "P-CARA"},
    agents={"agent.intake": Tier.A2},
)
ORDER = Order(
    order_id="SIM-ORD-F",
    principal="SIM-CLI-BRIGHTWELL",
    debit_account="SIM-DDA-BRIGHTWELL-USD",
    account_owner="SIM-CLI-BRIGHTWELL",
    beneficiary_name="Hartley Steel Supply",
    beneficiary_account="SIM-EXT-HARTLEY",
    beneficiary_bank_rails=("FEDWIRE_FUNDS", "FEDNOW"),
    amount=D("250000.00"),
    currency="USD",
    value_date=date(2027, 3, 3),
    parties=("SIM-CLI-BRIGHTWELL", "SIM-EXT-HARTLEY"),
)
PROV = Provenance("agent.intake", "intake-rules-1.0", "sha256:inputs", "POL-8.2-INTAKE")
MANDATE = Mandate("SIM-MND-BW", 1, "SIM-CLI-BRIGHTWELL", D("1000000"), D("600000"), D("500000"))


def _engine() -> ReleaseEngine:
    e = ReleaseEngine(EventStore(), DIRECTORY)
    e.set_mandate("head.c", MANDATE)
    return e


def test_f02_a_clear_from_a_non_screener_does_not_release() -> None:
    e = _engine()
    digest = e.stage("agent.intake", ORDER, PROV)
    e.approve("risk.b", ORDER.order_id, digest)
    for party in ORDER.required_parties():
        e.screen("agent.intake", ORDER.order_id, digest, party, "CLEAR")
    r = e.release("release-engine", ORDER.order_id, "SIM-MND-BW", Position(D("1e8")), NOW)
    assert r.disposition is not Disposition.PASS


def test_f02_every_required_party_is_screened_even_if_omitted_from_parties() -> None:
    e = _engine()
    thin = replace(ORDER, parties=("SIM-CLI-BRIGHTWELL",))
    digest = e.stage("agent.intake", thin, PROV)
    e.approve("risk.b", thin.order_id, digest)
    e.screen("screening-service", thin.order_id, digest, "SIM-CLI-BRIGHTWELL", "CLEAR")
    r = e.release("release-engine", thin.order_id, "SIM-MND-BW", Position(D("1e8")), NOW)
    assert r.disposition is not Disposition.PASS
    assert "SIM-EXT-HARTLEY" in thin.required_parties()


@pytest.mark.parametrize("amount", ["0", "-5.00", "NaN", "1.001"])
def test_f04_an_invalid_order_cannot_be_staged(amount: str) -> None:
    with pytest.raises(PermutatioError):
        _engine().stage("agent.intake", replace(ORDER, amount=D(amount)), PROV)


def test_f08_a_mandate_does_not_cover_another_currency() -> None:
    e = _engine()
    eur = replace(ORDER, order_id="SIM-ORD-EUR", currency="EUR")
    digest = e.stage("agent.intake", eur, PROV)
    e.approve("risk.b", eur.order_id, digest)
    for party in eur.required_parties():
        e.screen("screening-service", eur.order_id, digest, party, "CLEAR")
    r = e.release("release-engine", eur.order_id, "SIM-MND-BW", Position(D("1e8")), NOW)
    assert r.disposition is Disposition.BLOCK


def test_f12_an_unknown_audience_gets_the_least() -> None:
    e = _engine()
    e.stage("agent.intake", ORDER, PROV)
    r = e.release("release-engine", ORDER.order_id, "SIM-MND-BW", Position(D("1e8")), NOW)
    assert set(r.view("auditor-typo")) == {"order_id", "status"}
    assert "reason" in r.view("person") or "code" in r.view("person")


# ---- F07 sweeps: two logins of one person are one person ----------------------------------------
AGREEMENT = SweepAgreement(
    "SIM-SWP-F07", "v1", "SIM-CLI-BRIGHTWELL", "COMMERCIAL", "SIM-DDA-BRIGHTWELL-USD", "TB-NA",
    "USD", D("1000000.00"), ("SIM-FUND-TGMF",), D("10000000.00"),
    "client.treasurer", "bank.coverage",
)  # fmt: skip
FORECAST = Forecast(NOW - timedelta(minutes=5), D("300000"), D("200000"), D("500000"), D("0.90"))


def _sweep(a: SweepAgreement = AGREEMENT, f: Forecast = FORECAST) -> Any:
    return plan(a, FundRegister.load(), D("5000000.00"), {}, f, NOW, Clock())


def test_f07_sweep_signers_resolve_to_people() -> None:
    assert _sweep().disposition is Disposition.PASS
    alias = replace(AGREEMENT, approved_by_bank="client.treasurer.mobile")
    assert _sweep(alias).disposition is Disposition.BLOCK
    unknown = replace(AGREEMENT, approved_by_bank="nobody.registered")
    assert _sweep(unknown).disposition is Disposition.BLOCK


def test_f07_an_agent_change_approved_by_its_own_other_login_is_refused() -> None:
    by_alice = replace(
        AGREEMENT, fund_list_changes=(FundListChange("ops.a", "HUMAN", "alice.mobile"),)
    )
    assert _sweep(by_alice).disposition is Disposition.BLOCK
    by_bob = replace(AGREEMENT, fund_list_changes=(FundListChange("ops.a", "HUMAN", "risk.b"),))
    assert _sweep(by_bob).disposition is Disposition.PASS


# ---- Control 12 note: forecast freshness in both directions and the confidence-level range ---
@pytest.mark.parametrize(
    "forecast",
    [
        replace(FORECAST, as_of=NOW + timedelta(hours=1)),
        replace(FORECAST, level=D("1.5")),
        replace(FORECAST, level=D("0")),
        replace(FORECAST, high=D("NaN")),
    ],
)
def test_c12_a_forecast_that_cannot_be_true_does_not_size_a_sweep(forecast: Forecast) -> None:
    assert _sweep(f=forecast).disposition is not Disposition.PASS


# ---- Control 11 note: a lead-day rail with a calendar we do not hold is unknown, not an error ---
def test_c11_missing_calendar_gives_unknown_submission_day() -> None:
    clock = Clock()
    rail = RailRegister.load().rails["BACS"]
    window = clock.windows[rail.window]
    assert submission_date(clock, rail, date(2027, 3, 5)) is not None
    for cal in window.calendars:
        clock.calendars.pop(cal, None)
    assert submission_date(clock, rail, date(2027, 3, 5)) is None


# ---- F13 client view shows only the client's own routes, by identifier --------------------------
def _export_module() -> Any:
    path = Path(__file__).resolve().parents[2] / "scripts" / "export_snapshot.py"
    spec = importlib.util.spec_from_file_location("export_snapshot_ctrl1", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_f13_routes_carry_an_owner_and_the_client_view_filters_by_it() -> None:
    mod = _export_module()
    owners = {group for _, group, _, _ in mod.ROUTES}
    assert owners <= {"SIM-GRP-BRIGHTWELL", "SIM-GRP-ORVANE", "SIM-GRP-ANA"}
    snapshot = {
        "marker": "SIM",
        "engine_version": "x",
        "as_of_utc": "x",
        "event_seq": 0,
        "balances": [],
        "decisions": [],
        "reservations": [],
        "sample": True,
        "groups": {"SIM-GRP-ORVANE": {"name": "Brightwell lookalike"}},
        "routes": [
            {"name": "Orvane, own route", "group_id": "SIM-GRP-ORVANE"},
            {"name": "Brightwell lookalike route", "group_id": "SIM-GRP-BRIGHTWELL"},
        ],
    }
    view = mod.client_view(snapshot, "SIM-GRP-ORVANE")
    assert [r["group_id"] for r in view["routes"]] == ["SIM-GRP-ORVANE"]


# ---- F01, F06, F09, F10 the message lab ---------------------------------------------------------
def _lab() -> Any:
    from permutatio.messages.lab import MessageLab

    return MessageLab.fresh()


def _sent(lab: Any, amount: str = "1000.00") -> Any:
    pay = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", amount, "USD")
    lab.send(pay)
    return pay


def test_f01_late_fed_settlement_after_release_flags_the_replacement() -> None:
    lab = _lab()
    pay = _sent(lab)
    lab.clock.advance_past_deadline(pay)
    lab.clearer.confirm_not_released(pay)
    lab.resolve_not_executed(pay, "ops.a", "risk.b")
    lab.release_resolved(pay)
    retry = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD", replaces=pay)
    assert retry.outcome == "RESERVED"
    lab.send(retry)
    lab.clearer.settle_at_fed(pay)  # the original went after all
    kinds = {x.kind for x in lab.exceptions()}
    assert "POSSIBLE_DUPLICATE_PAYOUT" in kinds
    assert lab.where(pay).fed is not None


def test_f01_a_replacement_is_not_sent_once_the_original_settles() -> None:
    from permutatio.messages.lab import DuplicateUetr

    lab = _lab()
    pay = _sent(lab)
    lab.clock.advance_past_deadline(pay)
    lab.clearer.confirm_not_released(pay)
    lab.resolve_not_executed(pay, "ops.a", "risk.b")
    lab.release_resolved(pay)
    retry = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD", replaces=pay)
    lab.clearer.settle_at_fed(pay)
    with pytest.raises(DuplicateUetr):
        lab.send(retry)


def test_f07_resolution_needs_two_registered_people_not_two_logins() -> None:
    lab = _lab()
    pay = _sent(lab)
    lab.clock.advance_past_deadline(pay)
    lab.clearer.confirm_not_released(pay)
    with pytest.raises(lab.errors.TransitionRefused):
        lab.resolve_not_executed(pay, "ops.a", "alice.mobile")
    with pytest.raises(lab.errors.TransitionRefused):
        lab.resolve_not_executed(pay, "ops.a", "stranger")
    lab.resolve_not_executed(pay, "ops.a", "risk.b")


def test_f06_a_return_in_another_currency_books_nothing_and_raises_an_exception() -> None:
    from permutatio.money import Currency

    lab = _lab()
    pay = lab.settled_payment("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
    before = lab.available("SIM-DDA-BRIGHTWELL-USD")
    ret = replace(lab.street.return_funds(pay, reason="AC03"), currency=Currency.EUR)
    lab.receive(ret)
    assert lab.available("SIM-DDA-BRIGHTWELL-USD") == before
    assert "RETURN_CURRENCY_MISMATCH" in {x.kind for x in lab.exceptions()}


def test_f05_a_message_id_reused_for_different_content_is_refused() -> None:
    lab = _lab()
    pay = lab.settled_payment("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
    ret = lab.street.return_funds(pay, reason="AC03", amount="400.00")
    lab.receive(ret)
    with pytest.raises(IdempotencyKeyReused):
        lab.receive(replace(ret, amount=D("600.00")))


def test_f09_the_uetr_is_rechecked_under_the_write_lock() -> None:
    from permutatio.messages.lab import DuplicateUetr

    lab = _lab()
    _sent(lab)
    first = next(iter(lab.store.events("MESSAGE_OUT")))
    from permutatio.messages.model import parse

    with pytest.raises(DuplicateUetr):
        lab._apply_send(parse(first.payload["xml"]))  # a second writer past the first check


def test_f10_an_envelope_must_hold_one_header_and_one_matching_document() -> None:
    from permutatio.messages.model import MessageError, parse
    from permutatio.messages.schema import schema_errors

    lab = _lab()
    _sent(lab)
    xml = next(iter(lab.store.events("MESSAGE_OUT"))).payload["xml"]
    assert schema_errors(xml) == []
    start = xml.index("<Document") if "<Document" in xml else xml.index(":Document")
    doc_open = xml.rfind("<", 0, start + 1)
    doc_close = xml.rindex("Document>") + len("Document>")
    document = xml[doc_open:doc_close]
    doubled = xml[:doc_close] + document + xml[doc_close:]
    assert schema_errors(doubled)
    headless = xml[: xml.index("<", xml.index(">") + 1)] + document + xml[doc_close:]
    assert schema_errors(headless)
    with pytest.raises(MessageError):
        parse(doubled)
