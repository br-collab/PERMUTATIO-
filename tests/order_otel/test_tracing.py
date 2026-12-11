"""ORDER PERMUTATIO-OTEL: tracing is optional, and it does not move money.

SIMULATOR, NO REAL MONEY, NOT A BANK.

The books with tracing on must match the books with tracing off. A sample payment
must produce the span tree the order describes. Span times follow the lab clock.
"""

from __future__ import annotations

import ast
import time
from dataclasses import replace
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path

import pytest

import permutatio.correspondent as correspondent
import permutatio.recon as recon
from permutatio import intraday, telemetry
from permutatio.correspondent import (
    InboundPayment,
    RespondentRegister,
)
from permutatio.correspondent import (
    Party as CorrespondentParty,
)
from permutatio.messages.lab import MANDATES, START, MessageLab, NotReleased, Payment
from permutatio.messages.model import Party, PostalAddress
from permutatio.rails import Disposition, Position
from permutatio.telemetry import SpanView

CLIENT = "SIM-CLI-BRIGHTWELL"
ADDRESS = PostalAddress("Quay Street", "3", "00000", "Testtown", "US")
VOSKAR = Party("Voskar Trading FZE", ADDRESS, "SIM-EXT-VOSKAR")
REGISTER = RespondentRegister.load()
TODAY = date(2027, 3, 3)
ORIGINATOR = CorrespondentParty(
    "Pesquera del Norte SRL", "SIM-DO-ACC-7781", "Calle Duarte 12, Santiago, DO"
)
BENEFICIARY = CorrespondentParty(
    "Hartley Steel Supply", "SIM-EXT-HARTLEY", "Furnace Road 40, Pittsburgh, US"
)
INBOUND = InboundPayment(
    "SIM-IN-1", "pacs.008", "CSERDO20", "CSERDO20", Decimal("250000.00"), "USD",
    ORIGINATOR, BENEFICIARY,
)  # fmt: skip


def _books(lab: MessageLab) -> tuple[list[object], ...]:
    events = lab.store.conn.execute(
        "SELECT seq, idempotency_key, kind, payload FROM events ORDER BY seq"
    ).fetchall()
    lines = lab.store.conn.execute(
        "SELECT event_seq, account_id, entity, currency, state, amount, value_date "
        "FROM posting_lines ORDER BY rowid"
    ).fetchall()
    return events, lines


def _fedwire(seed: int = 7) -> tuple[MessageLab, Payment]:
    """The order 2 hop sequence, with the lab clock moved two hours before Fedwire."""
    lab = MessageLab.fresh(seed=seed)
    pay = lab.instruct_and_reserve(CLIENT, "1000.00", "USD")
    lab.authorized_send(pay)
    lab.clearer.accept(pay)
    lab.clock.advance_to(lab.clock.now + timedelta(hours=2))
    lab.clearer.settle_at_fed(pay)
    lab.street.reply(pay, "ACSC")
    return lab, pay


def _watchlist(seed: int = 11) -> tuple[MessageLab, Payment, str]:
    lab = MessageLab.fresh(seed=seed)
    pay = lab.instruct_and_reserve(CLIENT, "1000.00", "USD", creditor=VOSKAR)
    try:
        lab.authorized_send(pay)
    except NotReleased as exc:
        return lab, pay, str(exc)
    raise AssertionError("a listed beneficiary must be held, not sent")


def _by_name(spans: tuple[SpanView, ...], name: str) -> list[SpanView]:
    return [span for span in spans if span.name == name]


def _children(spans: tuple[SpanView, ...], parent: SpanView) -> list[SpanView]:
    return [span for span in spans if span.parent_id == parent.span_id]


def _event_maps(span: SpanView, name: str) -> list[dict[str, object]]:
    return [dict(attrs) for event_name, attrs in span.events if event_name == name]


def test_fallback_clock_is_the_lab_opening_instant() -> None:
    from permutatio.telemetry import _FALLBACK_NOW

    assert _FALLBACK_NOW == START


