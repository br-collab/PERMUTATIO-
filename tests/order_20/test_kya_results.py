"""ORDER PERMUTATIO-20: signed results and the unvalidated-handoff metric (charter 8.8, 8.9).

SIMULATOR, NO REAL MONEY, NOT A BANK.

Charter 8.8 rule 4: an instruction is accepted as an agent's only if signed with its registered
key. A result is what a human relies on, so it is held to the same rule as a request.
Charter 8.9 item 3: each step records whether its output was checked against its source before
the next agent used it, "Unvalidated handoffs are a daily metric", and the risk appetite table
says zero, "Any one is an incident".
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest

from permutatio.kya import (
    AgentMandate,
    Handoff,
    Identity,
    Refused,
    Registry,
    handoff_signing_bytes,
    result_signing_bytes,
)
from permutatio.orchestration_demo import Case, Desk, Evidence

NOW = datetime(2027, 1, 1, tzinfo=UTC)
SCOPE = "commercial"
CASE = Case("SIM-1", SCOPE, Evidence.FED_ACCEPTANCE_CONFIRMED)
RESULT = "request trace from beneficiary bank"


def stand_in(public_key: str, payload: bytes, signature: str) -> bool:
    return signature == sign(public_key, payload)


def sign(public_key: str, payload: bytes) -> str:
    return f"signed:{public_key}:{sha256(payload).hexdigest()}"


def identity(role: str, principal: str) -> Identity:
    return Identity(
        "SIM-" + role,
        "owner of " + role,
        principal,
        SCOPE,
        role,
        "1",
        "SIM-trace-only/" + role,
        NOW + timedelta(hours=1),
        "SIM-operator/" + role,
        "rules-demo-1",
        "none, rules only",
        "not applicable, rules only",
    )


class World:
    """A reconciliation agent asks a keyed investigations agent to investigate."""

    def __init__(self, *, signed_only: bool = False, keyed: bool = True) -> None:
        self.registry = Registry(verifier=stand_in)
        self.handoff = Handoff(
            self.registry, lambda: NOW, SCOPE, "Talvane Bank", signed_only=signed_only
        )
        self.sender_id = identity("reconciliation", "Talvane Bank")
        self.worker_id = identity("investigations", "Talvane Bank")
        self.sender = self.registry.enroll(
            self.sender_id,
            mandate=AgentMandate(frozenset({"investigate"}), "A1"),
            public_key="PUB-SENDER" if signed_only else None,
        )
        self.worker = self.registry.enroll(
            self.worker_id,
            mandate=AgentMandate(frozenset(), "A1"),
            public_key="PUB-WORKER" if keyed else None,
        )
        request = handoff_signing_bytes(
            self.sender_id.instance,
            self.worker_id.instance,
            CASE.reference,
            "investigate",
            CASE.evidence.value,
        )
        self.task = self.handoff.assign(
            CASE,
            self.sender,
            self.worker,
            "investigate",
            signature=sign("PUB-SENDER", request) if signed_only else None,
        )

    def payload(self, result: str = RESULT, task: str | None = None) -> bytes:
        return result_signing_bytes(
            task or self.task,
            self.worker_id.instance,
            self.sender_id.instance,
            CASE.reference,
            result,
        )

    def complete(self, result: str = RESULT, **kw: object) -> None:
        self.handoff.complete(self.task, self.worker, result, **kw)  # type: ignore[arg-type]


def last(w: World) -> dict[str, object]:
    return w.handoff.audit[-1]


def test_a_keyed_worker_that_signs_its_result_is_accepted() -> None:
    w = World()
    w.complete(signature=sign("PUB-WORKER", w.payload()), source_check=lambda r: True)
    assert last(w)["outcome"] == "accepted"


def test_a_missing_signature_is_held_and_leaves_the_task_open_for_the_real_worker() -> None:
    w = World()
    with pytest.raises(Refused):
        w.complete(source_check=lambda r: True)
    assert (last(w)["outcome"], last(w)["disposition"]) == ("held", "HOLD")
    assert w.handoff.behaviour(w.worker_id.instance)["refusals"] == 1
    w.complete(signature=sign("PUB-WORKER", w.payload()), source_check=lambda r: True)
    assert last(w)["outcome"] == "accepted"


@pytest.mark.parametrize("what", ["result", "task", "key"])
def test_a_signature_does_not_carry_to_another_result_task_or_key(what: str) -> None:
    w = World()
    other = {
        "result": sign("PUB-WORKER", w.payload("something else")),
        "task": sign("PUB-WORKER", w.payload(task="another-task")),
        "key": sign("PUB-SOMEONE-ELSE", w.payload()),
    }[what]
    with pytest.raises(Refused):
        w.complete(signature=other, source_check=lambda r: True)


def test_a_request_signature_cannot_be_replayed_as_a_result_signature() -> None:
    w = World()
    request = handoff_signing_bytes(
        w.worker_id.instance,
        w.sender_id.instance,
        CASE.reference,
        "investigate",
        CASE.evidence.value,
    )
    with pytest.raises(Refused):
        w.complete(signature=sign("PUB-WORKER", request), source_check=lambda r: True)


def test_signed_only_refuses_an_unkeyed_worker() -> None:
    w = World(signed_only=True, keyed=False)
    with pytest.raises(Refused):
        w.complete(source_check=lambda r: True)


def test_an_unkeyed_worker_still_works_by_default() -> None:
    w = World(keyed=False)
    w.complete(source_check=lambda r: True)
    assert last(w)["outcome"] == "accepted"


def test_a_result_checked_against_its_source_is_recorded_as_validated() -> None:
    w = World(keyed=False)
    w.complete(source_check=lambda r: r == RESULT)
    assert last(w)["checked_against_source"] is True
    assert w.handoff.unvalidated_handoffs() == 0
    assert w.handoff.incidents == []


def test_an_unchecked_result_is_accepted_and_is_an_incident() -> None:
    w = World(keyed=False)
    w.complete()
    assert last(w)["outcome"] == "accepted"
    assert last(w)["checked_against_source"] is False
    assert w.handoff.unvalidated_handoffs() == 1
    (incident,) = w.handoff.incidents
    assert incident["assignment"] == w.task
    assert incident["policy"] == "POL-001 v0.12 section 8.9 items 2 and 3"


def test_a_result_that_fails_the_source_check_is_held_with_the_human_owner() -> None:
    w = World(keyed=False)
    with pytest.raises(Refused):
        w.complete("invented evidence", source_check=lambda r: r == RESULT)
    row = last(w)
    assert (row["outcome"], row["disposition"]) == ("held", "HOLD")
    assert row["fallback_owner"] == w.worker_id.owner
    assert row["checked_against_source"] is False
    assert w.handoff.behaviour(w.worker_id.instance)["refusals"] == 1
    assert w.handoff.incidents == []


def test_the_seal_covers_the_validation_flag() -> None:
    w = World(keyed=False)
    w.complete(source_check=lambda r: True)
    assert w.handoff.audit_intact()
    w.handoff.audit[-1]["checked_against_source"] = False
    assert not w.handoff.audit_intact()


@pytest.mark.parametrize("evidence", list(Evidence))
def test_the_demo_desk_checks_every_handoff_against_its_source(evidence: Evidence) -> None:
    d = Desk(SCOPE, lambda: NOW)
    d.run(Case("SIM-D", SCOPE, evidence))
    assert d.control.unvalidated_handoffs() == 0
    assert d.control.incidents == []
    completions = [r for r in d.control.audit if r["stage"] == "completion"]
    assert completions and all(r["checked_against_source"] for r in completions)
