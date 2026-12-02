"""The decision record and replay (charter rules B18 and B22).

Every reservation decision is stored with the exact inputs it used. Replay runs
the pure decision function again on those recorded inputs, never on live rates,
calendars or limits, and fails loudly if anything differs.
"""

from __future__ import annotations

from typing import Any

from permutatio.errors import ReplayMismatch
from permutatio.ledger import EventStore
from permutatio.reservations import DecisionInputs, decide


def replay_decisions(store: EventStore) -> int:
    """Re-decide every recorded decision from its recorded inputs.

    Returns the number of decisions replayed. Raises ``ReplayMismatch`` on the
    first decision whose outcome, reasons or USD equivalent differ.
    """
    count = 0
    for event in store.events("DECISION"):
        recorded: dict[str, Any] = event.payload["decision"]
        inputs = DecisionInputs(**event.payload["inputs"])
        again = decide(inputs)
        if (
            again.outcome.value != recorded["outcome"]
            or list(again.reasons) != recorded["reasons"]
            or again.usd_equivalent != recorded["usd_equivalent"]
            or list(again.matched_reservations) != recorded["matched_reservations"]
            or ("measures" in recorded and dict(again.measures) != recorded["measures"])
        ):
            raise ReplayMismatch(
                f"event {event.seq}: recorded {recorded['outcome']}, replay {again.outcome.value}"
            )
        count += 1
    return count
