"""ORDER PERMUTATIO-45: key custody and rotation (decision D24).

SIMULATOR, NO REAL MONEY, NOT A BANK.

Owner's decision: custody of keys is split, rotation is automated every 30 days, and an event
overrides the schedule.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from permutatio.alert_policy import AlertPolicy, AlertTracker
from permutatio.approvals import ACTION_ROTATE_KEY, rotation_params
from permutatio.errors import PermutatioError
from permutatio.key_policy import SCHEDULED, SERVICE_GENERATOR, SERVICE_VAULT, KeyPolicy, Rotator
from permutatio.kya import AgentMandate, Identity, Registry
from permutatio.ledger import EventStore
from permutatio.query import QuerySession, demo_day, example
from permutatio.refdata import DEFAULT_DATA_DIR
from permutatio.registry_replica import RegistryReplica
from tests.approval_helpers import pair

T0 = datetime(2027, 3, 1, 12, tzinfo=UTC)
POLICY = KeyPolicy.load()


def _verify(key: str, payload: bytes, signature: str) -> bool:
    return signature == "sig:" + key


def _identity(role: str) -> Identity:
    return Identity(
        "SIM-" + role, "owner of " + role, "Corbel Packaging", "Commercial", role, "1",
        "SIM-trace/" + role, T0 + timedelta(days=400), "SIM-operator", "rules-1",
        "none, rules only", "not applicable, rules only",
    )  # fmt: skip


def _world(since: datetime | None = T0) -> tuple[Registry, EventStore]:
    store = EventStore()
    reg = Registry(verifier=_verify, store=store, key_policy=POLICY)
    reg.enroll(
        _identity("a"), mandate=AgentMandate(frozenset({"observe"}), "A1"),
        public_key="KEY-A-1", key_since=since,
    )  # fmt: skip
    return reg, store


def _rotate(reg: Registry, now: datetime, key: str = "KEY-A-2", **kw: object) -> None:
    args: dict[str, object] = {
        "reason": SCHEDULED, "generated_by": SERVICE_GENERATOR, "held_in": SERVICE_VAULT,
        "approvals": None, "now": now,
    }  # fmt: skip
    args.update(kw)
    reg.rotate_key("SIM-a", key, **args)  # type: ignore[arg-type]


def test_the_policy_is_thirty_days_with_a_basis_for_every_number() -> None:
    assert POLICY.cryptoperiod == timedelta(days=30)
    assert POLICY.overlap < POLICY.cryptoperiod
    assert "SUSPECTED_COMPROMISE" in POLICY.events and SCHEDULED not in POLICY.events
    doc = json.loads((DEFAULT_DATA_DIR / "key_policy.json").read_text(encoding="utf-8"))
    for f in ("cryptoperiod_basis", "overlap_basis", "events_basis", "custody"):
        assert doc[f].strip()


def test_a_malformed_policy_is_refused(tmp_path: Path) -> None:
    doc = json.loads((DEFAULT_DATA_DIR / "key_policy.json").read_text(encoding="utf-8"))
    doc["overlap_seconds"] = 60 * 86400
    (tmp_path / "key_policy.json").write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(PermutatioError, match="overlap"):
        KeyPolicy.load(tmp_path)


def test_a_scheduled_rotation_needs_no_person_and_records_digests_only() -> None:
    reg, store = _world()
    Rotator(reg, POLICY, lambda i, v: "KEY-A-2").run(T0 + timedelta(days=30))
    (e,) = store.events("KYA_KEY_ROTATED")
    assert e.payload["version"] == 2 and e.payload["reason"] == SCHEDULED
    assert e.payload["approved_by"] is None and e.payload["overlap_seconds"] == 900
    text = json.dumps([x.payload for x in store.events()])
    assert "KEY-A-1" not in text and "KEY-A-2" not in text


def test_custody_must_be_split_and_never_an_agent() -> None:
    reg, _ = _world()
    for kw in (
        {"held_in": SERVICE_GENERATOR},
        {"generated_by": "SIM-a"},
        {"held_in": "SIM-a"},
        {"generated_by": " "},
    ):
        with pytest.raises(ValueError, match="custody is split"):
            _rotate(reg, T0 + timedelta(days=30), **kw)


def test_an_event_rotation_needs_two_different_people_and_has_no_overlap() -> None:
    reg, store = _world()
    at = T0 + timedelta(days=2)
    params = rotation_params("KEY-A-2", "SUSPECTED_COMPROMISE")
    twice = pair(ACTION_ROTATE_KEY, "SIM-a", params, at, ("P-ALICE", "P-ALICE"))
    for who in (None, twice, twice[:1]):
        with pytest.raises(ValueError, match="two different people"):
            _rotate(reg, at, reason="SUSPECTED_COMPROMISE", approvals=who)
    _rotate(
        reg, at, reason="SUSPECTED_COMPROMISE",
        approvals=pair(ACTION_ROTATE_KEY, "SIM-a", params, at),
    )  # fmt: skip
    assert store.events("KYA_KEY_ROTATED")[0].payload["overlap_seconds"] == 0
    now = T0 + timedelta(days=2, minutes=1)
    assert not reg.signature_ok("SIM-a", b"x", "sig:KEY-A-1", now)
    assert reg.signature_ok("SIM-a", b"x", "sig:KEY-A-2", now)


def test_a_scheduled_rotation_is_automated_so_naming_an_approver_is_refused() -> None:
    reg, _ = _world()
    with pytest.raises(ValueError, match="automated"):
        at = T0 + timedelta(days=30)
        _rotate(
            reg, at,
            approvals=pair(ACTION_ROTATE_KEY, "SIM-a", rotation_params("KEY-A-2", SCHEDULED), at),
        )  # fmt: skip


def test_unknown_reason_reused_key_unkeyed_and_revoked_agents_are_refused() -> None:
    reg, _ = _world()
    with pytest.raises(ValueError, match="unknown rotation reason"):
        _rotate(reg, T0, reason="BOREDOM")
    with pytest.raises(ValueError, match="never reused"):
        _rotate(reg, T0, key="KEY-A-1")
    reg.enroll(_identity("u"), mandate=AgentMandate(frozenset({"observe"}), "A1"))
    with pytest.raises(ValueError, match="only a keyed agent"):
        reg.rotate_key(
            "SIM-u", "K", reason=SCHEDULED, generated_by=SERVICE_GENERATOR, held_in=SERVICE_VAULT,
            approvals=None, now=T0,
        )  # fmt: skip
    reg.disable("SIM-a", "revoked", by="P-ALICE")
    with pytest.raises(ValueError, match="revoked"):
        _rotate(reg, T0)


def test_the_old_key_is_accepted_only_through_the_overlap_after_a_scheduled_rotation() -> None:
    reg, _ = _world()
    at = T0 + timedelta(days=30)
    Rotator(reg, POLICY, lambda i, v: "KEY-A-2").run(at)
    assert reg.signature_ok("SIM-a", b"x", "sig:KEY-A-2", at)
    assert reg.signature_ok("SIM-a", b"x", "sig:KEY-A-1", at + timedelta(minutes=14))
    assert not reg.signature_ok("SIM-a", b"x", "sig:KEY-A-1", at + timedelta(minutes=16))


def test_a_key_past_its_cryptoperiod_is_refused_so_a_failed_rotation_fails_safe() -> None:
    reg, _ = _world()
    assert reg.signature_ok("SIM-a", b"x", "sig:KEY-A-1", T0 + timedelta(days=30, minutes=14))
    assert not reg.signature_ok("SIM-a", b"x", "sig:KEY-A-1", T0 + timedelta(days=30, minutes=16))
    unknown, _ = _world(since=None)
    assert not unknown.signature_ok("SIM-a", b"x", "sig:KEY-A-1", T0)


def test_without_a_policy_or_a_time_the_old_behaviour_stands() -> None:
    reg = Registry(verifier=_verify)
    reg.enroll(
        _identity("a"), mandate=AgentMandate(frozenset({"observe"}), "A1"), public_key="KEY-A-1"
    )
    assert reg.signature_ok("SIM-a", b"x", "sig:KEY-A-1")
    reg2, _ = _world()
    assert reg2.signature_ok("SIM-a", b"x", "sig:KEY-A-1")  # no time given: no age rule


def test_the_rotator_acts_at_thirty_days_not_before_and_only_once() -> None:
    reg, store = _world()
    made: list[tuple[str, int]] = []

    def gen(instance: str, version: int) -> str:
        made.append((instance, version))
        return f"KEY-GEN-{version}"

    rot = Rotator(reg, POLICY, gen)
    assert rot.run(T0 + timedelta(days=29, hours=23)) == []
    done = rot.run(T0 + timedelta(days=30))
    assert [(r.instance, r.version) for r in done] == [("SIM-a", 2)] and made == [("SIM-a", 2)]
    assert rot.run(T0 + timedelta(days=30, minutes=1)) == []
    assert len(store.events("KYA_KEY_ROTATED")) == 1


def test_an_unknown_key_age_is_excluded_and_a_suspended_agent_is_not_rotated() -> None:
    reg, _ = _world(since=None)
    assert Rotator(reg, POLICY, lambda i, v: "K").due(T0) == []
    reg, _ = _world(T0 - timedelta(days=31))
    reg.disable("SIM-a", "suspended", by="P-ALICE")
    assert Rotator(reg, POLICY, lambda i, v: "K").due(T0) == []


def test_the_replica_follows_rotations() -> None:
    reg, store = _world()
    Rotator(reg, POLICY, lambda i, v: "KEY-A-2").run(T0 + timedelta(days=30))
    got = RegistryReplica.from_events(store.events()).agent("SIM-a")
    assert got is not None and got.key_version == 2 and got.key_rotations == 1
    assert got.key_since == T0 + timedelta(days=30)
    from permutatio.kya import digest

    assert got.public_key_digest == digest("KEY-A-2")


def test_signature_alerts_are_quiet_after_a_scheduled_rotation_but_the_spike_counts() -> None:
    t = AlertTracker(AlertPolicy.load())
    ids: list[str] = []
    for i in range(5):
        ids += [
            r.id
            for r, _ in t.refused(
                "SIM-a", T0 + timedelta(minutes=i), "KYAS", after_scheduled_rotation=True
            )
        ]
    assert "ALERT-SIGNATURE" not in ids and "ALERT-SPIKE" in ids
    t2 = AlertTracker(AlertPolicy.load())
    ids2: list[str] = []
    for i in range(3):
        ids2 += [r.id for r, _ in t2.refused("SIM-a", T0 + timedelta(minutes=i), "KYAS")]
    assert "ALERT-SIGNATURE" in ids2


def test_the_demo_day_shows_one_automated_rotation() -> None:
    session = QuerySession.snapshot(demo_day().store)
    rows = session.run(example("key-rotations").sql).rows
    assert len(rows) == 1
    instance, version, reason, generated_by, held_in, approved_by, _ = rows[0]
    assert (instance, version, reason) == ("SIM-fx-quoter", 2, SCHEDULED)
    assert generated_by != held_in and approved_by is None


def test_direct_schedule_is_refused_even_when_due() -> None:
    reg, store = _world()
    for hours in (1, 720):
        with pytest.raises(ValueError, match="Rotator"):
            _rotate(reg, T0 + timedelta(hours=hours))
    assert reg.key_version("SIM-a") == 1
    assert not store.events("KYA_KEY_ROTATED")
