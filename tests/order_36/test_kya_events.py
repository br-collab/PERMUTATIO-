"""ORDER PERMUTATIO-36: the KYA register and the handoff audit are written to the event store.

SIMULATOR, NO REAL MONEY, NOT A BANK.

Until now the registry and the handoff audit were Python objects in memory: when the process
ended they were gone, and nothing could query them. With a store supplied, each enrolment,
disablement, mandate change, handoff record, refusal, alert, notice and incident becomes an
append-only event. No secret is written: not the credential token, not the sealing key.
Without a store nothing changes.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from permutatio.kya import AgentMandate, Handoff, Identity, Refused, Registry
from permutatio.ledger import EventStore
from permutatio.orchestration_demo import Case, Desk, Evidence
from permutatio.query import EXAMPLES, QuerySession, demo_day, example
from tests.approval_helpers import change_mandate

NOW = datetime(2027, 3, 3, 12, tzinfo=UTC)
SCOPE = "Commercial / USD-EUR"


def _identity(role: str, principal: str, name: str | None = None) -> Identity:
    return Identity(
        name or "SIM-" + role, "owner of " + role, principal, SCOPE, role, "1", "SIM-trace/" + role,
        NOW + timedelta(hours=1), "SIM-operator/" + role, "rules-1", "none, rules only",
        "not applicable, rules only",
    )  # fmt: skip


class Case1:
    reference = "SIM-CASE-1"
    scope = SCOPE
    client = "Corbel Packaging"

    class evidence:  # noqa: N801
        value = "request"


def _world(store: EventStore | None) -> tuple[Registry, Handoff, object, object]:
    registry = Registry(store=store)
    handoff = Handoff(registry, lambda: NOW, SCOPE, "Talvane Bank", store=store)
    a = registry.enroll(
        _identity("client treasury", "Corbel Packaging"),
        mandate=AgentMandate(frozenset({"observe"}), "A1"),
    )
    b = registry.enroll(
        _identity("reconciliation", "Talvane Bank"),
        mandate=AgentMandate(frozenset({"investigate"}), "A1"),
    )
    return registry, handoff, a, b


def _texts(store: EventStore) -> str:
    return " ".join(json.dumps(e.payload) for e in store.events())


def test_enrolment_is_recorded_without_any_secret() -> None:
    store = EventStore()
    registry, _, a, _b = _world(store)
    rows = store.events("KYA_ENROLLED")
    assert [r.payload["instance"] for r in rows] == ["SIM-client treasury", "SIM-reconciliation"]
    p = rows[0].payload
    assert p["role"] == "client treasury" and p["principal"] == "Corbel Packaging"
    assert p["mandate_tools"] == ["observe"] and p["autonomy"] == "A1"
    assert p["keyed"] is False and p["expires"] == (NOW + timedelta(hours=1)).isoformat()
    assert a.token not in _texts(store)  # type: ignore[attr-defined]
    assert registry.status  # the registry still works


def test_a_public_key_is_recorded_only_as_a_digest() -> None:
    store = EventStore()
    registry = Registry(store=store)
    key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPUBLICKEYMATERIALFORTESTSONLY synthetic"
    registry.enroll(
        _identity("FX pricing", "Talvane Bank"),
        mandate=AgentMandate(frozenset(), "A1"),
        public_key=key,
    )
    p = store.events("KYA_ENROLLED")[0].payload
    assert p["keyed"] is True and len(p["public_key_digest"]) == 64
    assert "AAAAC3NzaC1lZDI1NTE5" not in _texts(store)


def test_disablement_and_mandate_changes_are_recorded_with_the_people() -> None:
    store = EventStore()
    registry, _, _a, _b = _world(store)
    change_mandate(
        registry, "SIM-reconciliation",
        AgentMandate(frozenset({"investigate", "observe"}), "A2"), NOW,
    )  # fmt: skip
    registry.disable("SIM-reconciliation", "suspended", by="P-BOB")
    registry.disable("SIM-reconciliation", "revoked", by="P-ALICE")
    m = store.events("KYA_MANDATE_CHANGED")[0].payload
    assert (m["maker"], m["checker"]) == ("P-ALICE", "P-BOB")
    assert m["old"] == {"tools": ["investigate"], "autonomy": "A1"}
    assert m["new"] == {"tools": ["investigate", "observe"], "autonomy": "A2"}
    d = [(e.payload["status"], e.payload["by"]) for e in store.events("KYA_DISABLED")]
    assert d == [("suspended", "P-BOB"), ("revoked", "P-ALICE")]


def test_a_refused_change_writes_nothing() -> None:
    store = EventStore()
    registry, _, _a, _b = _world(store)
    before = len(store.events())
    with pytest.raises(ValueError):
        change_mandate(
            registry, "SIM-reconciliation", AgentMandate(frozenset(), "A1"), NOW,
            ("P-ALICE", "P-ALICE"),
        )  # fmt: skip
    with pytest.raises(ValueError):
        registry.disable("SIM-reconciliation", by="SIM-client treasury")
    assert len(store.events()) == before


def test_every_audit_record_is_an_event_and_the_chain_verifies_from_the_store_alone() -> None:
    store = EventStore()
    registry, handoff, a, b = _world(store)
    task = handoff.assign(Case1(), a, b, "observe")  # type: ignore[arg-type]
    handoff.complete(task, b, "ok", source_check=lambda t: t == "ok")  # type: ignore[arg-type]
    rows = store.events("KYA_HANDOFF")
    assert len(rows) == len(handoff.audit) == 2
    for event, record in zip(rows, handoff.audit, strict=True):
        want = json.loads(json.dumps(record, default=str))
        assert {k: event.payload[k] for k in want} == want
    previous = ""
    for event in rows:
        assert event.payload["prev_seal"] == previous
        previous = event.payload["seal"]
    assert handoff.audit_intact()


def test_the_sealing_key_is_never_written() -> None:
    store = EventStore()
    _, handoff, a, b = _world(store)
    task = handoff.assign(Case1(), a, b, "observe")  # type: ignore[arg-type]
    handoff.complete(task, b, "ok", source_check=lambda t: True)  # type: ignore[arg-type]
    assert handoff._seal_key.hex() not in _texts(store)  # noqa: SLF001
    assert b.token not in _texts(store)  # type: ignore[attr-defined]


def test_refusals_notices_and_incidents_are_recorded() -> None:
    store = EventStore()
    registry, handoff, a, b = _world(store)
    task = handoff.assign(Case1(), a, b, "observe")  # type: ignore[arg-type]
    handoff.complete(task, b, "unchecked")  # type: ignore[arg-type]  # no source check
    with pytest.raises(Refused):  # the reconciliation agent may not ask for "observe"
        handoff.assign(Case1(), b, a, "observe")  # type: ignore[arg-type]
    with pytest.raises(Refused):
        handoff.assign(Case1(), a, b, "observe")  # type: ignore[arg-type]
    assert len(store.events("KYA_REFUSAL")) == sum(
        c["refusals"]
        for c in (handoff.behaviour(i) for i in ("SIM-client treasury", "SIM-reconciliation"))
    )
    assert len(store.events("KYA_NOTICE")) == len(handoff.notices) == 1
    assert len(store.events("KYA_INCIDENT")) == len(handoff.incidents) == 1
    assert registry is not None


def test_alerts_are_recorded() -> None:
    store = EventStore()
    registry = Registry(store=store)
    handoff = Handoff(
        registry, lambda: NOW, SCOPE, "Talvane Bank", alert_after=1,
        alert_window=timedelta(hours=1), store=store,
    )  # fmt: skip
    a = registry.enroll(_identity("client treasury", "Corbel Packaging"),
                        mandate=AgentMandate(frozenset({"observe"}), "A1"))  # fmt: skip
    b = registry.enroll(_identity("reconciliation", "Talvane Bank"),
                        mandate=AgentMandate(frozenset(), "A1"))  # fmt: skip
    with pytest.raises(Refused):
        handoff.assign(Case1(), b, a, "observe")  # type: ignore[arg-type]
    assert len(store.events("KYA_ALERT")) == len(handoff.alerts) == 1


def test_two_handoffs_on_one_store_do_not_collide() -> None:
    store = EventStore()
    registry = Registry(store=store)
    a = registry.enroll(_identity("client treasury", "Corbel Packaging"),
                        mandate=AgentMandate(frozenset({"observe"}), "A1"))  # fmt: skip
    b = registry.enroll(_identity("reconciliation", "Talvane Bank"),
                        mandate=AgentMandate(frozenset(), "A1"))  # fmt: skip
    one = Handoff(registry, lambda: NOW, SCOPE, "Talvane Bank", store=store)
    two = Handoff(registry, lambda: NOW, SCOPE, "Talvane Bank", store=store)
    one.assign(Case1(), a, b, "observe")  # type: ignore[arg-type]
    two.assign(Case1(), a, b, "observe")  # type: ignore[arg-type]
    assert len(store.events("KYA_HANDOFF")) == 2


def test_with_no_store_nothing_changes() -> None:
    registry, handoff, a, b = _world(None)
    task = handoff.assign(Case1(), a, b, "observe")  # type: ignore[arg-type]
    handoff.complete(task, b, "ok", source_check=lambda t: True)  # type: ignore[arg-type]
    assert len(handoff.audit) == 2 and registry.mandate_of("SIM-reconciliation").autonomy == "A1"


def test_the_desk_can_write_to_a_store() -> None:
    store = EventStore()
    desk = Desk(SCOPE, store=store)
    desk.run(Case("SIM-CASE-9", SCOPE, Evidence.CLEARER_RECEIPT_MISSING))
    assert len(store.events("KYA_ENROLLED")) == 3
    assert store.events("KYA_HANDOFF")


# ---- the query layer -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def session() -> QuerySession:
    return QuerySession.snapshot(demo_day().store)


def test_agents_view_shows_current_status_and_who_disabled(session: QuerySession) -> None:
    rows = {
        r[0]: r[1:]
        for r in session.run("SELECT instance, status, disabled_by, autonomy FROM v_agents").rows
    }
    assert rows
    assert any(v[0] == "revoked" and v[1] for v in rows.values())
    assert any(v[0] == "active" and v[1] is None for v in rows.values())


def test_handoffs_view_matches_the_events(session: QuerySession) -> None:
    res = session.run("SELECT COUNT(*) FROM v_agent_handoffs")
    store = demo_day().store
    assert res.rows[0][0] == len(store.events("KYA_HANDOFF")) > 0


def test_the_unvalidated_finder_agrees_with_the_handoffs_own_count() -> None:
    store = EventStore()
    _, handoff, a, b = _world(store)
    task = handoff.assign(Case1(), a, b, "observe")  # type: ignore[arg-type]
    handoff.complete(task, b, "unchecked")  # type: ignore[arg-type]
    rows = QuerySession.snapshot(store).run(example("unvalidated-handoffs").sql).rows
    assert len(rows) == handoff.unvalidated_handoffs() == 1


def test_every_new_example_runs_and_the_demo_day_has_no_unvalidated_handoff(
    session: QuerySession,
) -> None:
    names = {"agents", "agent-handoffs", "agent-refusals", "agent-mandate-changes",
             "unvalidated-handoffs"}  # fmt: skip
    assert names <= {e.name for e in EXAMPLES}
    for name in names:
        rows = session.run(example(name).sql).rows
        assert bool(rows) == (not example(name).expect_empty), name
