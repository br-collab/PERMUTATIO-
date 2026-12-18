"""ORDER PERMUTATIO-19: the mandate is a thing the code enforces (charter 8.8 rules 1 and 2).

SIMULATOR, NO REAL MONEY, NOT A BANK.

Rule 1: no mandate, no action. Rule 2: an agent cannot widen its own mandate, or another
agent's, and mandate changes are maker-checker by humans. Charter 8.9 item 1 caps autonomy:
A4 "Not used in v0.1".
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from permutatio.kya import AUTONOMY_LEVELS, AgentMandate, Refused
from permutatio.orchestration_demo import Case, Desk, Evidence
from permutatio.release import Tier

START = datetime(2027, 1, 1, tzinfo=UTC)
CASE = Case("SIM-1", "commercial", Evidence.FED_ACCEPTANCE_CONFIRMED)


def desk() -> Desk:
    return Desk("commercial", lambda: START)


def recon(d: Desk) -> str:
    return d.registry.authenticate(d.workers["reconciliation"]).instance


def treasury(d: Desk) -> str:
    return d.registry.authenticate(d.workers["client treasury"]).instance


def observe(d: Desk) -> str:
    return d.control.assign(
        CASE, d.workers["client treasury"], d.workers["reconciliation"], "observe"
    )


def investigate(d: Desk) -> str:
    return d.control.assign(
        CASE, d.workers["reconciliation"], d.workers["investigations"], "investigate"
    )


def narrow(d: Desk, instance: str, mandate: AgentMandate) -> None:
    d.registry.change_mandate(
        instance, mandate, maker="payments operations lead", checker="client treasurer"
    )


def test_autonomy_levels_are_the_charter_tiers_below_a4() -> None:
    assert tuple(t.value for t in Tier if t is not Tier.A4) == AUTONOMY_LEVELS


@pytest.mark.parametrize("level", ["A4", "A9", "", "L2"])
def test_an_autonomy_level_the_charter_does_not_allow_is_refused(level: str) -> None:
    with pytest.raises(ValueError):
        AgentMandate(frozenset({"observe"}), level)


def test_enrolling_without_a_mandate_is_not_possible() -> None:
    d = desk()
    identity = d.registry.authenticate(d.workers["client treasury"])
    with pytest.raises(TypeError):
        d.registry.enroll(replace(identity, instance="SIM-no-mandate"))  # type: ignore[call-arg]


def test_a_task_the_mandate_does_not_name_is_blocked_even_on_a_valid_route() -> None:
    d = desk()
    narrow(d, recon(d), AgentMandate(frozenset({"observe"}), "A1"))
    with pytest.raises(Refused):
        investigate(d)
    row = d.control.audit[-1]
    assert (row["outcome"], row["disposition"]) == ("blocked", "BLOCK")
    assert len(d.control.notices) == 1


def test_a_task_the_mandate_names_goes_through() -> None:
    d = desk()
    assert observe(d)
    assert investigate(d)


def test_an_empty_mandate_means_no_action() -> None:
    d = desk()
    narrow(d, treasury(d), AgentMandate(frozenset(), "A0"))
    with pytest.raises(Refused):
        observe(d)
    assert {r["disposition"] for r in d.control.audit} == {"BLOCK"}


def test_widening_needs_a_maker_and_a_different_checker() -> None:
    d = desk()
    wider = AgentMandate(frozenset({"observe", "investigate"}), "A2")
    with pytest.raises(ValueError, match="different"):
        d.registry.change_mandate(treasury(d), wider, maker="lead", checker="lead")
    assert d.registry.mandate_of(treasury(d)).tools == frozenset({"observe"})


@pytest.mark.parametrize("who", ["maker", "checker"])
def test_an_agent_can_be_neither_maker_nor_checker(who: str) -> None:
    d = desk()
    people = {"maker": "client treasurer", "checker": "payments operations lead"}
    people[who] = recon(d)
    with pytest.raises(ValueError, match="person"):
        d.registry.change_mandate(
            treasury(d), AgentMandate(frozenset({"investigate"}), "A2"), **people
        )
    assert d.registry.mandate_of(treasury(d)).tools == frozenset({"observe"})


@pytest.mark.parametrize("blank", ["", "  "])
def test_a_blank_maker_or_checker_is_refused(blank: str) -> None:
    d = desk()
    with pytest.raises(ValueError):
        d.registry.change_mandate(
            treasury(d),
            AgentMandate(frozenset(), "A0"),
            maker=blank,
            checker="payments operations lead",
        )


def test_a_revoked_agent_cannot_be_given_a_new_mandate() -> None:
    d = desk()
    d.registry.disable(treasury(d), by="client treasurer")
    with pytest.raises(ValueError, match="revoked"):
        narrow(d, treasury(d), AgentMandate(frozenset({"observe"}), "A1"))


def test_every_change_is_kept_with_both_people_and_the_old_and_new_mandate() -> None:
    d = desk()
    old = d.registry.mandate_of(treasury(d))
    new = AgentMandate(frozenset(), "A0")
    narrow(d, treasury(d), new)
    (entry,) = d.registry.mandate_history(treasury(d))
    assert (entry["maker"], entry["checker"]) == ("payments operations lead", "client treasurer")
    assert (entry["old"], entry["new"]) == (old, new)
    assert d.registry.mandate_history(recon(d)) == []


def test_the_audit_records_the_mandate_in_force_at_the_time() -> None:
    d = desk()
    investigate(d)
    narrow(d, recon(d), AgentMandate(frozenset({"observe"}), "A0"))
    with pytest.raises(Refused):
        investigate(d)
    before, after = d.control.audit[0]["sender"], d.control.audit[-1]["sender"]
    assert before["mandate_tools"] == ["investigate"]
    assert (after["mandate_tools"], after["autonomy"]) == (["observe"], "A0")
