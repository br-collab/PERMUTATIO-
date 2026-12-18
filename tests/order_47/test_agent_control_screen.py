"""ORDER PERMUTATIO-47: the bank's screen shows the agent control plane.

Alerts, notices, quarantine and key rotation (orders 43 to 46) were in the event store and
the query layer but not on PRAETORIUM. These tests hold the screen to the store: every
figure comes from recorded events, nothing is retyped, nothing is a control, and the live
query view agrees with the read-only replica about who is quarantined.
"""

from __future__ import annotations

import importlib.util
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from permutatio import SIMULATOR_MARKER, query
from permutatio.kya import AgentMandate, Identity, Registry
from permutatio.ledger import EventStore
from permutatio.registry_replica import RegistryReplica

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "ui"
T0 = datetime(2027, 3, 1, 12, tzinfo=UTC)
AS_OF = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)


def _exporter():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "export_snapshot", ROOT / "scripts" / "export_snapshot.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _registry() -> tuple[Registry, EventStore]:
    store = EventStore()
    reg = Registry(verifier=lambda k, p, s: s == "sig:" + k, store=store)
    for name in ("SIM-a", "SIM-b"):
        ident = Identity(
            name, "o", "Corbel", "Commercial", "a", "1", "t", T0 + timedelta(days=400), "op", "r",
            "n", "n",
        )  # fmt: skip
        reg.enroll(ident, mandate=AgentMandate(frozenset({"observe"}), "A1"))
    return reg, store


def _status(store: EventStore) -> dict[str, str]:
    session = query.QuerySession.snapshot(store, as_of=AS_OF)
    rows = session.run("SELECT instance, status FROM v_agents").rows
    return {r[0]: r[1] for r in rows}


# ---- the query layer tells the truth about quarantine -----------------------------------
def test_a_quarantined_agent_is_not_listed_as_active() -> None:
    reg, store = _registry()
    reg.quarantine("SIM-a", T0 + timedelta(hours=1), "KYAM-02")
    status = _status(store)
    assert status["SIM-a"] == "quarantined"
    assert status["SIM-b"] == "active"


def test_a_human_disable_after_quarantine_wins() -> None:
    reg, store = _registry()
    reg.quarantine("SIM-a", T0 + timedelta(hours=1), "KYAM-02")
    reg.disable("SIM-a", "revoked", by="P-BOB")
    assert _status(store)["SIM-a"] == "revoked"


def test_the_view_and_the_replica_agree_on_every_agent() -> None:
    reg, store = _registry()
    reg.quarantine("SIM-a", T0 + timedelta(hours=1), "KYAM-02")
    reg.disable("SIM-b", "suspended", by="P-ALICE")
    replica = RegistryReplica.from_events(store.events())
    view = _status(store)
    assert {a.instance for a in replica.agents()} == set(view)
    for agent in replica.agents():
        assert view[agent.instance] == agent.status, agent.instance


def test_quarantines_are_queryable_with_when_and_why() -> None:
    reg, store = _registry()
    reg.quarantine("SIM-a", T0 + timedelta(hours=1), "KYAM-02")
    rows = (
        query.QuerySession.snapshot(store, as_of=AS_OF)
        .run("SELECT instance, reason_id FROM v_agent_quarantines")
        .rows
    )
    assert list(rows) == [("SIM-a", "KYAM-02")]


# ---- the snapshot carries the control plane, computed from the store --------------------
def test_snapshot_holds_the_agent_control_plane_from_the_demo_day() -> None:
    snap = json.loads(json.dumps(_exporter().build(), sort_keys=True))
    ctl = snap["agent_control"]
    agents = {a["instance"]: a for a in ctl["agents"]}
    assert set(agents) == {
        "SIM-client treasury", "SIM-reconciliation", "SIM-investigations", "SIM-fx-quoter",
    }  # fmt: skip
    inv = agents["SIM-investigations"]
    assert inv["status"] == "revoked" and inv["disabled_by"] == "P-BOB"
    assert inv["quarantined_at"] and inv["quarantine_reason"] == "KYAM-02"
    from permutatio.release import RuleRegister

    assert inv["quarantine_reason_text"] == RuleRegister.load().reasons["KYAM-02"].template
    fx = agents["SIM-fx-quoter"]
    assert fx["key"]["version"] == 2 and fx["key"]["rotations"] == 1
    assert agents["SIM-client treasury"]["key"] is None
    assert [a["alert_id"] for a in ctl["alerts"]] == ["ALERT-MANDATE"]
    assert [r["reason"] for r in ctl["rotations"]] == ["SCHEDULED"]


def test_notices_show_open_overdue_and_acknowledged() -> None:
    ctl = _exporter().build()["agent_control"]
    by_kind = {n["kind"]: n for n in ctl["notices"]}
    assert by_kind["ALERT"]["state"] == "ACKNOWLEDGED ON TIME"
    assert by_kind["ALERT"]["acknowledged_by"] == "P-ALICE"
    breach = by_kind["MANDATE_BREACH"]
    assert breach["state"] == "OVERDUE" and breach["overdue"] is True
    assert breach["severity"] == "CRITICAL" and breach["due"] > breach["raised_at"]
    assert ctl["counts"]["open_notices"] == 1 and ctl["counts"]["overdue_notices"] == 1


def test_no_key_and_no_secret_reaches_the_screen_data() -> None:
    text = json.dumps(_exporter().build()["agent_control"])
    assert "SIM-PUBKEY" not in text
    assert not re.search(r"secret|private", text, re.I)


def test_the_export_is_deterministic() -> None:
    mod = _exporter()
    first = json.dumps(mod.build()["agent_control"], sort_keys=True)
    second = json.dumps(mod.build()["agent_control"], sort_keys=True)
    assert first == second


def test_the_client_file_never_carries_the_control_plane() -> None:
    mod = _exporter()
    client = mod.client_view(mod.build())
    assert "agent_control" not in json.dumps(client)


# ---- the screen is read only -------------------------------------------------------------
def _panel() -> str:
    page = (UI / "praetorium.html").read_text(encoding="utf-8")
    assert 'id="agents-sec"' in page, "the agent control plane panel is missing"
    return page.split('id="agents-sec"', 1)[1].split("</section>", 1)[0]


def test_the_panel_reads_the_snapshot_and_has_no_controls() -> None:
    panel = _panel()
    for control in ("<button", "<input", "<select", "<form", "onclick"):
        assert control not in panel
    page = (UI / "praetorium.html").read_text(encoding="utf-8")
    assert "S.agent_control" in page


def test_the_panel_says_who_acts_and_that_the_screen_cannot() -> None:
    panel = _panel()
    assert "read only" in panel.lower()
    assert "bank person" in panel.lower()


def test_the_nav_links_to_the_panel_and_the_marker_stays() -> None:
    page = (UI / "praetorium.html").read_text(encoding="utf-8")
    assert 'href="#agents-sec"' in page
    assert SIMULATOR_MARKER in page
