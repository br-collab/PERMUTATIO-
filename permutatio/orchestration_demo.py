"""Offline orchestration experiment. Run with python -m permutatio.orchestration_demo."""
from dataclasses import asdict, dataclass
from enum import Enum
import json


class Evidence(Enum):
    CLEARER_RECEIPT_MISSING = "clearer_receipt_missing"
    FED_ACCEPTANCE_CONFIRMED = "fed_acceptance_confirmed"
    CONFLICTING = "conflicting"


@dataclass(frozen=True)
class Case:
    reference: str
    scope: str
    evidence: Evidence


@dataclass(frozen=True)
class Event:
    sequence: int
    case: str
    agent: str
    action: str
    evidence: str
    policy: str = "POL-001 v0.12 section 8.3"
    worker_version: str = "rules-demo-1"


def investigate(case):
    return {
        Evidence.CLEARER_RECEIPT_MISSING: "request written evidence from clearer",
        Evidence.FED_ACCEPTANCE_CONFIRMED: "request trace from beneficiary bank",
        Evidence.CONFLICTING: "escalate conflicting evidence to payments operations",
    }[case.evidence]


class Desk:
    """One simulated desk, one scope. No payment, approval or ledger interface."""

    def __init__(self, scope):
        self.scope = scope
        self._history = {}
        self._cases = {}

    def run(self, case):
        if case.scope != self.scope or not case.reference.strip():
            raise ValueError("case outside desk scope or missing reference")
        if case.reference in self._cases:
            if self._cases[case.reference] != case:
                raise ValueError("case reference reused with changed evidence")
            return self._history[case.reference]
        events = []

        def record(agent, action):
            events.append(Event(len(events) + 1, case.reference, agent,
                                action, case.evidence.value))

        record("orchestrator", "assign observation to reconciliation")
        record("reconciliation", "refer unresolved payment for investigation")
        record("orchestrator", "assign evidence review to investigations")
        record("investigations", investigate(case))
        record("orchestrator", "assign case to human payments operations")
        result = tuple(events)
        self._cases[case.reference] = case
        self._history[case.reference] = result
        return result


def main():
    desk = Desk("Talvane Bank / Commercial")
    for number, evidence in enumerate(Evidence, start=1):
        case = Case(f"SIM-TRACE-{number}", desk.scope, evidence)
        print(json.dumps([asdict(event) for event in desk.run(case)], indent=2))


if __name__ == "__main__":
    main()
