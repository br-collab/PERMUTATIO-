"""ORDER PERMUTATIO-18: cryptographic authentication for internal agents (charter 8.8 rule 4).

SIMULATOR, NO REAL MONEY, NOT A BANK.

The logic tests use a stand-in verifier so they run anywhere. One end-to-end test uses the real
`ssh-keygen`, as `tests/test_signed_payment.py` does. It is skipped on a machine without the
tool and is never skipped in continuous integration, where a missing tool is a failure.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from permutatio.kya import (
    SIGNING_NAMESPACE,
    AgentMandate,
    Credential,
    Handoff,
    Identity,
    Refused,
    Registry,
    handoff_signing_bytes,
    ssh_verify,
)
from permutatio.orchestration_demo import Case, Evidence

NOW = datetime(2027, 1, 1, tzinfo=UTC)
SCOPE = "commercial"
ASK = AgentMandate(frozenset({"quote FX", "observe"}), "A1")
NO_ACTION = AgentMandate(frozenset(), "A1")
CASE = Case("SIM-1", SCOPE, Evidence.FED_ACCEPTANCE_CONFIRMED)


def stand_in(public_key: str, payload: bytes, signature: str) -> bool:
    return signature == f"signed:{public_key}:{sha256(payload).hexdigest()}"


def sign(public_key: str, payload: bytes) -> str:
    return f"signed:{public_key}:{sha256(payload).hexdigest()}"


def identity(role: str, principal: str, instance: str | None = None) -> Identity:
    return Identity(
        instance or "SIM-" + role,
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
    def __init__(self, *, signed_only: bool = False, keyed: bool = True) -> None:
        self.registry = Registry(verifier=stand_in)
        self.handoff = Handoff(
            self.registry, lambda: NOW, SCOPE, "Talvane Bank", signed_only=signed_only
        )
        self.sender_id = identity("client treasury", "Corbel Packaging")
        self.recipient_id = identity("FX pricing", "Talvane Bank")
        self.sender = self.registry.enroll(
            self.sender_id, mandate=ASK, public_key="PUB-SENDER" if keyed else None
        )
        self.recipient = self.registry.enroll(self.recipient_id, mandate=NO_ACTION)

    def payload(self, task: str = "quote FX", case: Case = CASE) -> bytes:
        return handoff_signing_bytes(
            self.sender_id.instance, self.recipient_id.instance, case.reference, task,
            case.evidence.value,
        )  # fmt: skip

    def assign(self, task: str = "quote FX", signature: str | None = None) -> str:
        return self.handoff.assign(CASE, self.sender, self.recipient, task, signature=signature)


def last(world: World) -> dict[str, object]:
    return world.handoff.audit[-1]


def test_a_correct_signature_by_the_enrolled_key_is_accepted() -> None:
    world = World()
    task_id = world.assign(signature=sign("PUB-SENDER", world.payload()))
    assert task_id
    assert last(world)["outcome"] == "assigned"


def test_a_keyed_agent_must_sign_even_when_signing_is_not_required_of_everyone() -> None:
    world = World(signed_only=False)
    with pytest.raises(Refused):
        world.assign(signature=None)
    assert last(world)["outcome"] == "held"
    assert last(world)["disposition"] == "HOLD"


@pytest.mark.parametrize(
    "changed",
    ["task", "case reference", "evidence"],
)
def test_a_signature_does_not_carry_to_a_changed_request(changed: str) -> None:
    world = World()
    signed = sign("PUB-SENDER", world.payload())
    if changed == "task":
        with pytest.raises(Refused):
            world.assign("observe", signature=signed)
    else:
        different = next(e for e in Evidence if e is not CASE.evidence)
        other = (
            replace(CASE, reference="SIM-2")
            if changed == "case reference"
            else replace(CASE, evidence=different)
        )
        with pytest.raises(Refused):
            world.handoff.assign(other, world.sender, world.recipient, "quote FX", signature=signed)
    assert world.handoff.behaviour(world.sender_id.instance)["refusals"] == 1


def test_a_signature_made_with_another_key_is_refused() -> None:
    world = World()
    with pytest.raises(Refused):
        world.assign(signature=sign("PUB-SOMEONE-ELSE", world.payload()))


def test_a_stolen_bearer_token_alone_is_not_enough_for_a_keyed_agent() -> None:
    """Rule 4: the token authenticates the host's handle, the key authenticates the agent."""
    world = World()
    stolen = Credential(world.sender.instance, world.sender.token)
    with pytest.raises(Refused):
        world.handoff.assign(CASE, stolen, world.recipient, "quote FX")
    assert world.handoff.behaviour(world.sender_id.instance)["refusals"] == 1


