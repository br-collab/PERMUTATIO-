"""ORDER PERMUTATIO-40: KYA decisions have rule and reason ids, and are in the graph.

SIMULATOR, NO REAL MONEY, NOT A BANK.

The release engine's decisions carry a rule code and a registered reason (ORDERS 31, 34). The
control plane's decisions (assign, complete, refuse) did not: an audit row said "held" and
nothing said why. They now carry a KYA rule code and reason id, recorded in the event store for
people. The agent that asked is still told nothing but "HOLD" (charter 8.9).
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from permutatio.kya import (
    AgentMandate,
    Credential,
    Handoff,
    Identity,
    Refused,
    Registry,
    handoff_signing_bytes,
    result_signing_bytes,
)
from permutatio.ledger import EventStore
from permutatio.orchestration_demo import Case, Evidence
from permutatio.query import QuerySession, demo_day, example
from permutatio.refdata import DEFAULT_DATA_DIR
from permutatio.release import RuleRegister

NOW = datetime(2027, 1, 1, tzinfo=UTC)
SCOPE = "commercial"
CASE = Case("SIM-1", SCOPE, Evidence.FED_ACCEPTANCE_CONFIRMED)
RAW = json.loads((DEFAULT_DATA_DIR / "rules.json").read_text(encoding="utf-8"))
KYA_RULES = [r for r in RAW["rules"] if r.get("family") == "kya"]
KYA_REASONS = [r for r in RAW["reasons"] if r["code"] in {k["code"] for k in KYA_RULES}]
KYA_SOURCE = Path(__file__).resolve().parents[2] / "permutatio" / "kya.py"


def stand_in(public_key: str, payload: bytes, signature: str) -> bool:
    return signature == f"signed:{public_key}:{sha256(payload).hexdigest()}"


def sign(public_key: str, payload: bytes) -> str:
    return f"signed:{public_key}:{sha256(payload).hexdigest()}"


def _identity(role: str, principal: str) -> Identity:
    return Identity(
        "SIM-" + role, "owner of " + role, principal, SCOPE, role, "1", "SIM-trace/" + role,
        NOW + timedelta(hours=1), "SIM-operator/" + role, "rules-1", "none, rules only",
        "not applicable, rules only",
    )  # fmt: skip


class World:
    def __init__(
        self,
        *,
        sender_tools: frozenset[str] = frozenset({"quote FX"}),
        keyed_sender: bool = False,
        keyed_worker: bool = False,
    ) -> None:
        self.store = EventStore()
        self.registry = Registry(verifier=stand_in, store=self.store)
        self.handoff = Handoff(self.registry, lambda: NOW, SCOPE, "Talvane Bank", store=self.store)
        self.s_id = _identity("client treasury", "Corbel Packaging")
        self.w_id = _identity("FX pricing", "Talvane Bank")
        self.sender = self.registry.enroll(
            self.s_id, mandate=AgentMandate(sender_tools, "A1"),
            public_key="PUB-S" if keyed_sender else None,
        )  # fmt: skip
        self.worker = self.registry.enroll(
            self.w_id, mandate=AgentMandate(frozenset(), "A1"),
            public_key="PUB-W" if keyed_worker else None,
        )  # fmt: skip

    def assign(
        self, task: str = "quote FX", case: Case = CASE, signature: str | None = None
    ) -> str:
        return self.handoff.assign(case, self.sender, self.worker, task, signature=signature)

    def last(self, kind: str) -> dict[str, object]:
        return self.store.events(kind)[-1].payload


def _refused(call: object) -> None:
    with pytest.raises(Refused):
        call()  # type: ignore[operator]


# ---- the register -----------------------------------------------------------------------------


def test_the_kya_rules_are_registered_with_a_family_and_a_charter_source() -> None:
    assert {r["code"] for r in KYA_RULES} == {"KYAM", "KYAS", "KYAA", "KYAV", "KYAT", "KYAP"}
    for r in KYA_RULES:
        assert r["statement"].strip() and r["dispositions"]
        assert r["charter"].startswith("8.8") or r["charter"].startswith("8.9"), r["code"]


def test_every_kya_reason_id_in_the_code_is_registered_and_the_reverse() -> None:
    in_code = {
        n.value
        for n in ast.walk(ast.parse(KYA_SOURCE.read_text(encoding="utf-8")))
        if isinstance(n, ast.Constant)
        and isinstance(n.value, str)
        and re.fullmatch(r"KYA[A-Z]-\d\d", n.value)
    }
    assert in_code == {r["id"] for r in KYA_REASONS}


def test_a_kya_reasons_disposition_is_one_its_rule_may_carry() -> None:
    rules = {r["code"]: r for r in KYA_RULES}
    for r in KYA_REASONS:
        assert r["disposition"] in rules[r["code"]]["dispositions"], r["id"]
        assert r["template"].strip(), r["id"]


def test_the_release_engine_register_is_unchanged_in_kind() -> None:
    reg = RuleRegister.load()
    assert reg.rules["KYAM"].family == "kya"
    assert reg.rules["AUTH"].family == "release"


# ---- the dispatch decisions ---------------------------------------------------------------------


def _handoff(world: World) -> dict[str, object]:
    return world.last("KYA_HANDOFF")


def test_an_assigned_request_is_pass_with_its_reason() -> None:
    world = World()
    assert world.assign()
    assert (_handoff(world)["rule_code"], _handoff(world)["reason_id"]) == ("KYAP", "KYAP-01")
    assert _handoff(world)["disposition"] == "PASS"


def test_a_case_outside_the_desk_scope_is_blocked() -> None:
    world = World()
    _refused(lambda: world.assign(case=replace(CASE, scope="another desk")))
    assert _handoff(world)["reason_id"] == "KYAM-01"
    assert _handoff(world)["disposition"] == "BLOCK"


def test_a_task_not_routed_between_these_roles_is_blocked() -> None:
    world = World(sender_tools=frozenset({"quote FX", "observe"}))
    _refused(lambda: world.assign(task="observe"))
    assert _handoff(world)["reason_id"] == "KYAM-02"


def test_a_tool_outside_the_senders_mandate_is_blocked() -> None:
    world = World(sender_tools=frozenset({"observe"}))
    _refused(lambda: world.assign())
    assert _handoff(world)["reason_id"] == "KYAM-03"


def test_a_keyed_sender_that_does_not_sign_is_held() -> None:
    world = World(keyed_sender=True)
    _refused(lambda: world.assign())
    assert _handoff(world)["reason_id"] == "KYAS-01"
    assert _handoff(world)["disposition"] == "HOLD"


def test_a_suspended_recipient_holds_the_request() -> None:
    world = World()
    world.registry.disable(world.w_id.instance, "suspended", by="P-BOB")
    _refused(lambda: world.assign())
    assert _handoff(world)["reason_id"] == "KYAA-01"
    assert _handoff(world)["disposition"] == "HOLD"


def test_a_signed_request_from_a_keyed_sender_is_assigned() -> None:
    world = World(keyed_sender=True)
    payload = handoff_signing_bytes(
        world.s_id.instance, world.w_id.instance, CASE.reference, "quote FX", CASE.evidence.value
    )
    assert world.assign(signature=sign("PUB-S", payload))
    assert _handoff(world)["reason_id"] == "KYAP-01"


# ---- the completion decisions -----------------------------------------------------------------


def test_an_accepted_and_checked_result_is_pass() -> None:
    world = World()
    task = world.handoff.assign(CASE, world.sender, world.worker, "quote FX")
    world.handoff.complete(task, world.worker, "ok", source_check=lambda _: True)
    assert _handoff(world)["reason_id"] == "KYAP-02"
    assert _handoff(world)["disposition"] == "PASS"


def test_a_result_that_fails_the_source_check_is_held() -> None:
    world = World()
    task = world.assign()
    _refused(lambda: world.handoff.complete(task, world.worker, "x", source_check=lambda _: False))
    assert _handoff(world)["reason_id"] == "KYAV-01"
    assert _handoff(world)["disposition"] == "HOLD"


def test_a_result_after_the_worker_was_suspended_is_held_for_status_first() -> None:
    world = World()
    task = world.assign()
    world.registry.disable(world.w_id.instance, "suspended", by="P-BOB")
    _refused(lambda: world.handoff.complete(task, world.worker, "x", source_check=lambda _: False))
    assert _handoff(world)["reason_id"] == "KYAA-02"


def test_a_keyed_worker_that_does_not_sign_its_result_is_held() -> None:
    world = World(keyed_worker=True)
    task = world.assign()
    _refused(lambda: world.handoff.complete(task, world.worker, "x"))
    assert _handoff(world)["reason_id"] == "KYAS-02"


def test_a_signed_result_from_a_keyed_worker_is_accepted() -> None:
    world = World(keyed_worker=True)
    task = world.assign()
    payload = result_signing_bytes(task, world.w_id.instance, world.s_id.instance, "SIM-1", "ok")
    world.handoff.complete(task, world.worker, "ok", signature=sign("PUB-W", payload))
    assert _handoff(world)["reason_id"] == "KYAP-02"


def test_a_result_from_the_wrong_agent_is_refused_with_a_reason_but_no_audit_row() -> None:
    world = World()
    task = world.assign()
    audit_before = len(world.store.events("KYA_HANDOFF"))
    _refused(lambda: world.handoff.complete(task, world.sender, "x"))
    assert world.last("KYA_REFUSAL")["reason_id"] == "KYAT-01"
    assert len(world.store.events("KYA_HANDOFF")) == audit_before


def test_a_task_cannot_be_completed_twice() -> None:
    world = World()
    task = world.assign()
    world.handoff.complete(task, world.worker, "ok", source_check=lambda _: True)
    _refused(lambda: world.handoff.complete(task, world.worker, "again"))
    assert world.last("KYA_REFUSAL")["reason_id"] == "KYAT-01"


# ---- what the agent is told, the seal, and secrets -------------------------------------------


def test_the_agent_is_still_told_only_hold() -> None:
    world = World(sender_tools=frozenset({"observe"}))
    with pytest.raises(Refused) as caught:
        world.assign()
    assert str(caught.value) == "HOLD"


def test_the_seal_still_verifies_with_the_reason_in_the_body() -> None:
    world = World()
    world.assign()
    _refused(lambda: world.assign(case=replace(CASE, scope="another desk")))
    assert world.handoff.audit_intact()
    assert all("reason_id" in row for row in world.handoff.audit)


def test_every_refusal_event_carries_a_reason_registered_for_its_rule() -> None:
    world = World(sender_tools=frozenset({"observe"}))
    _refused(lambda: world.assign())
    reg = RuleRegister.load()
    for e in world.store.events("KYA_REFUSAL"):
        assert reg.reasons[e.payload["reason_id"]].code == e.payload["rule_code"]


def test_no_secret_is_added_to_the_events() -> None:
    world = World(keyed_sender=True)
    _refused(lambda: world.assign())
    text = json.dumps([e.payload for e in world.store.events()], default=str)
    assert "PUB-S" not in text
    assert Credential(world.sender.instance, world.sender.token).token not in text


# ---- the query layer and the graph ------------------------------------------------------------


@pytest.fixture(scope="module")
def session() -> QuerySession:
    return QuerySession.snapshot(demo_day().store)


def test_the_handoff_view_shows_each_decisions_reason(session: QuerySession) -> None:
    rows = session.run(
        "SELECT disposition, reason_id, reason FROM v_agent_handoffs_with_reasons"
    ).rows
    assert rows
    assert all(r[1] for r in rows)
    assert {r[0] for r in rows} <= {"PASS", "HOLD", "BLOCK"}


def test_no_handoff_on_the_demo_day_lacks_a_registered_reason(session: QuerySession) -> None:
    ex = example("agent-decisions-without-reason")
    assert ex.expect_empty and ex.question.endswith("?")
    assert not session.run(ex.sql).rows


def test_the_agent_decisions_example_runs(session: QuerySession) -> None:
    ex = example("agent-decisions")
    assert ex.question.endswith("?")
    assert session.run(ex.sql).rows


def test_a_refusal_in_the_store_shows_its_reason() -> None:
    world = World(sender_tools=frozenset({"observe"}))
    _refused(lambda: world.assign())
    rows = (
        QuerySession.snapshot(world.store)
        .run("SELECT reason_id, rule_code FROM v_agent_refusals")
        .rows
    )
    assert rows == (("KYAM-03", "KYAM"),)


def test_the_graph_holds_the_kya_rules_and_their_family() -> None:
    from permutatio import sparql

    res = sparql.run(sparql.example("kya-rules").sparql, max_rows=100)
    assert {r[0] for r in res.rows} == {r["code"] for r in KYA_RULES}


def test_the_graph_links_each_kya_reason_to_its_rule() -> None:
    from permutatio import sparql

    res = sparql.run(
        "SELECT ?id WHERE { ?r a perm:Reason ; perm:reasonId ?id ; perm:ofRule ?rule . "
        "?rule perm:family 'kya' }",
        max_rows=100,
    )
    assert {r[0] for r in res.rows} == {r["id"] for r in KYA_REASONS}


# ---- the rule statements are the charter's own words -------------------------------------------

CHARTER = (
    Path(__file__).resolve().parents[2] / "docs" / "governance" / "PERMUTATIO-POL-001-v0_12.md"
)


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("**", "")).strip()


def test_each_kya_statement_is_the_charters_own_sentence_or_says_it_is_not() -> None:
    charter = _flat(CHARTER.read_text(encoding="utf-8"))
    quoted = 0
    for r in KYA_RULES:
        if r["code"] == "KYAP":
            continue  # the charter states the refusals, not the pass; written from kya.py
        assert _flat(r["statement"]) in charter, f"{r['code']} is not the charter's wording"
        quoted += 1
    assert quoted == len(KYA_RULES) - 1
