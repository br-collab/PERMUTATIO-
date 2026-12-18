"""ORDER PERMUTATIO-17: the Know Your Agent control plane against charter 8.8.

SIMULATOR, NO REAL MONEY, NOT A BANK.

Each test names the charter row or rule it holds the code to. The charter is
`docs/governance/PERMUTATIO-POL-001-v0_12.md`, section 8.8.
"""

from __future__ import annotations

import dataclasses
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from permutatio.kya import AgentMandate, Credential, Handoff, Identity, Refused, Registry
from permutatio.orchestration_demo import Case, Desk, Evidence, investigate
from permutatio.rails import Disposition

CHARTER = Path(__file__).resolve().parents[2] / "docs/governance/PERMUTATIO-POL-001-v0_12.md"
START = datetime(2027, 1, 1, tzinfo=UTC)
POLICY_RULE_1 = "POL-001 v0.12 section 8.8 rule 1"
POLICY_RULE_6 = "POL-001 v0.12 section 8.8 rule 6"


NO_ACTION = AgentMandate(frozenset(), "A1")


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


def make_desk() -> tuple[Desk, Clock]:
    clock = Clock()
    return Desk("commercial", clock), clock


def case() -> Case:
    return Case("SIM-1", "commercial", Evidence.FED_ACCEPTANCE_CONFIRMED)


def identity_of(desk: Desk, role: str) -> Identity:
    return desk.registry.authenticate(desk.workers[role])


# 8.8 register: Identity, Principal, Operator, AgentMandate, Model, Revocation, Evidence


def charter_register_fields() -> list[str]:
    lines = CHARTER.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("### 8.8 Know Your Agent"))
    fields: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("**Rules:**"):
            break
        if line.startswith("|") and not line.startswith(("| Field", "|---")):
            fields.append(line.strip("| ").split("|")[0].strip())
    return fields


def test_the_charter_still_lists_the_seven_register_fields() -> None:
    expected = ["Identity", "Principal", "Operator", "Mandate", "Model", "Revocation", "Evidence"]
    assert charter_register_fields() == expected


def test_identity_carries_operator_and_model_rows() -> None:
    names = {f.name for f in dataclasses.fields(Identity)}
    assert {"operator", "model_version", "prompt_version", "validation_status"} <= names


@pytest.mark.parametrize(
    "name", ["operator", "model_version", "prompt_version", "validation_status"]
)
def test_an_agent_with_a_blank_register_field_cannot_enroll(name: str) -> None:
    desk, _ = make_desk()
    good = identity_of(desk, "reconciliation")
    for blank in ("", "   "):
        with pytest.raises(ValueError):
            Registry().enroll(replace(good, **{name: blank}), mandate=NO_ACTION)
    assert Registry().enroll(good, mandate=NO_ACTION).instance == good.instance


# 8.8 Revocation row: the client and the bank can each revoke, effective immediately


def test_a_revocation_records_who_did_it() -> None:
    desk, _ = make_desk()
    worker = desk.workers["investigations"]
    with pytest.raises(TypeError):
        desk.registry.disable(worker.instance)  # type: ignore[call-arg]
    desk.registry.disable(worker.instance, by="payments operations lead")
    assert desk.registry.disabled_by(worker.instance) == "payments operations lead"
    with pytest.raises(ValueError, match="terminal"):
        desk.registry.disable(worker.instance, by="payments operations lead")


def test_an_agent_cannot_revoke_an_agent() -> None:
    desk, _ = make_desk()
    sender, worker = desk.workers["reconciliation"], desk.workers["investigations"]
    for actor in (sender.instance, worker.instance):
        with pytest.raises(ValueError, match="person"):
            desk.registry.disable(worker.instance, by=actor)
    assert desk.registry.disabled_by(worker.instance) is None
    assert desk.registry.status(identity_of(desk, "investigations"), START) == "active"


# 8.8 rule 1: no mandate, no action. BLOCK, logged, the principal told on a separate channel


def test_out_of_mandate_is_blocked_logged_and_the_principal_is_told() -> None:
    desk, _ = make_desk()
    client, recon = desk.workers["client treasury"], desk.workers["reconciliation"]
    with pytest.raises(Refused, match="^HOLD$"):  # the agent is never told why
        desk.control.assign(case(), client, recon, "release")
    (row,) = desk.control.audit
    assert (row["outcome"], row["disposition"]) == ("blocked", "BLOCK")
    (notice,) = desk.control.notices
    assert notice["to"] == "Corbel Packaging"
    assert notice["channel"] == "separate from the agent channel"
    assert notice["disposition"] == "BLOCK"
    assert notice["instance"] == identity_of(desk, "client treasury").instance
    assert notice["policy"] == POLICY_RULE_1


