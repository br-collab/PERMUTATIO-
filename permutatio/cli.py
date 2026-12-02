"""Command line: run the demo day and see every payment, message and balance.

    uv run permutatio demo            narrate the day in the terminal
    uv run permutatio demo --out out  also write every message as XML, and a summary
    uv run permutatio live --beneficiary "Corbel Packaging" --amount 75000
                                      the audience picks the supplier and the amount;
                                      the payment goes silent, then settles late, and
                                      the trace proves that supplier was paid

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import argparse
import json
import re
from decimal import Decimal
from pathlib import Path

from permutatio import SIMULATOR_MARKER, __version__
from permutatio.ledger import PositionState
from permutatio.messages import Party, PostalAddress, parse
from permutatio.messages.lab import CB_ACCOUNT, MessageLab, Payment
from permutatio.messages.model import MessageError

ACCOUNT = "SIM-DDA-BRIGHTWELL-USD"


def _usd(value: Decimal) -> str:
    return f"USD {value:,.2f}"


def run_demo(out: Path | None = None) -> dict[str, object]:
    """Run the scripted day. Returns the summary; prints the story as it goes."""
    lab = MessageLab.fresh(seed=7)
    say = print
    say(f"{SIMULATOR_MARKER}\nPERMUTATIO {__version__}: demo day, 3 March 2027, New York time\n")
    say(f"09:00  Brightwell Tools opens the day with {_usd(lab.available(ACCOUNT))} available.")

    def step(pay: Payment, label: str) -> None:
        say(f"       {label}: {pay.end_to_end_id} {_usd(pay.amount)}, status {lab.status(pay)}")

    a = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "126400.00", "USD")
    b = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "248900.00", "USD")
    c = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "41250.75", "USD")
    say("09:05  Three payments instructed (pain.001) and reserved against settled cash:")
    for pay in (a, b, c):
        step(pay, "reserved")
    say(f"       Available now {_usd(lab.available(ACCOUNT))}; reserved money is never spendable.")

    big = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "640000.00", "USD")
    say(f"09:10  A USD 640,000 payment is not reserved: {big.outcome}.")
    say("       It is above the commercial ceiling, so a checker and a second channel decide.")

    for pay in (a, b, c):
        lab.send(pay)
    say("09:15  Payments sent to the street (pacs.008), each with its own UETR:")
    for pay in (a, b, c):
        step(pay, "in flight")
    try:
        lab.send(a)
    except lab.errors.DuplicateUetr:
        say("       A second send of the first payment is refused: same UETR, never paid twice.")

    lab.street.reply(a, "ACSC")
    say("10:00  Street confirms the first payment settled (pacs.002 ACSC): money leaves once.")
    step(a, "settled")
    lab.street.reply(b, "RJCT", "AC04")
    say("10:05  Street rejects the second (pacs.002 RJCT, reason AC04 closed account):")
    step(b, "released")

    lab.request_cancellation(c)
    say("11:00  The client asks to cancel the third (camt.056). No answer yet.")
    lab.clock.advance_past_deadline(c)
    say("19:01  Fedwire's customer cut-off passed with no status from the street:")
    step(c, "outcome unknown")
    retry = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "41250.75", "USD", replaces=c)
    say(f"       A replacement is refused ({retry.outcome}): resending could pay twice.")
    lab.street.answer_cancellation(c, "CNCL")
    say("       The street confirms it cancelled (camt.029). That is evidence, not authority.")
    try:
        lab.resolve_not_executed(c, authorized_by="ops.a", approved_by="ops.a")
    except lab.errors.TransitionRefused:
        say("       One person alone cannot resolve it: refused.")
    lab.resolve_not_executed(c, authorized_by="ops.a", approved_by="risk.b")
    lab.release_resolved(c)
    say("       Two different people resolve it, and the money returns to the client:")
    step(c, "resolved")

    statement = lab.camt053(ACCOUNT)
    recon = lab.reconcile(statement)
    twin = lab.replay_from_message_log()
    replay_ok = twin.reservations() == lab.reservations() and twin.postings() == lab.postings()
    say("\n19:30  End of day")
    count = len(statement.entries)
    noun = "entry" if count == 1 else "entries"
    say(
        f"       Statement (camt.053): opening {_usd(statement.opening)}, "
        f"{count} {noun}, closing {_usd(statement.closing)}"
    )
    say(f"       Ledger balance {_usd(lab.ledger_balance(ACCOUNT))}")
    say(f"       Reconciliation: {'CLEAN' if not recon.breaks else 'BREAKS ' + str(recon.breaks)}")
    say(f"       Books balanced for every entity: {lab.all_entity_trial_balances_zero()}")
    say(f"       Replay from the message log matches the live day: {replay_ok}")

    messages = [e.payload["xml"] for e in lab.store.events() if e.kind.startswith("MESSAGE_")]
    summary: dict[str, object] = {
        "marker": SIMULATOR_MARKER,
        "version": __version__,
        "messages": len(messages),
        "statement_opening": str(statement.opening),
        "statement_closing": str(statement.closing),
        "ledger_balance": str(lab.ledger_balance(ACCOUNT)),
        "settlement_account_balance": str(
            lab.ledger.balance(CB_ACCOUNT, PositionState.SETTLED_CASH)
        ),
        "reconciliation_breaks": list(recon.breaks),
        "books_balanced": lab.all_entity_trial_balances_zero(),
        "replay_matches": replay_ok,
        "statuses": {p.end_to_end_id: lab.status(p) for p in (a, b, c)},
    }
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        for n, xml in enumerate(messages, start=1):
            kind = type(parse(xml)).__name__.lower()
            (out / f"{n:02d}_{kind}.xml").write_text(xml, encoding="utf-8")
        (out / "statement_camt053.xml").write_text(statement.render(), encoding="utf-8")
        (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        say(f"\nWrote {len(messages) + 1} messages and summary.json to {out}/")
    return summary


def _party(name: str) -> Party:
    slug = re.sub(r"[^A-Z0-9]+", "-", name.upper()).strip("-")[:20] or "SUPPLIER"
    address = PostalAddress("Commerce Street", "100", "10001", "New York", "US")
    return Party(name, address, f"SIM-EXT-{slug}")


def run_live(beneficiary: str, amount: str, out: Path | None = None) -> dict[str, object]:
    """The audience's own payment: their supplier, their amount, then a late answer.

    Proves the reviewer's test live: whatever the room chooses, the outbound message,
    the books and the client's explanation all follow those choices.
    """
    say = print
    lab = MessageLab.fresh(seed=11)
    try:
        supplier = _party(beneficiary)
        pay = lab.instruct_and_reserve(
            "SIM-CLI-BRIGHTWELL", amount, "USD", creditor=supplier, remittance="Live demo invoice"
        )
    except (MessageError, ValueError, ArithmeticError) as exc:
        say(f"Refused before anything moved: {exc}")
        return {"refused": str(exc), "healthy": True}
    say(f"{SIMULATOR_MARKER}\nPERMUTATIO {__version__}: live payment chosen by the audience\n")
    say(f"09:00  Brightwell Tools instructs {_usd(pay.amount)} to {supplier.name}.")
    say(f"       Supplier account {supplier.account}.")
    if pay.outcome != "RESERVED":
        say(f"       Not reserved: {pay.outcome}. Above Brightwell's limits, a checker decides.")
        say("       Nothing moved and nothing was sent. Try an amount under USD 500,000.")
        return {"outcome": pay.outcome, "healthy": True}
    say(f"       Reserved. Available now {_usd(lab.available(ACCOUNT))}.")
    lab.send(pay)
    say("09:15  Sent to the receiving bank (pacs.008).")
    lab.clock.advance_past_deadline(pay)
    owner, action = lab.next_action(pay)
    say("19:01  No answer by Fedwire's cut-off. Status: outcome unknown.")
    say("       What the client sees: money held, not lost.")
    say(f"       Next step: {owner}. {action}.")
    retry = lab.instruct_and_reserve(
        "SIM-CLI-BRIGHTWELL", amount, "USD", replaces=pay, creditor=supplier
    )
    say(f"       The client tries to resend: refused ({retry.outcome}). It could pay twice.")
    lab.street.reply(pay, "ACSC")
    say("Later  The late answer arrives: settled (pacs.002 ACSC). Paid exactly once.\n")
    say("Trace: the supplier and amount at every stage")
    trace = lab.trace(pay)
    for stage, values in trace.items():
        if stage != "returned":
            say(f"  {stage:<12} {values['creditor']:<28} {_usd(Decimal(values['amount']))}")
    paid = {v["creditor"] for k, v in trace.items() if k != "returned"} == {supplier.account}
    statement = lab.camt053(ACCOUNT)
    clean = not lab.reconcile(statement).breaks and lab.all_entity_trial_balances_zero()
    say(f"\nThe supplier you chose was paid, and only them: {paid}")
    say(f"Books balanced and the statement reconciles: {clean}")
    summary: dict[str, object] = {
        "beneficiary": supplier.name,
        "account": supplier.account,
        "amount": str(pay.amount),
        "status": lab.status(pay),
        "paid_chosen_supplier": paid,
        "clean": clean,
        "healthy": paid and clean,
    }
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        (out / "live_pacs008.xml").write_text(lab.sent()[pay.uetr].render(), encoding="utf-8")
        (out / "live_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="permutatio", description=SIMULATOR_MARKER)
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="run the scripted demo day")
    demo.add_argument("--out", type=Path, default=None, help="folder for messages and summary")
    live = sub.add_parser("live", help="the audience picks the supplier and the amount")
    live.add_argument("--beneficiary", required=True, help="supplier name, letters and digits")
    live.add_argument("--amount", required=True, help="USD amount, for example 75000 or 1250.50")
    live.add_argument("--out", type=Path, default=None, help="folder for the message and summary")
    args = parser.parse_args(argv)
    if args.command == "live":
        return 0 if run_live(args.beneficiary, args.amount, args.out)["healthy"] else 1
    if args.command == "demo":
        summary = run_demo(args.out)
        healthy = (
            not summary["reconciliation_breaks"]
            and summary["books_balanced"]
            and summary["replay_matches"]
        )
        return 0 if healthy else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
