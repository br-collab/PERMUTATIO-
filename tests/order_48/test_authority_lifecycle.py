"""ORDER PERMUTATIO-48a: administrative authority and control lifecycle (Daybreak F01 to F03).

SIMULATOR, NO REAL MONEY, NOT A BANK.

F01: disabling an agent needs a registered person of the bank or of the agent's principal.
F02: a retired key never regains acceptance after its absolute deadline.
F03: a late acknowledgement stays identifiable, and a time before the notice was raised is refused.
"""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from permutatio.alert_policy import AlertPolicy
from permutatio.errors import PermutatioError
from permutatio.kya import AgentMandate, Identity, Refused, Registry
from permutatio.ledger import EventStore
from permutatio.notices import Notice, NoticeBoard, acknowledge
from permutatio.orchestration_demo import Case, Desk, Evidence
from permutatio.query import QuerySession
from permutatio.release import Directory

T0 = datetime(2027, 3, 1, 12, tzinfo=UTC)
DIRECTORY = Directory.load()


def _load_order45() -> object:
    path = Path(__file__).resolve().parents[1] / "order_45" / "test_key_rotation.py"
    spec = importlib.util.spec_from_file_location("order45_fixtures", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


O45 = _load_order45()


def _registry(principal: str = "Corbel Packaging") -> tuple[Registry, EventStore]:
    store = EventStore()
    reg = Registry(verifier=lambda k, p, s: s == "sig:" + k, store=store)
    ident = Identity(
        "SIM-a", "owner of a", principal, "Commercial", "a", "1", "t",
        T0 + timedelta(days=400), "op", "r", "n", "n",
    )  # fmt: skip
    reg.enroll(ident, mandate=AgentMandate(frozenset({"observe"}), "A1"))
    return reg, store


# ---- F01: who may disable an agent ---------------------------------------------------------
@pytest.mark.parametrize("who", ["anyone", "payments operations lead", "P-NOBODY", "SIM-a"])
def test_a_name_that_is_not_a_registered_person_cannot_disable(who: str) -> None:
    reg, store = _registry()
    for status in ("suspended", "revoked"):
        with pytest.raises(ValueError, match="person"):
            reg.disable("SIM-a", status, by=who)
    assert not store.events("KYA_DISABLED") and reg.disabled_by("SIM-a") is None


def test_a_registered_person_of_another_organisation_cannot_disable() -> None:
    reg, store = _registry("Corbel Packaging")
    with pytest.raises(ValueError, match="person"):
        reg.disable("SIM-a", "revoked", by="P-BW-AP")  # Brightwell Tools, not Corbel, not the bank
    assert not store.events("KYA_DISABLED")


def test_registered_bank_staff_can_suspend_and_revoke_one_person_is_enough() -> None:
    reg, store = _registry()
    reg.disable("SIM-a", "suspended", by="P-ALICE")
    reg.disable("SIM-a", "revoked", by="P-BOB")
    assert [e.payload["by"] for e in store.events("KYA_DISABLED")] == ["P-ALICE", "P-BOB"]


def test_a_registered_person_of_the_agents_principal_can_revoke_charter_row() -> None:
    reg, store = _registry("Brightwell Tools Inc")
    reg.disable("SIM-a", "revoked", by="P-CLIENT-TREASURER")
    assert reg.disabled_by("SIM-a") == "P-CLIENT-TREASURER"
    assert len(store.events("KYA_DISABLED")) == 1


# ---- F02: the retired key has an absolute deadline -----------------------------------------
def _rotate(reg: Registry, at: datetime) -> None:
    from permutatio.key_policy import KeyPolicy, Rotator

    Rotator(reg, KeyPolicy.load(), lambda i, v: "KEY-A-2").run(at)


def _old_key_ok(reg: Registry, at: datetime) -> bool:
    return reg.signature_ok("SIM-a", b"x", "sig:KEY-A-1", at)


def test_a_rotation_far_past_due_does_not_bring_the_retired_key_back() -> None:
    reg, _ = O45._world()  # type: ignore[attr-defined]
    late = T0 + timedelta(days=40)
    assert not _old_key_ok(reg, late)
    _rotate(reg, late)
    assert not _old_key_ok(reg, late + timedelta(minutes=5))
    assert reg.signature_ok("SIM-a", b"x", "sig:KEY-A-2", late)


def test_a_slightly_late_rotation_gives_only_the_rest_of_the_original_window() -> None:
    reg, _ = O45._world()  # type: ignore[attr-defined]
    at = T0 + timedelta(days=30, minutes=10)
    _rotate(reg, at)
    assert _old_key_ok(reg, T0 + timedelta(days=30, minutes=14))
    assert not _old_key_ok(reg, T0 + timedelta(days=30, minutes=16))


def test_an_on_time_rotation_keeps_the_full_overlap() -> None:
    reg, _ = O45._world()  # type: ignore[attr-defined]
    at = T0 + timedelta(days=30)
    _rotate(reg, at)
    assert _old_key_ok(reg, at + timedelta(minutes=14))
    assert not _old_key_ok(reg, at + timedelta(minutes=16))


# ---- F03: late acknowledgement is kept and impossible times are refused -----------------------
def _notice(raised: datetime, due: datetime, ack: datetime | None) -> Notice:
    return Notice(
        1, "ALERT", "A", "CRITICAL", "route", "SIM-a", "s", raised, due,
        "P-ALICE" if ack else None, ack,
    )  # fmt: skip


def test_a_notice_has_four_states() -> None:
    raised, due = T0, T0 + timedelta(minutes=15)
    before, after = T0 + timedelta(minutes=5), T0 + timedelta(minutes=30)
    assert _notice(raised, due, None).state(before) == "OPEN"
    assert _notice(raised, due, None).state(after) == "OVERDUE"
    assert _notice(raised, due, before).state(after) == "ACKNOWLEDGED ON TIME"
    assert _notice(raised, due, after).state(after) == "ACKNOWLEDGED LATE"
    assert _notice(raised, due, due).state(after) == "ACKNOWLEDGED ON TIME"  # at the deadline


def _breach() -> tuple[EventStore, Notice]:
    import contextlib

    store = EventStore()
    desk = Desk("Commercial / USD-EUR", store=store, policy=AlertPolicy.load())
    case = Case("SIM-N-1", "Commercial / USD-EUR", Evidence.CLEARER_RECEIPT_MISSING)
    with contextlib.suppress(Refused):
        desk.control.assign(
            case, desk.workers["investigations"], desk.workers["reconciliation"], "observe"
        )
    return store, NoticeBoard.from_events(store.events()).all()[0]


def test_an_acknowledgement_before_the_notice_was_raised_is_refused() -> None:
    store, notice = _breach()
    with pytest.raises(PermutatioError, match="before"):
        acknowledge(
            store, DIRECTORY, notice.seq, "P-ALICE", notice.raised_at - timedelta(seconds=1)
        )
    assert not store.events("KYA_NOTICE_ACK")


def test_a_late_acknowledgement_is_recorded_and_stays_late() -> None:
    store, notice = _breach()
    acknowledge(store, DIRECTORY, notice.seq, "P-ALICE", notice.due + timedelta(hours=3))
    done = next(n for n in NoticeBoard.from_events(store.events()).all() if n.seq == notice.seq)
    assert done.state(notice.due + timedelta(days=30)) == "ACKNOWLEDGED LATE"


def test_the_query_layer_still_lists_agents_after_a_disable_by_a_registered_person() -> None:
    reg, store = _registry()
    reg.disable("SIM-a", "revoked", by="P-BOB")
    rows = QuerySession.snapshot(store, as_of=T0).run("SELECT instance, status FROM v_agents").rows
    assert list(rows) == [("SIM-a", "revoked")]