def test_signed_only_refuses_an_agent_with_no_key() -> None:
    world = World(signed_only=True, keyed=False)
    with pytest.raises(Refused):
        world.assign()


def test_by_default_an_agent_with_no_key_still_works() -> None:
    world = World(signed_only=False, keyed=False)
    assert world.assign()


def test_out_of_mandate_stays_block_whatever_the_signature_says() -> None:
    world = World()
    with pytest.raises(Refused):
        world.assign("investigate", signature="not a signature")
    assert last(world)["outcome"] == "blocked"
    assert last(world)["disposition"] == "BLOCK"


def test_a_blank_or_reused_public_key_cannot_enroll() -> None:
    registry = Registry(verifier=stand_in)
    registry.enroll(
        identity("client treasury", "Corbel Packaging"), mandate=ASK, public_key="PUB-A"
    )
    with pytest.raises(ValueError):
        registry.enroll(
            identity("FX pricing", "Talvane Bank"), mandate=NO_ACTION, public_key="PUB-A"
        )
    with pytest.raises(ValueError):
        registry.enroll(
            identity("reconciliation", "Talvane Bank"), mandate=NO_ACTION, public_key="  "
        )


def test_the_signed_bytes_name_the_namespace_and_every_field() -> None:
    payload = handoff_signing_bytes("A", "B", "C", "D", "E").decode()
    assert SIGNING_NAMESPACE in payload
    for field in ("sender", "recipient", "case", "task", "evidence_digest"):
        assert f'"{field}"' in payload


def test_a_revoked_keyed_agent_is_held_even_with_a_valid_signature() -> None:
    world = World()
    world.registry.disable(world.sender_id.instance, by="client treasurer")
    with pytest.raises(Refused):
        world.assign(signature=sign("PUB-SENDER", world.payload()))
    assert last(world)["outcome"] == "held"


@pytest.mark.skipif(
    shutil.which("ssh-keygen") is None and not os.environ.get("CI"),
    reason="ssh-keygen is not installed here. Continuous integration must run this test.",
)
def test_the_real_verifier_accepts_a_genuine_signature_and_refuses_a_forged_one(
    tmp_path: Path,
) -> None:
    key = tmp_path / "agent"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    other = tmp_path / "other"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(other)], check=True)
    public = " ".join(key.with_suffix(".pub").read_text().split()[:2])
    registry = Registry(verifier=ssh_verify)
    handoff = Handoff(registry, lambda: NOW, SCOPE, "Talvane Bank")
    sender_id = identity("client treasury", "Corbel Packaging")
    recipient_id = identity("FX pricing", "Talvane Bank")
    sender = registry.enroll(sender_id, mandate=ASK, public_key=public)
    recipient = registry.enroll(recipient_id, mandate=NO_ACTION)

    def signed(path: Path, task: str) -> str:
        payload = handoff_signing_bytes(
            sender_id.instance, recipient_id.instance, CASE.reference, task, CASE.evidence.value
        )
        return subprocess.run(
            ["ssh-keygen", "-Y", "sign", "-f", str(path), "-n", SIGNING_NAMESPACE],
            input=payload,
            capture_output=True,
            check=True,
        ).stdout.decode()

    assert handoff.assign(CASE, sender, recipient, "quote FX", signature=signed(key, "quote FX"))
    with pytest.raises(Refused):
        handoff.assign(CASE, sender, recipient, "quote FX", signature=signed(other, "quote FX"))
    with pytest.raises(Refused):
        handoff.assign(CASE, sender, recipient, "observe", signature=signed(key, "quote FX"))
