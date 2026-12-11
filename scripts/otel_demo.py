"""Run three existing scenarios with tracing on and print the trace tree.

SIMULATOR, NO REAL MONEY, NOT A BANK.

    uv run python scripts/otel_demo.py

Tracing stays off unless this script turns it on. The script compares one payment
with tracing off and on, then prints the span tree, the simulated time from
instruction to spendable cash, a watch-list hold, the correspondent gate, the
intraday headroom before 15:00, and reconciliation. It does not decide whether
to keep tracing. That verdict is in the pull request.
"""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import permutatio.correspondent as correspondent
import permutatio.recon as recon
from permutatio import SIMULATOR_MARKER, intraday, telemetry
from permutatio.correspondent import (
    InboundPayment,
    RespondentRegister,
)
from permutatio.correspondent import (
    Party as CorrespondentParty,
)
from permutatio.messages.lab import START, MessageLab, NotReleased, Payment
from permutatio.messages.model import Party, PostalAddress
from permutatio.telemetry import SpanView

CLIENT = "SIM-CLI-BRIGHTWELL"
ADDRESS = PostalAddress("Quay Street", "3", "00000", "Testtown", "US")
VOSKAR = Party("Voskar Trading FZE", ADDRESS, "SIM-EXT-VOSKAR")


def main() -> int:
    print(SIMULATOR_MARKER)
    print("PERMUTATIO tracing prototype. Synthetic data. No payment leaves this process.\n")
    telemetry.reset()
    if not telemetry.enable():
        print("OpenTelemetry is not installed. Nothing was traced.")
        return 1
    print(f"Export: {telemetry.otlp_status()}")
    telemetry.reset()

    mismatch = _payment()
    _hold()
    _gate()
    _buffer_and_recon()
    _overhead()
    telemetry.reset()
    return 1 if mismatch else 0


def _payment() -> bool:
    print("\n1. Fedwire payment (order 2 hops), clock moved two hours before settlement")
    off_lab, _off_pay = _run_payment()
    if not telemetry.enable():
        print("   OpenTelemetry failed to start.")
        return True
    on_lab, on_pay = _run_payment()
    telemetry.finish(on_lab.clock.now)
    spans = telemetry.finished_spans()
    same = _books(off_lab) == _books(on_lab)
    print(f"   Books with tracing off and on are identical: {yes(same)}")
    print(f"   Status {on_lab.status(on_pay)}; hops {on_lab.hops(on_pay)}")
    print(f"   Trigger to beneficiary credited: {_trigger()} simulated seconds")
    print("   (The script moved the lab clock. The street itself does not.)")
    _compare_hops(on_lab, on_pay, spans)
    print()
    print(telemetry.format_tree(spans))
    print()
    rereads = [span for span in spans if span.name == "release.screening_check"]
    print(
        f"   Screening re-read spans inside release: {len(rereads)}. "
        "The decision record keeps a single screening line. The second span is the "
        "commit-point re-read, which the success path does not record again."
    )
    replayed = [
        span
        for span in spans
        if span.name == "rail.hop" and span.get("permutatio.replayed") is True
    ]
    print(
        f"   Replayed hop spans (a call the ledger collapsed): {len(replayed)}. "
        "Fed settlement calls the clearer hop again. The store keeps one row."
    )
    return not same


def _hold() -> None:
    print("\n2. Beneficiary on the fictional watch list (Voskar Trading FZE)")
    started = len(telemetry.finished_spans())
    lab = MessageLab.fresh(seed=11)
    pay = lab.instruct_and_reserve(CLIENT, "1000.00", "USD", creditor=VOSKAR)
    held = False
    try:
        lab.authorized_send(pay)
    except NotReleased as exc:
        held = True
        print(f"   Release refused the send: {exc}")
    telemetry.finish(lab.clock.now)
    spans = telemetry.finished_spans()[started:]
    print(f"   Nothing was sent: {pay.uetr not in lab.sent()}; held={held}")
    print(f"   Holds outstanding (traced): {sorted(telemetry.holds())}")
    print("   Screening sits under instruct_and_reserve, which is when the list is read.")
    print("   release.decide only re-reads that evidence, and on a hit it does not commit.")
    print()
    print(telemetry.format_tree(spans))
    print()


