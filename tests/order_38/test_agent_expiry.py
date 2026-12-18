"""ORDER PERMUTATIO-38, item 3: the agents view shows expiry as of a stated moment.

SIMULATOR, NO REAL MONEY, NOT A BANK.

Status was computed from the clock in the registry, so the SQL view could only say enrolled,
suspended or revoked. The snapshot now takes an as-of time, and ``status_as_of`` says
"expired" for an agent whose licence ended by then. Without an as-of time the column is NULL,
meaning unknown, never a guess.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from permutatio.kya import AgentMandate, Identity, Registry
from permutatio.ledger import EventStore
from permutatio.query import DEMO_AS_OF, EXAMPLES, QuerySession, demo_day, example

NOW = datetime(2027, 3, 3, 12, tzinfo=UTC)


def _identity(role: str, principal: str) -> Identity:
    return Identity(
        "SIM-" + role, "owner of " + role, principal, "Commercial / USD-EUR", role, "1",
        "SIM-trace/" + role, NOW + timedelta(hours=1), "SIM-operator/" + role, "rules-1",
        "none, rules only", "not applicable, rules only",
    )  # fmt: skip


def _store() -> EventStore:
    store = EventStore()
    registry = Registry(store=store)
    for role, who in (("reconciliation", "Talvane Bank"), ("investigations", "Talvane Bank")):
        registry.enroll(_identity(role, who), mandate=AgentMandate(frozenset({"observe"}), "A1"))
    registry.disable("SIM-investigations", "revoked", by="P-BOB")
    return store


def _rows(as_of: datetime | None) -> dict[str, tuple[str, str | None]]:
    res = QuerySession.snapshot(_store(), as_of=as_of).run(
        "SELECT instance, status, status_as_of FROM v_agents"
    )
    return {r[0]: (r[1], r[2]) for r in res.rows}


def test_before_the_licence_ends_an_agent_is_active() -> None:
    assert _rows(NOW + timedelta(minutes=30))["SIM-reconciliation"] == ("active", "active")


def test_at_and_after_the_licence_end_an_agent_is_expired() -> None:
    assert _rows(NOW + timedelta(hours=1))["SIM-reconciliation"][1] == "expired"
    assert _rows(NOW + timedelta(hours=5))["SIM-reconciliation"][1] == "expired"


def test_a_revoked_agent_stays_revoked_after_expiry() -> None:
    assert _rows(NOW + timedelta(hours=5))["SIM-investigations"] == ("revoked", "revoked")


def test_with_no_as_of_time_the_column_is_unknown() -> None:
    assert _rows(None)["SIM-reconciliation"] == ("active", None)


def test_an_as_of_time_without_a_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="time zone"):
        QuerySession.snapshot(EventStore(), as_of=datetime(2027, 3, 3, 12))  # noqa: DTZ001


def test_the_registry_agrees_with_the_view() -> None:
    store = EventStore()
    registry = Registry(store=store)
    identity = _identity("reconciliation", "Talvane Bank")
    registry.enroll(identity, mandate=AgentMandate(frozenset({"observe"}), "A1"))
    later = NOW + timedelta(hours=2)
    view = QuerySession.snapshot(store, as_of=later).run("SELECT status_as_of FROM v_agents")
    assert registry.status(identity, later) == view.rows[0][0] == "expired"


def test_the_demo_day_shows_agents_in_force_and_expired_later() -> None:
    store = demo_day().store
    now = QuerySession.snapshot(store, as_of=DEMO_AS_OF).run(
        "SELECT status_as_of FROM v_agents WHERE status = 'active'"
    )
    later = QuerySession.snapshot(store, as_of=DEMO_AS_OF + timedelta(days=1)).run(
        "SELECT status_as_of FROM v_agents WHERE status = 'active'"
    )
    assert now.rows and {r[0] for r in now.rows} == {"active"}
    assert {r[0] for r in later.rows} == {"expired"}


def test_the_worked_example_runs_with_the_demo_time() -> None:
    names = {e.name for e in EXAMPLES}
    assert "agents-in-force" in names
    res = QuerySession.snapshot(demo_day().store, as_of=DEMO_AS_OF).run(
        example("agents-in-force").sql
    )
    assert res.rows
