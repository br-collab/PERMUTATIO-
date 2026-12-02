"""ORDER PERMUTATIO-7: the registers behind the screens. Must-fail tests.

The decision register computes status, age and escalation; the people register is the
one source of identities and entitlements; the dictionary defines every status word and
message type the screens use; and the screens carry no sample placeholders.
SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from permutatio.decisions import DecisionRecord, DecisionRegister, Kind, Status
from permutatio.errors import PermutatioError
from permutatio.ledger import EventStore
from permutatio.messages.model import VERSIONS
from permutatio.release import AuthorityError, Directory

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
DIRECTORY = Directory.load()


def _reg() -> DecisionRegister:
    return DecisionRegister(EventStore(), DIRECTORY)


def _policy(hours: float, **changes: object) -> DecisionRecord:
    base = dict(
        decision_id="DX", title="Change a limit", kind=Kind.POLICY,
        raised_at=NOW - timedelta(hours=hours), raised_by="bank.coverage", owner="P-CREDIT",
        evidence=("decision:BW-005",), options=(("A", "Raise"), ("B", "Keep")),
        recommendation="B", recommended_by="agent.liquidity",
    )  # fmt: skip
    base.update(changes)
    return DecisionRecord(**base)  # type: ignore[arg-type]


# ---- status is computed --------------------------------------------------------------------------
def test_g1_a_policy_decision_escalates_after_48_hours() -> None:
    reg = _reg()
    young, old = _policy(47), _policy(49, decision_id="DY")
    reg.raise_decision("bank.coverage", young)
    reg.raise_decision("bank.coverage", old)
    assert reg.assess(young, NOW).status is Status.OPEN
    a = reg.assess(old, NOW)
    assert a.status is Status.ESCALATED and a.escalated_to == "P-HTB"
    assert int(a.age.total_seconds() // 3600) == 49


def test_g2_a_payment_decision_escalates_when_half_the_time_to_cut_off_has_gone() -> None:
    reg = _reg()
    rec = _policy(1, kind=Kind.PAYMENT, due_utc=NOW + timedelta(hours=2))
    reg.raise_decision("agent.intake", rec)
    assert reg.assess(rec, NOW).status is Status.OPEN
    assert reg.assess(rec, NOW + timedelta(minutes=31)).status is Status.ESCALATED
    assert "cut-off has passed" in reg.assess(rec, NOW + timedelta(hours=3)).reason


def test_g3_a_decision_resting_on_an_unverified_source_is_frozen_and_cannot_be_decided() -> None:
    reg = _reg()
    rec = _policy(1, kind=Kind.ROUTING, rests_on_window="EURO1", owner="P-CARA")
    reg.raise_decision("ops.a", rec)
    assert reg.assess(rec, NOW).status is Status.FROZEN
    with pytest.raises(PermutatioError, match="unverified"):
        reg.decide("head.c", "DX", "A", "go", NOW)
    sourced = _policy(1, decision_id="DZ", kind=Kind.ROUTING, rests_on_window="FEDWIRE_FUNDS")
    reg.raise_decision("ops.a", sourced)
    assert reg.assess(sourced, NOW).status is Status.OPEN


# ---- who may decide ------------------------------------------------------------------------------
def test_g4_an_agent_recommends_but_never_decides() -> None:
    reg = _reg()
    rec = _policy(1)
    reg.raise_decision("agent.liquidity", rec)
    with pytest.raises(AuthorityError):
        reg.decide("agent.liquidity", "DX", "B", "as recommended", NOW)
    assert reg.assess(rec, NOW).status is Status.OPEN


def test_g5_only_the_owner_or_senior_management_decides() -> None:
    reg = _reg()
    rec = _policy(1)
    reg.raise_decision("bank.coverage", rec)
    with pytest.raises(AuthorityError, match="does not own"):
        reg.decide("risk.b", "DX", "A", "", NOW)
    reg.decide("credit.g", "DX", "B", "keep the limit", NOW)
    a = reg.assess(rec, NOW)
    assert a.status is Status.DECIDED and a.decided is not None and a.decided["by"] == "P-CREDIT"
    other = _policy(60, decision_id="DS")
    reg.raise_decision("bank.coverage", other)
    reg.decide("head.htb", "DS", "A", "escalated and decided", NOW)  # senior management
    assert reg.assess(other, NOW).status is Status.DECIDED


def test_g6_records_must_be_well_formed() -> None:
    reg = _reg()
    with pytest.raises(PermutatioError, match="registered person"):
        reg.raise_decision("bank.coverage", _policy(1, owner="P-NOBODY"))
    with pytest.raises(PermutatioError, match="one of the options"):
        reg.raise_decision("bank.coverage", _policy(1, recommendation="C"))
    with pytest.raises(AuthorityError):
        reg.raise_decision("nobody.at.all", _policy(1))
    reg.raise_decision("bank.coverage", _policy(1))
    with pytest.raises(PermutatioError, match="not an option"):
        reg.decide("credit.g", "DX", "Z", "", NOW)


# ---- the one people register ---------------------------------------------------------------------
def test_g7_people_register_is_consistent() -> None:
    doc = json.loads((ROOT / "data" / "people.json").read_text(encoding="utf-8"))
    clients = json.loads((ROOT / "data" / "clients.json").read_text(encoding="utf-8"))
    client_ids = {c["id"] for g in clients["groups"] for c in g["clients"]}
    logins = [login for p in doc["people"] for login in p["logins"]]
    assert len(logins) == len(set(logins)), "a login belongs to one person only"
    for p in doc["people"]:
        for principal in p["approve_for"]:
            assert principal == "*" or principal in client_ids, (p["id"], principal)
    assert not set(DIRECTORY.agents) & set(DIRECTORY.people), "an agent is never a person"


# ---- the dictionary and the screens --------------------------------------------------------------
def _snapshot(name: str) -> dict[str, object]:
    raw = (ROOT / "ui" / "data" / name).read_text(encoding="utf-8")
    return json.loads(raw[raw.index("{") : raw.rindex("}") + 1])  # type: ignore[no-any-return]


def test_g8_the_dictionary_defines_every_status_word_and_message_type() -> None:
    terms = {t["term"] for t in _snapshot("snapshot.js")["dictionary"]}  # type: ignore[union-attr, index]
    for word in ("PASS", "HOLD", "BLOCK", "INDETERMINATE"):
        assert word in terms
    for kind in VERSIONS:
        assert kind in terms, kind


def test_g9_the_client_file_holds_only_its_own_people_and_no_operator_terms() -> None:
    client = _snapshot("client-orvane.js")
    orgs = {p["org"] for p in client["people"]}  # type: ignore[union-attr, index]
    assert orgs == {"Orvane Industries Group"}
    terms = {t["term"] for t in client["dictionary"]}  # type: ignore[union-attr, index]
    assert not terms & {"IMAD", "OMAD", "Nostro", "Vostro", "EDD", "RMA"}
    assert client["viewer"] in {p["id"] for p in client["people"]}  # type: ignore[union-attr, index]


def test_g10_the_screens_carry_no_sample_placeholders_or_dead_tabs() -> None:
    for page in ("praetorium.html", "atrium.html"):
        text = (ROOT / "ui" / page).read_text(encoding="utf-8")
        assert not re.search(r"\(sample", text, re.I), page
        assert "aria-disabled" not in text, page
        for href in re.findall(r'<a href="#([\w-]+)"', text):
            assert f'id="{href}"' in text, (page, href)


def test_g11_every_queue_owner_and_readiness_owner_is_a_registered_person() -> None:
    snap = _snapshot("snapshot.js")
    for q in snap["queue"]:  # type: ignore[union-attr]
        assert q["owner"]["id"] in DIRECTORY.approve_for  # type: ignore[index]
    for g in snap["readiness"]:  # type: ignore[union-attr]
        if g["owner"] is not None:  # type: ignore[index]
            assert g["owner"]["id"] in DIRECTORY.approve_for  # type: ignore[index]


def test_g12_the_release_panel_matches_the_engine() -> None:
    rel = _snapshot("snapshot.js")["release"]
    rows = rel["decisions"]  # type: ignore[index]
    assert rel["intents"] == sum(1 for r in rows if r["disposition"] == "PASS")  # type: ignore[index]
    assert any(r["code"] == "SCRN" for r in rows)  # type: ignore[union-attr]
    assert any(r["actor"] == "agent.intake" and r["disposition"] == "BLOCK" for r in rows)  # type: ignore[union-attr]
