"""ORDER PERMUTATIO-42: a read-only replica of the agent registry, rebuilt from events.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import ast
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from permutatio.errors import PermutatioError
from permutatio.kya import AgentMandate, Identity, Registry
from permutatio.ledger import EventStore
from permutatio.registry_replica import RegistryReplica
from tests.approval_helpers import change_mandate, stand_in_verify

NOW = datetime(2027, 3, 3, 12, tzinfo=UTC)
SRC = Path(__file__).resolve().parents[2] / "permutatio"


def _identity(role: str, hours: int = 1) -> Identity:
    return Identity(
        "SIM-" + role, "owner of " + role, "Corbel Packaging", "Commercial", role, "1",
        "SIM-trace/" + role, NOW + timedelta(hours=hours), "SIM-operator", "rules-1",
        "none, rules only", "not applicable, rules only",
    )  # fmt: skip


def _world() -> tuple[Registry, EventStore]:
    store = EventStore()
    reg = Registry(verifier=stand_in_verify, store=store)
    reg.enroll(_identity("a"), mandate=AgentMandate(frozenset({"observe"}), "A1"), public_key="K-A")
    reg.enroll(_identity("b", hours=2), mandate=AgentMandate(frozenset({"investigate"}), "A1"))
    reg.enroll(_identity("c"), mandate=AgentMandate(frozenset({"observe"}), "A1"))
    change_mandate(reg, "SIM-b", AgentMandate(frozenset({"investigate", "observe"}), "A2"), NOW)
    reg.disable("SIM-a", "suspended", by="P-ALICE")
    reg.disable("SIM-c", "revoked", by="P-BOB")
    return reg, store


def test_the_replica_matches_the_live_registry_for_every_agent_and_time() -> None:
    reg, store = _world()
    replica = RegistryReplica.from_events(store.events())
    for instance in ("SIM-a", "SIM-b", "SIM-c"):
        identity = reg._entries[instance][0]
        for now in (NOW, NOW + timedelta(hours=1, minutes=30), NOW + timedelta(hours=3)):
            assert replica.status_at(instance, now) == reg.status(identity, now)
        mandate = reg.mandate_of(instance)
        got = replica.agent(instance)
        assert got is not None
        assert (got.tools, got.autonomy) == (mandate.tools, mandate.autonomy)
        assert got.disabled_by == reg.disabled_by(instance)


def test_the_replica_records_changes_and_who_disabled() -> None:
    _, store = _world()
    replica = RegistryReplica.from_events(store.events())
    b = replica.agent("SIM-b")
    assert b is not None and b.mandate_changes == 1 and b.autonomy == "A2"
    c = replica.agent("SIM-c")
    assert c is not None and c.status == "revoked" and c.disabled_by == "P-BOB"


def test_up_to_a_sequence_shows_the_register_as_it_was() -> None:
    _, store = _world()
    events = store.events()
    disabled = next(e for e in events if e.kind == "KYA_DISABLED")
    before = RegistryReplica.from_events(events, up_to_seq=disabled.seq - 1)
    after = RegistryReplica.from_events(events)
    a_before, a_after = before.agent("SIM-a"), after.agent("SIM-a")
    assert a_before is not None and a_after is not None
    assert a_before.status == "active" and a_after.status == "suspended"
    assert before.last_seq < after.last_seq


def test_no_secret_is_in_the_replica() -> None:
    _, store = _world()
    replica = RegistryReplica.from_events(store.events())
    text = json.dumps([a.__dict__ for a in replica.agents()], default=str)
    assert "K-A" not in text
    a = replica.agent("SIM-a")
    assert a is not None and a.keyed and a.public_key_digest and a.public_key_digest != "K-A"


def test_the_replica_cannot_be_changed_and_cannot_write() -> None:
    _, store = _world()
    replica = RegistryReplica.from_events(store.events())
    a = replica.agent("SIM-a")
    assert a is not None
    with pytest.raises(AttributeError):
        a.status = "active"  # type: ignore[misc]
    before = len(store.events())
    RegistryReplica.from_events(store.events())
    assert len(store.events()) == before
    # it is built from events, never from a store handle
    tree = ast.parse((SRC / "registry_replica.py").read_text(encoding="utf-8"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert "EventStore" not in names and "append" not in {
        n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
    }


def test_no_decision_module_consults_the_replica() -> None:
    allowed = {"registry_replica.py"}
    for path in SRC.rglob("*.py"):
        if path.name in allowed:
            continue
        text = path.read_text(encoding="utf-8")
        assert "registry_replica" not in text, f"{path.name} must not use the replica"


def test_a_disable_before_enrolment_is_refused() -> None:
    _, store = _world()
    events = [e for e in store.events() if e.kind != "KYA_ENROLLED"]
    with pytest.raises(PermutatioError, match="before it was enrolled"):
        RegistryReplica.from_events(events)


def test_two_registries_in_the_events_must_be_named() -> None:
    _, store = _world()
    reg2 = Registry(store=store)
    reg2.enroll(_identity("z"), mandate=AgentMandate(frozenset({"observe"}), "A1"))
    with pytest.raises(PermutatioError, match="name one"):
        RegistryReplica.from_events(store.events())
    one = RegistryReplica.from_events(store.events(), registry=reg2.id)
    assert [a.instance for a in one.agents()] == ["SIM-z"]
