"""ORDER PERMUTATIO-48b part 2: signed approvals, quarantine lift, notice escalation.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta

import pytest

from permutatio import approvals as ap
from permutatio.alert_policy import AlertPolicy
from permutatio.approvals import Approval, ApprovalError
from permutatio.errors import PermutatioError
from permutatio.key_policy import SERVICE_GENERATOR, SERVICE_VAULT, KeyPolicy
from permutatio.kya import AgentMandate, Identity, Refused, Registry
from permutatio.ledger import EventStore
from permutatio.notices import NoticeBoard, acknowledge, escalate_overdue
from permutatio.orchestration_demo import Case, Desk, Evidence
from permutatio.query import QuerySession
from permutatio.registry_replica import RegistryReplica
from permutatio.release import Directory
from tests.approval_helpers import approve, pair, signer_for, stand_in_verify

T0 = datetime(2027, 3, 3, 12, tzinfo=UTC)
WIDER = AgentMandate(frozenset({"observe", "investigate"}), "A1")
WIDER_PARAMS = ap.mandate_params(WIDER.tools, WIDER.autonomy)
MANDATE = ap.ACTION_CHANGE_MANDATE


def _registry() -> tuple[Registry, EventStore]:
    store = EventStore()
    reg = Registry(verifier=stand_in_verify, store=store, key_policy=KeyPolicy.load())
    for name in ("SIM-a", "SIM-b"):
        ident = Identity(
            name, "o", "Corbel", "Commercial", "a", "1", "t", T0 + timedelta(days=400), "op", "r",
            "n", "n",
        )  # fmt: skip
        reg.enroll(
            ident,
            mandate=AgentMandate(frozenset({"observe"}), "A1"),
            public_key="KEY-" + name,
            key_since=T0 - timedelta(days=2),
        )
    return reg, store


def _kinds(store: EventStore) -> list[str]:
    return [e.kind for e in store.events()]


def _change(reg: Registry, approvals: tuple[Approval, ...], now: datetime = T0) -> None:
    reg.change_mandate("SIM-a", WIDER, approvals=approvals, now=now)


# ---- a mandate change needs two exact, signed, valid, unused approvals -----------------------
def test_a_mandate_change_with_two_signed_approvals_records_who_and_when() -> None:
    reg, store = _registry()
    first, second = pair(MANDATE, "SIM-a", WIDER_PARAMS, T0)
    _change(reg, (first, second))
    assert reg.mandate_of("SIM-a") == WIDER
    used = [e.payload for e in store.events("KYA_APPROVAL_USED")]
    assert [u["approver"] for u in used] == ["P-ALICE", "P-BOB"]
    assert {u["approval_id"] for u in used} == {first.approval_id, second.approval_id}
    assert all(u["action"] == MANDATE and u["subject"] == "SIM-a" for u in used)
    assert all(u["valid_from"] < u["used_at"] < u["valid_to"] for u in used)
    changed = store.events("KYA_MANDATE_CHANGED")[0].payload
    assert (changed["maker"], changed["checker"]) == ("P-ALICE", "P-BOB")


def _forged() -> tuple[Approval, Approval]:
    good = approve(MANDATE, "SIM-a", WIDER_PARAMS, "P-ALICE", T0)
    other = ap.make_approval(
        action=MANDATE, subject="SIM-a", params=WIDER_PARAMS, approver="P-BOB",
        valid_from=T0 - timedelta(minutes=5), valid_to=T0 + timedelta(hours=1),
        sign=signer_for("P-ALICE"),
    )  # fmt: skip
    return good, other


def _same_person() -> tuple[Approval, Approval]:
    return (
        approve(MANDATE, "SIM-a", WIDER_PARAMS, "P-ALICE", T0),
        approve(MANDATE, "SIM-a", WIDER_PARAMS, "P-ALICE", T0),
    )


def _client_person() -> tuple[Approval, Approval]:
    return (
        approve(MANDATE, "SIM-a", WIDER_PARAMS, "P-ALICE", T0),
        approve(MANDATE, "SIM-a", WIDER_PARAMS, "P-CLIENT-TREASURER", T0),
    )


def _window(**kw: timedelta) -> tuple[Approval, Approval]:
    return (
        approve(MANDATE, "SIM-a", WIDER_PARAMS, "P-ALICE", T0, **kw),
        approve(MANDATE, "SIM-a", WIDER_PARAMS, "P-BOB", T0, **kw),
    )


def _for(action: str = MANDATE, subject: str = "SIM-a", params: dict[str, object] | None = None):  # type: ignore[no-untyped-def]
    return pair(action, subject, params or WIDER_PARAMS, T0)


BAD = {
    "forged signature": _forged,
    "one person twice": _same_person,
    "a person of the client": _client_person,
    "window already over": lambda: _window(start=timedelta(hours=-3)),
    "window not started": lambda: _window(start=timedelta(minutes=10)),
    "window ends at the moment of use": lambda: _window(start=timedelta(hours=-1)),
    "zero length window": lambda: _window(length=timedelta(0)),
    "another agent": lambda: _for(subject="SIM-b"),
    "another action": lambda: _for(action=ap.ACTION_LIFT_QUARANTINE),
    "other parameters": lambda: _for(params=ap.mandate_params({"observe", "pay"}, "A4")),
}


@pytest.mark.parametrize("case", sorted(BAD))
def test_an_approval_that_is_not_exactly_right_changes_nothing(case: str) -> None:
    reg, store = _registry()
    before = reg.mandate_of("SIM-a")
    with pytest.raises(ApprovalError):
        _change(reg, BAD[case]())
    assert reg.mandate_of("SIM-a") == before
    assert "KYA_APPROVAL_USED" not in _kinds(store) and "KYA_MANDATE_CHANGED" not in _kinds(store)


def test_one_approval_or_three_are_refused() -> None:
    reg, _ = _registry()
    first, second = pair(MANDATE, "SIM-a", WIDER_PARAMS, T0)
    for given in ((first,), (), (first, second, first)):
        with pytest.raises(ApprovalError, match="two"):
            _change(reg, given)


def test_an_approval_is_used_once() -> None:
    reg, store = _registry()
    first, second = pair(MANDATE, "SIM-a", WIDER_PARAMS, T0)
    _change(reg, (first, second))
    reg.change_mandate("SIM-a", AgentMandate(frozenset({"observe"}), "A1"), approvals=pair(
        MANDATE, "SIM-a", ap.mandate_params({"observe"}, "A1"), T0, ("P-CARA", "P-HTB")
    ), now=T0)  # fmt: skip
    with pytest.raises(ApprovalError, match="already used"):
        _change(reg, (first, second))
    assert len(store.events("KYA_MANDATE_CHANGED")) == 2


def test_a_failed_action_does_not_use_up_the_approvals() -> None:
    reg, store = _registry()
    reg.disable("SIM-a", "revoked", by="P-ALICE")
    approvals = pair(MANDATE, "SIM-a", WIDER_PARAMS, T0)
    with pytest.raises(ValueError, match="revoked"):
        _change(reg, approvals)
    assert not store.events("KYA_APPROVAL_USED")


# ---- an event key rotation is bound to the new key and the reason ----------------------------
def _rotate(reg: Registry, approvals: tuple[Approval, ...] | None, key: str = "KEY-NEW") -> None:
    reg.rotate_key(
        "SIM-a", key, reason="SUSPECTED_COMPROMISE", generated_by=SERVICE_GENERATOR,
        held_in=SERVICE_VAULT, approvals=approvals, now=T0,
    )  # fmt: skip


def test_an_event_rotation_needs_approvals_for_that_exact_key() -> None:
    reg, store = _registry()
    with pytest.raises(ApprovalError):
        _rotate(reg, None)
    for_other = pair(
        ap.ACTION_ROTATE_KEY, "SIM-a", ap.rotation_params("KEY-OTHER", "SUSPECTED_COMPROMISE"), T0
    )
    with pytest.raises(ApprovalError, match="exact"):
        _rotate(reg, for_other)
    assert not store.events("KYA_KEY_ROTATED")
    good = pair(
        ap.ACTION_ROTATE_KEY, "SIM-a", ap.rotation_params("KEY-NEW", "SUSPECTED_COMPROMISE"), T0
    )
    _rotate(reg, good)
    event = store.events("KYA_KEY_ROTATED")[0].payload
    assert event["approved_by"] == ["P-ALICE", "P-BOB"]
    assert len(store.events("KYA_APPROVAL_USED")) == 2


# ---- lifting a quarantine needs two signed approvals and a quarantined agent ------------------
def _lift_pair(
    reason: str = "mandate reviewed, request was a mistake",
) -> tuple[Approval, Approval]:
    return pair(ap.ACTION_LIFT_QUARANTINE, "SIM-a", ap.lift_params(reason), T0)


def test_a_quarantined_agent_is_restored_only_by_two_signed_approvals() -> None:
    reg, store = _registry()
    reg.quarantine("SIM-a", T0, "KYAM-02")
    reason = "mandate reviewed, request was a mistake"
    with pytest.raises(ApprovalError):
        reg.lift_quarantine("SIM-a", reason=reason, approvals=(), now=T0)
    reg.lift_quarantine("SIM-a", reason=reason, approvals=_lift_pair(reason), now=T0)
    assert reg.key_status("SIM-a") == "active"
    event = store.events("KYA_QUARANTINE_LIFTED")[0].payload
    assert event["approvers"] == ["P-ALICE", "P-BOB"] and event["reason"] == reason
    assert RegistryReplica.from_events(store.events()).agent("SIM-a").status == "active"  # type: ignore[union-attr]
    rows = QuerySession.snapshot(store, as_of=T0).run("SELECT instance, status FROM v_agents").rows
    assert dict(rows)["SIM-a"] == "active"


def test_only_a_quarantined_agent_can_be_lifted_and_a_human_stop_is_not_a_quarantine() -> None:
    reg, store = _registry()
    with pytest.raises(ValueError, match="not quarantined"):
        reg.lift_quarantine("SIM-a", reason="x", approvals=_lift_pair("x"), now=T0)
    reg.disable("SIM-b", "suspended", by="P-BOB")
    with pytest.raises(ValueError, match="not quarantined"):
        reg.lift_quarantine(
            "SIM-b", reason="x",
            approvals=pair(ap.ACTION_LIFT_QUARANTINE, "SIM-b", ap.lift_params("x"), T0),
            now=T0,
        )  # fmt: skip
    assert not store.events("KYA_QUARANTINE_LIFTED") and not store.events("KYA_APPROVAL_USED")


def test_a_lifted_agent_can_be_quarantined_again_and_the_view_follows_each_step() -> None:
    reg, store = _registry()
    states = []
    for step in range(2):
        reg.quarantine("SIM-a", T0 + timedelta(hours=step), "KYAM-02")
        rows = QuerySession.snapshot(store, as_of=T0).run("SELECT instance, status FROM v_agents")
        states.append(dict(rows.rows)["SIM-a"])
        if step == 0:
            reg.lift_quarantine("SIM-a", reason="r", approvals=_lift_pair("r"), now=T0)
            rows = QuerySession.snapshot(store, as_of=T0).run(
                "SELECT instance, status FROM v_agents"
            )
            states.append(dict(rows.rows)["SIM-a"])
    assert states == ["quarantined", "active", "quarantined"]


# ---- the authority record can be read back, valid time beside recorded time -------------------
def test_the_authority_view_shows_valid_time_used_time_and_recorded_time() -> None:
    reg, store = _registry()
    _change(reg, pair(MANDATE, "SIM-a", WIDER_PARAMS, T0))
    session = QuerySession.snapshot(store, as_of=T0)
    result = session.run(
        "SELECT action, subject, approver, valid_from, valid_to, used_at, recorded_at, "
        "within_window FROM v_authority ORDER BY seq"
    )
    assert [r[2] for r in result.rows] == ["P-ALICE", "P-BOB"]
    assert all(r[0] == MANDATE and r[1] == "SIM-a" for r in result.rows)
    assert all(r[6] for r in result.rows) and all(r[7] == 1 for r in result.rows)


# ---- escalation of overdue critical notices ---------------------------------------------------
def _breach() -> tuple[EventStore, Desk]:
    store = EventStore()
    desk = Desk("Commercial / USD-EUR", store=store, policy=AlertPolicy.load())
    case = Case("SIM-N-1", "Commercial / USD-EUR", Evidence.CLEARER_RECEIPT_MISSING)
    with contextlib.suppress(Refused):
        desk.control.assign(
            case, desk.workers["investigations"], desk.workers["reconciliation"], "observe"
        )
    return store, desk


def test_an_overdue_critical_notice_is_escalated_once_to_the_policy_route() -> None:
    store, _ = _breach()
    notices = NoticeBoard.from_events(store.events()).all()
    first = notices[0]
    assert escalate_overdue(store, first.due - timedelta(seconds=1)) == []
    done = escalate_overdue(store, first.due + timedelta(minutes=1))
    assert sorted(done) == sorted(n.seq for n in notices if n.severity == "CRITICAL")
    assert escalate_overdue(store, first.due + timedelta(hours=2)) == []
    events = store.events("KYA_NOTICE_ESCALATED")
    assert len(events) == len(done)
    policy = AlertPolicy.load()
    assert all(e.payload["to"] == policy.escalate_to for e in events)
    board = NoticeBoard.from_events(store.events())
    assert all(n.escalated_to == policy.escalate_to for n in board.all())


def test_an_acknowledged_notice_is_not_escalated_and_a_later_ack_keeps_the_escalation() -> None:
    store, _ = _breach()
    board = NoticeBoard.from_events(store.events())
    first, second = board.all()[0], board.all()[1]
    acknowledge(store, Directory.load(), first.seq, "P-ALICE", first.due - timedelta(minutes=1))
    done = escalate_overdue(store, second.due + timedelta(minutes=1))
    assert first.seq not in done and second.seq in done
    acknowledge(store, Directory.load(), second.seq, "P-BOB", second.due + timedelta(minutes=30))
    late = next(n for n in NoticeBoard.from_events(store.events()).all() if n.seq == second.seq)
    assert late.escalated_at is not None and late.state(late.due + timedelta(days=1)) == (
        "ACKNOWLEDGED LATE"
    )


def test_the_escalation_policy_is_data_and_names_what_it_escalates() -> None:
    policy = AlertPolicy.load()
    assert policy.escalate_severities == frozenset({"CRITICAL"})
    assert policy.escalate_to.strip()
    with pytest.raises(PermutatioError):
        AlertPolicy.from_doc({"rules": [], "acknowledge_within_seconds": {}, "version": "x"})


def test_escalations_are_queryable() -> None:
    store, _ = _breach()
    first = NoticeBoard.from_events(store.events()).all()[0]
    escalate_overdue(store, first.due + timedelta(minutes=1))
    rows = QuerySession.snapshot(store, as_of=T0).run(
        "SELECT notice, escalated_to, escalated_at FROM v_notice_escalations"
    ).rows  # fmt: skip
    assert len(rows) == 2 and all(r[1] and r[2] for r in rows)


def test_the_snapshot_shows_escalation_lifts_and_approvals_without_recorded_time() -> None:
    import importlib.util
    import json
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "export_snapshot_48b", Path("scripts/export_snapshot.py")
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ctl = mod.build()["agent_control"]
    assert ctl["counts"]["escalated_notices"] == 1
    assert ctl["counts"]["quarantine_lifts"] == 1
    assert ctl["counts"]["approvals_used"] == 4
    assert all(a["within_window"] for a in ctl["approvals"])
    assert any(n["escalated_to"] == "bank senior management" for n in ctl["notices"])
    assert "recorded_at" not in json.dumps(ctl["approvals"])