def test_import_does_not_pull_in_the_sdk() -> None:
    tree = ast.parse(Path("permutatio/telemetry.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or "", *[alias.name for alias in node.names]]
        else:
            continue
        assert all(not name.startswith("opentelemetry") for name in names)


def test_engine_modules_do_not_import_telemetry() -> None:
    for path in Path("permutatio").rglob("*.py"):
        if path.name == "telemetry.py":
            continue
        text = path.read_text(encoding="utf-8")
        assert "permutatio.telemetry" not in text
        assert "import telemetry" not in text


def test_off_by_default_records_nothing() -> None:
    assert not telemetry.active()
    assert not getattr(MessageLab.instruct_and_reserve, "__permutatio_traced__", False)
    lab, pay = _fedwire()
    assert telemetry.finished_spans() == ()
    assert lab.status(pay) == "SETTLED"
    assert lab.hops(pay) == ["SENT", "CLEARER_ACCEPTED", "FED_SETTLED", "BENEFICIARY_CREDITED"]


def test_missing_sdk_is_a_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telemetry, "_load", lambda: False)
    assert telemetry.enable() is False
    assert telemetry.missing_sdk()
    lab, pay = _fedwire()
    assert telemetry.finished_spans() == ()
    assert lab.status(pay) == "SETTLED"
    assert not getattr(MessageLab.send, "__permutatio_traced__", False)


def test_reset_restores_the_original_functions() -> None:
    assert telemetry.enable()
    assert getattr(MessageLab.send, "__permutatio_traced__", False)
    telemetry.reset()
    assert not telemetry.active()
    assert not getattr(MessageLab.send, "__permutatio_traced__", False)
    lab, pay = _fedwire()
    assert telemetry.finished_spans() == ()
    assert lab.status(pay) == "SETTLED"


def test_books_match_with_tracing_off_and_on() -> None:
    off_lab, off_pay = _fedwire()
    off_hold, off_held, off_text = _watchlist()
    assert telemetry.enable()
    on_lab, on_pay = _fedwire()
    on_hold, on_held, on_text = _watchlist()
    assert _books(off_lab) == _books(on_lab)
    assert _books(off_hold) == _books(on_hold)
    assert off_text == on_text
    assert lab_status(off_lab, off_pay) == lab_status(on_lab, on_pay)
    before = _books(on_lab)
    telemetry.finish(on_lab.clock.now)
    assert _books(on_lab) == before
    assert on_hold.status(on_held) == "RESERVED"
    assert on_held.uetr not in on_hold.sent()


def lab_status(lab: MessageLab, pay: Payment) -> tuple[str, list[str]]:
    return lab.status(pay), lab.hops(pay)


def test_span_tree_for_one_fedwire_payment() -> None:
    assert telemetry.enable()
    lab, pay = _fedwire()
    telemetry.finish(lab.clock.now)
    spans = telemetry.finished_spans()
    payment = _by_name(spans, "payment")
    assert len(payment) == 1
    root = payment[0]
    assert root.parent_id is None
    assert root.get("permutatio.uetr") == pay.uetr
    assert root.get("permutatio.end_to_end_id") == pay.end_to_end_id
    assert root.get("permutatio.rail") == "FEDWIRE_FUNDS"
    assert root.get("permutatio.release.code") == "ACCP"
    assert root.start_ns == telemetry.to_ns(START)
    assert root.end_ns == telemetry.to_ns(lab.clock.now)
    assert (lab.clock.now - START).total_seconds() == 7200

    instruct = _only(_children(spans, root), "instruct_and_reserve")
    screening = _only(_children(spans, instruct), "screening")
    checks = _by_name(tuple(_children(spans, screening)), "screening.check")
    records = _by_name(tuple(_children(spans, screening)), "screening.record")
    assert len(checks) == 3
    assert len(records) == 3
    assert {span.get("permutatio.screening.result") for span in records} == {"CLEAR"}

    send = _only(_children(spans, root), "send")
    assert send.status == "UNSET"
    assert _event_maps(send, "SENT") == [{"permutatio.hop": "SENT"}]
    decide = _only(_children(spans, send), "release.decide")
    assert decide.get("permutatio.release.code") == "ACCP"
    assert decide.get("permutatio.rail") == "FEDWIRE_FUNDS"
    rereads = _by_name(tuple(_children(spans, decide)), "release.screening_check")
    assert len(rereads) == 2
    check_names = [item["permutatio.check.name"] for item in _event_maps(decide, "check")]
    assert check_names == ["digest", "approval", "screening", "rail", "commit"]
    stored = lab.store.find(f"intent:{pay.payment_id}")
    assert stored is not None
    intents = _event_maps(decide, "RELEASE_INTENT")
    assert intents == [{"permutatio.irrevocable": True, "permutatio.intent_seq": stored.seq}]

    hops = [span for span in _children(spans, root) if span.name == "rail.hop"]
    assert [(span.get("permutatio.hop"), span.get("permutatio.replayed")) for span in hops] == [
        ("CLEARER_ACCEPTED", False),
        ("CLEARER_ACCEPTED", True),
        ("FED_SETTLED", False),
        ("BENEFICIARY_CREDITED", False),
    ]
    assert hops[0].start_ns == telemetry.to_ns(START)
    assert hops[2].start_ns == telemetry.to_ns(lab.clock.now)
    assert hops[2].start_ns == hops[2].end_ns
    assert hops[3].start_ns == hops[2].start_ns
    for span in hops:
        wall = span.get("permutatio.wall_ns")
        assert isinstance(wall, int) and wall >= 0
        assert abs(span.start_ns - time.time_ns()) > 10**15

    trigger_name = "permutatio.trigger_to_spendable"
    triggers = [item for item in telemetry.observations() if item.name == trigger_name]
    assert [item.value for item in triggers] == [7200.0]
    latency_name = "permutatio.screening.latency"
    latencies = [item for item in telemetry.observations() if item.name == latency_name]
    assert len(latencies) == 3
    assert all(item.value >= 0 for item in latencies)
    assert "permutatio.trigger_to_spendable" in telemetry.metric_names()
    assert "permutatio.screening.latency" in telemetry.metric_names()
    assert SIMULATOR_LINE in telemetry.format_tree(spans)


SIMULATOR_LINE = "SIMULATOR, NO REAL MONEY, NOT A BANK"


def _only(spans: list[SpanView], name: str) -> SpanView:
    found = [span for span in spans if span.name == name]
    assert len(found) == 1, [span.name for span in spans]
    return found[0]


def test_a_second_release_does_not_commit_again() -> None:
    assert telemetry.enable()
    lab, pay = _fedwire()
    again = lab.release.release(
        "release-engine",
        pay.payment_id,
        MANDATES[pay.client].mandate_id,
        Position(pay.amount),
        lab.clock.now,
    )
    telemetry.finish(lab.clock.now)
    assert again.code == "ACCP"
    decides = _by_name(telemetry.finished_spans(), "release.decide")
    assert len(decides) == 2
    intents = [span for span in decides if _event_maps(span, "RELEASE_INTENT")]
    assert len(intents) == 1
    retry_checks = _event_maps(decides[1], "check")
    assert any(
        str(item["permutatio.check.detail"]).startswith("already committed")
        for item in retry_checks
    )


def test_two_labs_keep_separate_traces() -> None:
    """Order ids repeat across labs. A later payment must not be filed under an earlier one."""
    assert telemetry.enable()
    lab1, pay1 = _fedwire(seed=7)
    telemetry.finish(lab1.clock.now)
    _lab2, pay2, _text = _watchlist(seed=11)
    telemetry.finish(_lab2.clock.now)
    spans = telemetry.finished_spans()
    root1 = _by_name(spans, "payment")
    assert {span.get("permutatio.uetr") for span in root1} == {pay1.uetr, pay2.uetr}
    voskar = [span for span in spans if span.get("permutatio.party") == "SIM-EXT-VOSKAR"]
    assert len(voskar) == 2  # the list check and the recorded result
    pay2_trace = next(span.trace_id for span in root1 if span.get("permutatio.uetr") == pay2.uetr)
    assert {span.trace_id for span in voskar} == {pay2_trace}
    pay1_trace = next(span.trace_id for span in root1 if span.get("permutatio.uetr") == pay1.uetr)
    assert pay1_trace != pay2_trace


def test_watchlist_hold_has_no_commit() -> None:
    assert telemetry.enable()
    lab, pay, _text = _watchlist()
    telemetry.finish(lab.clock.now)
    spans = telemetry.finished_spans()
    root = _by_name(spans, "payment")[0]
    records = _by_name(spans, "screening.record")
    by_party = {
        span.get("permutatio.party"): span.get("permutatio.screening.result") for span in records
    }
    assert by_party["SIM-EXT-VOSKAR"] == "HIT"
    assert sum(1 for result in by_party.values() if result == "CLEAR") == 2
    send = _by_name(spans, "send")[0]
    assert send.status == "ERROR"
    decide = _only(_children(spans, send), "release.decide")
    assert decide.get("permutatio.release.code") == "SCRN"
    assert decide.get("permutatio.disposition") == "HOLD"
    assert _event_maps(decide, "RELEASE_INTENT") == []
    rereads = _by_name(tuple(_children(spans, decide)), "release.screening_check")
    assert len(rereads) == 1
    assert pay.payment_id in telemetry.holds()
    assert root.get("permutatio.uetr") == pay.uetr
    assert lab.status(pay) == "RESERVED"


def test_correspondent_gate_is_its_own_trace() -> None:
    clean_off = correspondent.admit(INBOUND, REGISTER, Decimal("1000000.00"), TODAY)
    held_payment = replace(INBOUND, msg_id="SIM-IN-2", ordering_bic="HDNBDO20")
    held_off = correspondent.admit(held_payment, REGISTER, Decimal("1000000.00"), TODAY)
    assert telemetry.enable()
    lab, _pay = _fedwire()
    clean = correspondent.admit(INBOUND, REGISTER, Decimal("1000000.00"), TODAY)
    held = correspondent.admit(held_payment, REGISTER, Decimal("1000000.00"), TODAY)
    telemetry.finish(lab.clock.now)
    assert clean == clean_off
    assert held == held_off
    assert clean.disposition is Disposition.PASS
    assert held.disposition is Disposition.HOLD
    spans = telemetry.finished_spans()
    gates = _by_name(spans, "correspondent.admit")
    assert len(gates) == 2
    assert all(span.parent_id is None for span in gates)
    payment_ids = {span.trace_id for span in _by_name(spans, "payment")}
    assert {span.trace_id for span in gates}.isdisjoint(payment_ids)
    assert gates[0].get("permutatio.disposition") == "PASS"
    assert gates[1].get("permutatio.disposition") == "HOLD"
    assert _event_maps(gates[0], "check")
    assert "correspondent:SIM-IN-2" in telemetry.holds()
    assert "correspondent:SIM-IN-1" not in telemetry.holds()


def test_reconciliation_is_its_own_trace_and_the_breaks_match() -> None:
    plain = recon.reconcile_all()
    assert telemetry.enable()
    traced = recon.reconcile_all()
    telemetry.finish()
    assert _recon(plain) == _recon(traced)
    spans = telemetry.finished_spans()
    root = _by_name(spans, "recon.reconcile_all")
    assert len(root) == 1
    assert root[0].parent_id is None
    assert root[0].get("permutatio.accounts") == 9
    accounts = _children(spans, root[0])
    assert len(accounts) == 9
    assert {span.name for span in accounts} == {"recon.account"}


def _recon(results: object) -> tuple[object, ...]:
    return tuple(
        (item.account.account, item.noon.breaks, item.eod.breaks, item.schema_valid)
        for item in results  # type: ignore[attr-defined]
    )


def test_intraday_headroom_matches_the_plan() -> None:
    plain = intraday.plan(intraday.run())
    assert telemetry.enable()
    traced = intraday.plan(intraday.run())
    telemetry.finish()
    assert plain == traced
    before = [hour.low for hour in traced.hours if hour.hour < intraday.REDEMPTION_HOUR]
    expected = int((min(before) * 100).to_integral_value(rounding=ROUND_HALF_EVEN))
    assert telemetry.headroom_cents() == expected
    span = _by_name(telemetry.finished_spans(), "intraday.plan")[0]
    assert span.parent_id is None
    assert span.get("permutatio.intraday.headroom_before_cutoff_cents") == expected
    assert span.get("permutatio.cutoff_hour") == intraday.REDEMPTION_HOUR
    assert "permutatio.intraday.headroom_before_cutoff" in telemetry.metric_names()
