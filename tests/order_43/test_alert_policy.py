"""ORDER PERMUTATIO-43: the refusal alert policy (decision D22).

SIMULATOR, NO REAL MONEY, NOT A BANK.

Charter 8.8 rule 6: a spike in refused attempts is itself an alert. The numbers are data
(data/alert_policy.json), each with the basis it rests on.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from permutatio.alert_policy import AlertPolicy, AlertTracker
from permutatio.errors import PermutatioError
from permutatio.kya import Refused
from permutatio.ledger import EventStore
from permutatio.orchestration_demo import Case, Desk, Evidence
from permutatio.query import QuerySession, demo_day, example
from permutatio.refdata import DEFAULT_DATA_DIR

T0 = datetime(2027, 3, 3, 12, tzinfo=UTC)
POLICY = AlertPolicy.load()


def _rule(rule_id: str):  # type: ignore[no-untyped-def]
    return next(r for r in POLICY.rules if r.id == rule_id)


def test_every_rule_has_a_basis_a_route_and_sane_numbers() -> None:
    assert len(POLICY.rules) == 6
    for r in POLICY.rules:
        assert r.basis.strip() and r.route.strip()
        assert r.count >= 1 and r.window > timedelta(0)


def test_every_rule_code_is_a_registered_kya_rule_or_the_wildcard() -> None:
    rules = json.loads((DEFAULT_DATA_DIR / "rules.json").read_text(encoding="utf-8"))
    kya = {r["code"] for r in rules["rules"] if r.get("family") == "kya"}
    for r in POLICY.rules:
        assert r.rule_codes <= kya | {"*"}, r.id


def test_the_authentication_alert_fires_before_the_pci_ceiling_of_ten() -> None:
    assert _rule("ALERT-SIGNATURE").count < 10


def test_a_mandate_breach_alerts_every_time() -> None:
    t = AlertTracker(POLICY)
    for i in range(3):
        hits = t.refused("SIM-a", T0 + timedelta(minutes=i), "KYAM")
        assert [r.id for r, _ in hits if r.id == "ALERT-MANDATE"] == ["ALERT-MANDATE"]


def test_three_signature_failures_in_ten_minutes_alert_once_then_rearm() -> None:
    t = AlertTracker(POLICY)
    ids = []
    for i in range(4):
        ids += [r.id for r, _ in t.refused("SIM-a", T0 + timedelta(minutes=i), "KYAS")]
    assert ids.count("ALERT-SIGNATURE") == 1
    later = T0 + timedelta(minutes=30)
    out = []
    for i in range(3):
        out += [r.id for r, _ in t.refused("SIM-a", later + timedelta(minutes=i), "KYAS")]
    assert out.count("ALERT-SIGNATURE") == 1


def test_two_failures_or_failures_spread_over_an_hour_do_not_alert() -> None:
    t = AlertTracker(POLICY)
    assert not t.refused("SIM-a", T0, "KYAS")
    assert not t.refused("SIM-a", T0 + timedelta(minutes=1), "KYAS")
    s = AlertTracker(POLICY)
    for i in range(3):
        assert not [r for r, _ in s.refused("SIM-a", T0 + timedelta(minutes=20 * i), "KYAS")]


def test_one_agent_never_counts_another_agents_refusals() -> None:
    t = AlertTracker(POLICY)
    t.refused("SIM-a", T0, "KYAS")
    t.refused("SIM-b", T0 + timedelta(minutes=1), "KYAS")
    assert not t.refused("SIM-a", T0 + timedelta(minutes=2), "KYAS")


def test_a_spike_of_mixed_reasons_trips_the_catch_all() -> None:
    t = AlertTracker(POLICY)
    codes = ["KYAA", "KYAT", "KYAS", "KYAV"]
    hits: list[str] = []
    for i, c in enumerate(codes + ["KYAA"]):
        hits += [r.id for r, _ in t.refused("SIM-a", T0 + timedelta(minutes=i), c)]
    assert hits == ["ALERT-SPIKE"]


def test_a_malformed_policy_is_refused(tmp_path: Path) -> None:
    doc = json.loads((DEFAULT_DATA_DIR / "alert_policy.json").read_text(encoding="utf-8"))
    doc["rules"][0]["basis"] = " "
    (tmp_path / "alert_policy.json").write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(PermutatioError, match="basis"):
        AlertPolicy.load(tmp_path)
    doc["rules"][0]["basis"] = "x"
    doc["rules"][1]["id"] = doc["rules"][0]["id"]
    (tmp_path / "alert_policy.json").write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(PermutatioError, match="twice"):
        AlertPolicy.load(tmp_path)


def test_without_a_policy_nothing_changes() -> None:
    desk = Desk("Commercial / USD-EUR")
    assert desk.control.policy is None and desk.control.alerts == []


def test_the_desk_records_a_policy_alert_for_people_and_the_agent_still_hears_only_hold() -> None:
    store = EventStore()
    desk = Desk("Commercial / USD-EUR", store=store, policy=POLICY)
    case = Case("SIM-ALERT-1", "Commercial / USD-EUR", Evidence.CLEARER_RECEIPT_MISSING)
    with pytest.raises(Refused) as caught:
        desk.control.assign(
            case, desk.workers["investigations"], desk.workers["reconciliation"], "observe"
        )
    assert str(caught.value) == "HOLD"
    alerts = store.events("KYA_ALERT")
    assert alerts and alerts[0].payload["alert_id"] == "ALERT-MANDATE"
    assert alerts[0].payload["severity"] == "CRITICAL"
    assert "reason_id" not in alerts[0].payload  # an alert names rules and counts, for people


def test_mandate_quarantine_is_separate_from_human_disable() -> None:
    desk = Desk("Commercial / USD-EUR", store=EventStore(), policy=POLICY)
    case = Case("SIM-ALERT-2", "Commercial / USD-EUR", Evidence.CLEARER_RECEIPT_MISSING)
    identity = desk.registry.authenticate(desk.workers["investigations"])
    with pytest.raises(Refused):
        desk.control.assign(
            case, desk.workers["investigations"], desk.workers["reconciliation"], "observe"
        )
    assert desk.registry.status(identity, T0) == "quarantined"
    assert desk.registry.disabled_by(identity.instance) is None


def test_the_demo_day_shows_the_alert_in_the_view() -> None:
    session = QuerySession.snapshot(demo_day().store)
    result = session.run(example("agent-alerts").sql)
    assert result.rows and result.rows[0][1] == "CRITICAL"
