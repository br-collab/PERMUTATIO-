"""Command line: run the demo day and see every payment, message and balance.

    uv run permutatio demo            narrate the day in the terminal
    uv run permutatio demo --out out  also write every message as XML, and a summary

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import argparse
import json
from decimal import Decimal
from pathlib import Path

from permutatio import SIMULATOR_MARKER, __version__
from permutatio.ledger import PositionState
from permutatio.messages import parse
from permutatio.messages.lab import CB_ACCOUNT, MessageLab, Payment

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
    except lab.errors.DuplicateUetr:  # type: ignore[attr-defined]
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="permutatio", description=SIMULATOR_MARKER)
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="run the scripted demo day")
    demo.add_argument("--out", type=Path, default=None, help="folder for messages and summary")
    args = parser.parse_args(argv)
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