def test_a_revoked_agent_is_held_not_blocked_and_nobody_is_notified() -> None:
    desk, _ = make_desk()
    sender, worker = desk.workers["reconciliation"], desk.workers["investigations"]
    task = desk.control.assign(case(), sender, worker, "investigate")
    desk.registry.disable(worker.instance, by="payments operations lead")
    with pytest.raises(Refused, match="^HOLD$"):
        desk.control.complete(task, worker, investigate(case()))
    before, after = desk.control.audit
    assert (before["disposition"], after["disposition"]) == ("PASS", "HOLD")
    assert after["recipient"]["disabled_by"] == "payments operations lead"  # type: ignore[index]
    assert desk.control.notices == []


def test_audit_dispositions_use_the_charter_vocabulary() -> None:
    desk, _ = make_desk()
    desk.run(case())
    with pytest.raises(Refused):
        desk.control.assign(
            case(), desk.workers["client treasury"], desk.workers["reconciliation"], "x"
        )
    allowed = {d.value for d in Disposition}
    seen = {row["disposition"] for row in desk.control.audit}
    assert seen == {"PASS", "BLOCK"} and seen <= allowed


# 8.8 Evidence row: a signed trace


def test_the_audit_is_sealed_and_a_changed_record_is_detected() -> None:
    desk, _ = make_desk()
    desk.run(case())
    log = desk.control.audit
    assert len(log) == 4 and desk.control.audit_intact()
    assert log[0]["prev_seal"] == "" and log[1]["prev_seal"] == log[0]["seal"]
    log[2]["task"] = "release"
    assert not desk.control.audit_intact()


def test_removing_a_record_from_the_middle_is_detected() -> None:
    desk, _ = make_desk()
    desk.run(case())
    del desk.control.audit[1]
    assert not desk.control.audit_intact()


def test_the_sealing_key_never_appears_in_the_record() -> None:
    desk, _ = make_desk()
    desk.run(case())
    key = desk.control._seal_key  # noqa: SLF001
    assert key.hex() not in repr(desk.control.audit) and key.decode("latin-1") not in repr(
        desk.control.audit
    )
    other, _ = make_desk()
    other.run(case())
    assert other.control.audit[0]["seal"] != desk.control.audit[0]["seal"]


# 8.8 rule 6: behaviour is monitored per agent, and a spike in refusals is an alert


def refuse(desk: Desk, times: int, clock: Clock, gap: timedelta) -> None:
    for _ in range(times):
        with pytest.raises(Refused):
            desk.control.assign(
                case(), desk.workers["client treasury"], desk.workers["reconciliation"], "release"
            )
        clock.now += gap


def handoff_with_alert(desk: Desk, clock: Clock, after: int | None, window: timedelta) -> Handoff:
    return Handoff(
        desk.registry, clock, desk.scope, "Talvane Bank", alert_after=after, alert_window=window
    )


def test_behaviour_is_counted_per_agent() -> None:
    desk, _ = make_desk()
    desk.run(case())
    recon = identity_of(desk, "reconciliation").instance
    invest = identity_of(desk, "investigations").instance
    assert desk.control.behaviour(recon) == {"requests": 1, "completions": 1, "refusals": 0}
    assert desk.control.behaviour(invest) == {"requests": 0, "completions": 1, "refusals": 0}
    refuse(desk, 2, desk.control.clock, timedelta(0))  # type: ignore[arg-type]
    client = identity_of(desk, "client treasury").instance
    assert desk.control.behaviour(client)["refusals"] == 2


def test_a_spike_of_refusals_inside_the_window_raises_an_alert() -> None:
    desk, clock = make_desk()
    control = handoff_with_alert(desk, clock, 3, timedelta(minutes=10))
    desk.control = control
    refuse(desk, 2, clock, timedelta(minutes=1))
    assert control.alerts == []
    refuse(desk, 1, clock, timedelta(minutes=1))
    (alert,) = control.alerts
    assert alert["instance"] == identity_of(desk, "client treasury").instance
    assert alert["refusals"] == 3 and alert["policy"] == POLICY_RULE_6


def test_refusals_spread_beyond_the_window_raise_no_alert() -> None:
    desk, clock = make_desk()
    desk.control = handoff_with_alert(desk, clock, 3, timedelta(minutes=10))
    refuse(desk, 4, clock, timedelta(minutes=30))
    assert desk.control.alerts == []


def test_no_threshold_is_invented() -> None:
    desk, clock = make_desk()
    assert desk.control.alert_after is None  # the owner sets it (D22)
    refuse(desk, 10, clock, timedelta(seconds=1))
    assert desk.control.alerts == []
    assert desk.control.behaviour(identity_of(desk, "client treasury").instance)["refusals"] == 10


def test_a_credential_that_does_not_authenticate_is_refused_and_not_counted_against_anyone() -> (
    None
):
    desk, _ = make_desk()
    victim = identity_of(desk, "reconciliation").instance
    fake = Credential(victim, "not the token")
    with pytest.raises(Refused):
        desk.control.assign(case(), fake, desk.workers["investigations"], "investigate")
    assert desk.control.behaviour(victim)["refusals"] == 0