def _gate() -> None:
    print("\n3. Correspondent gate (not on the message-lab payment path)")
    origin = CorrespondentParty(
        "Pesquera del Norte SRL", "SIM-DO-ACC-7781", "Calle Duarte 12, Santiago, DO"
    )
    beneficiary = CorrespondentParty(
        "Hartley Steel Supply", "SIM-EXT-HARTLEY", "Furnace Road 40, Pittsburgh, US"
    )
    payment = InboundPayment(
        "SIM-IN-1", "pacs.008", "CSERDO20", "CSERDO20", Decimal("250000.00"), "USD",
        origin, beneficiary,
    )  # fmt: skip
    register = RespondentRegister.load()
    today = datetime(2027, 3, 3, tzinfo=UTC).date()
    started = len(telemetry.finished_spans())
    clean = correspondent.admit(payment, register, Decimal("1000000.00"), today)
    held = correspondent.admit(
        replace(payment, msg_id="SIM-IN-2", ordering_bic="HDNBDO20"),
        register,
        Decimal("1000000.00"),
        today,
    )
    spans = telemetry.finished_spans()[started:]
    print(
        f"   Clean respondent: {clean.disposition.value}. "
        f"Nested bank not declared: {held.disposition.value}."
    )
    print(f"   Holds outstanding now: {sorted(telemetry.holds())}")
    print()
    print(telemetry.format_tree(spans))
    print()


def _buffer_and_recon() -> None:
    print("\n4. Intraday buffer before the 15:00 redemption, and reconciliation of nine accounts")
    started = time.perf_counter()
    span_from = len(telemetry.finished_spans())
    plan = intraday.plan(intraday.run())
    print(f"   Plan for {plan.day} computed in {time.perf_counter() - started:.2f}s")
    before = [hour for hour in plan.hours if hour.hour < intraday.REDEMPTION_HOUR]
    lowest = min(before, key=lambda hour: hour.low)
    print(
        f"   Lowest low path before {intraday.REDEMPTION_HOUR}:00 is {lowest.low:,.2f} "
        f"at {lowest.hour}:00. Action {plan.action}. Cash to keep {plan.needed:,.2f}."
    )
    print(
        "   Gauge permutatio.intraday.headroom_before_cutoff = "
        f"{telemetry.headroom_cents()} cents. That is the same low path, in cents."
    )
    if plan.first_negative is not None and plan.first_negative < intraday.REDEMPTION_HOUR:
        print(
            f"   The low path is already negative at {plan.first_negative}:00, so a same-day "
            f"redemption credited at {intraday.REDEMPTION_HOUR}:00 does not cover the gap."
        )
    started = time.perf_counter()
    results = recon.reconcile_all()
    elapsed = time.perf_counter() - started
    breaks = sum(len(item.eod.breaks) for item in results)
    print(f"   {len(results)} accounts reconciled in {elapsed:.2f}s, {breaks} end-of-day breaks.")
    for item in results:
        print(
            f"     {item.account.account}  owner {item.account.owner}  "
            f"end-of-day breaks {len(item.eod.breaks)}"
        )
    print()
    print(telemetry.format_tree(telemetry.finished_spans()[span_from:]))
    print()
    _print_metrics()


def _overhead() -> None:
    print("\n5. Wall time for five settled payments, tracing off and on")
    telemetry.reset()
    off = _time_payments()
    if not telemetry.enable():
        print("   Could not turn tracing back on for the comparison.")
        return
    on = _time_payments()
    print(f"   Tracing off: {off:.3f}s. Tracing on: {on:.3f}s.")
    print("   Existing tests never call enable, so they do not pay the on figure.")


