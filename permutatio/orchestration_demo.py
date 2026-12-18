"""Offline orchestration experiment. Run with python -m permutatio.orchestration_demo."""

import argparse
import contextlib
import json
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum

from . import SIMULATOR_MARKER
from .alert_policy import AlertPolicy
from .kya import HANDOFF_POLICY, AgentMandate, Handoff, Identity, Refused, Registry
from .ledger import EventStore


class Evidence(Enum):
    CLEARER_RECEIPT_MISSING = "clearer_receipt_missing"
    FED_ACCEPTANCE_CONFIRMED = "fed_acceptance_confirmed"
    CONFLICTING = "conflicting"


@dataclass(frozen=True)
class Case:
    reference: str
    scope: str
    evidence: Evidence
    client: str = "Corbel Packaging"


@dataclass(frozen=True)
class Event:
    sequence: int
    case: str
    agent: str
    action: str
    evidence: str
    policy: str = HANDOFF_POLICY
    worker_version: str = "rules-demo-1"


def investigate(case: Case) -> str:
    return {
        Evidence.CLEARER_RECEIPT_MISSING: "request written evidence from clearer",
        Evidence.FED_ACCEPTANCE_CONFIRMED: "request trace from beneficiary bank",
        Evidence.CONFLICTING: "escalate conflicting evidence to payments operations",
    }[case.evidence]


REFERRAL = "refer unresolved payment for investigation"

MANDATES = {
    "client treasury": AgentMandate(frozenset({"observe"}), "A1"),
    "reconciliation": AgentMandate(frozenset({"investigate"}), "A1"),
    "investigations": AgentMandate(frozenset(), "A1"),
}
"""What each demo agent may ask for. Fixture declarations, not a policy."""


class Desk:
    """One simulated desk, one scope. No payment, approval or ledger interface."""

    def __init__(
        self,
        scope: str,
        clock: Callable[[], datetime] | None = None,
        store: EventStore | None = None,
        policy: AlertPolicy | None = None,
    ) -> None:
        clock = clock or (lambda: datetime(2027, 3, 3, 12, tzinfo=UTC))
        self.registry = Registry(store=store)
        self.control = Handoff(
            self.registry, clock, scope, "Talvane Bank", store=store, policy=policy
        )
        self.workers = {}
        for role, principal, owner in [
            ("client treasury", "Corbel Packaging", "client treasurer"),
            ("reconciliation", "Talvane Bank", "reconciliation lead"),
            ("investigations", "Talvane Bank", "payments operations lead"),
        ]:
            identity = Identity(
                "SIM-" + role,
                owner,
                principal,
                scope,
                role,
                "rules-demo-1",
                "SIM-trace-only/" + role,
                clock() + timedelta(hours=1),
                "SIM-operator/" + role,
                "rules-demo-1",
                "none, rules only",
                "not applicable, rules only",
            )
            self.workers[role] = self.registry.enroll(identity, mandate=MANDATES[role])
        self.scope = scope
        self._history: dict[str, tuple[Event, ...]] = {}
        self._cases: dict[str, Case] = {}

    def run(self, case: Case) -> tuple[Event, ...]:
        if case.scope != self.scope or not case.reference.strip():
            raise ValueError("case outside desk scope or missing reference")
        if case.reference in self._cases:
            if self._cases[case.reference] != case:
                raise ValueError("case reference reused with changed evidence")
            return self._history[case.reference]
        events: list[Event] = []

        def record(agent: str, action: str) -> None:
            events.append(
                Event(len(events) + 1, case.reference, agent, action, case.evidence.value)
            )

        workers = self.workers
        try:
            observation = self.control.assign(
                case, workers["client treasury"], workers["reconciliation"], "observe"
            )
            record("orchestrator", "assign observation to reconciliation")
            referral = REFERRAL
            self.control.complete(
                observation,
                workers["reconciliation"],
                referral,
                source_check=lambda text: text == REFERRAL,
            )
            record("reconciliation", referral)
            investigation = self.control.assign(
                case, workers["reconciliation"], workers["investigations"], "investigate"
            )
            record("orchestrator", "assign evidence review to investigations")
            recommendation = investigate(case)
            self.control.complete(
                investigation,
                workers["investigations"],
                recommendation,
                source_check=lambda text: text == investigate(case),
            )
            record("investigations", recommendation)
        except Refused:
            record("orchestrator", "hold case for human review")
        record("orchestrator", "assign case to human payments operations")
        result = tuple(events)
        self._cases[case.reference] = case
        self._history[case.reference] = result
        return result


def print_records(records: Iterable[dict[str, object]]) -> None:
    marked = [{**record, "simulator_marker": f"{SIMULATOR_MARKER}."} for record in records]
    print(json.dumps(marked, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kya-audit", action="store_true", help="emit synthetic operator records")
    args = parser.parse_args()
    desk = Desk("Talvane Bank / Commercial")
    for number, evidence in enumerate(Evidence, start=1):
        case = Case(f"SIM-TRACE-{number}", desk.scope, evidence)
        events = desk.run(case)
        if not args.kya_audit:
            print_records(asdict(event) for event in events)
    if args.kya_audit:
        case = Case("SIM-TRACE-REVOKED", desk.scope, Evidence.FED_ACCEPTANCE_CONFIRMED)
        task = desk.control.assign(
            case, desk.workers["reconciliation"], desk.workers["investigations"], "investigate"
        )
        worker = desk.registry.authenticate(desk.workers["investigations"])
        desk.registry.disable(worker.instance, by=worker.owner)
        with contextlib.suppress(Refused):
            desk.control.complete(
                task,
                desk.workers["investigations"],
                investigate(case),
                source_check=lambda text: text == investigate(case),
            )
        print_records(desk.control.audit)


if __name__ == "__main__":
    main()