def _time_payments() -> float:
    started = time.perf_counter()
    for seed in range(5):
        lab = MessageLab.fresh(seed=100 + seed)
        lab.settled_payment(CLIENT, "100.00", "USD")
    return time.perf_counter() - started


def _run_payment() -> tuple[MessageLab, Payment]:
    lab = MessageLab.fresh(seed=7)
    pay = lab.instruct_and_reserve(CLIENT, "1000.00", "USD")
    lab.authorized_send(pay)
    lab.clearer.accept(pay)
    lab.clock.advance_to(lab.clock.now + timedelta(hours=2))
    lab.clearer.settle_at_fed(pay)
    lab.street.reply(pay, "ACSC")
    return lab, pay


def _books(lab: MessageLab) -> tuple[list[object], list[object]]:
    events = lab.store.conn.execute(
        "SELECT seq, idempotency_key, kind, payload FROM events ORDER BY seq"
    ).fetchall()
    lines = lab.store.conn.execute(
        "SELECT event_seq, account_id, entity, currency, state, amount, value_date "
        "FROM posting_lines ORDER BY rowid"
    ).fetchall()
    return list(events), list(lines)


def _trigger() -> str:
    name = "permutatio.trigger_to_spendable"
    found = [item.value for item in telemetry.observations() if item.name == name]
    if not found:
        return "not observed (no beneficiary credit while tracing was on)"
    return ", ".join(f"{value:.0f}" for value in found)


def _compare_hops(lab: MessageLab, pay: Payment, spans: tuple[SpanView, ...]) -> None:
    print("   Hop time on the trace, and the same instant derived from the ledger:")
    seen: dict[str, int] = {}
    for span in spans:
        if span.name != "rail.hop":
            continue
        hop = str(span.get("permutatio.hop"))
        seen[hop] = seen.get(hop, 0) + 1
        when = datetime.fromtimestamp(span.start_ns / 1_000_000_000, tz=UTC)
        if span.get("permutatio.replayed") is True:
            print(f"     {hop}  trace {when.isoformat()}  ledger: no new row (replayed call)")
            continue
        event = _hop_event(lab, pay.uetr, hop)
        if event is None:
            print(f"     {hop}  trace {when.isoformat()}  ledger: no HOP row")
            continue
        derived = _clock_before(lab, event.seq)
        payload_at = event.payload.get("at")
        extra = f"  payload at {payload_at}" if payload_at else ""
        same = telemetry.to_ns(derived) == span.start_ns
        match = "matches the ledger clock" if same else "DIFFERS"
        print(f"     {hop}  trace {when.isoformat()}  ledger {derived.isoformat()}  {match}{extra}")


def _hop_event(lab: MessageLab, uetr: str, hop: str) -> object | None:
    found = [
        event
        for event in lab.store.events("HOP")
        if event.payload.get("uetr") == uetr and event.payload.get("hop") == hop
    ]
    return found[0] if found else None


def _clock_before(lab: MessageLab, seq: int) -> datetime:
    moment = START
    for event in lab.store.events("CLOCK"):
        if event.seq < seq:
            moment = datetime.fromisoformat(event.payload["now"])
    return moment


def _print_metrics() -> None:
    print("Metrics collected (values, not a dashboard):")
    for name in (
        "permutatio.screening.latency",
        "permutatio.screening.reread_latency",
        "permutatio.trigger_to_spendable",
        "permutatio.holds.outstanding",
        "permutatio.intraday.headroom_before_cutoff",
    ):
        values = [item.value for item in telemetry.observations() if item.name == name]
        if not values:
            print(f"   {name}: none")
            continue
        if name.endswith("latency"):
            print(f"   {name}: n={len(values)} min={min(values):.6f}s max={max(values):.6f}s")
        else:
            shown = ", ".join(f"{value:.0f}" for value in values[-8:])
            print(f"   {name}: {shown}")
    print(f"   SDK instruments: {', '.join(telemetry.metric_names())}")


def yes(flag: bool) -> str:
    return "yes" if flag else "NO"


if __name__ == "__main__":
    raise SystemExit(main())
