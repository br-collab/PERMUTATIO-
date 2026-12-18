"""ORDER PERMUTATIO-21: new beneficiaries and changed bank details (charter 8.7, 8.8 rule 3).

SIMULATOR, NO REAL MONEY, NOT A BANK.

Charter 8.7: a new beneficiary, or a change to bank details, is made by a client or an agent and
checked by "A different human, after call-back verification on a number already on file".
Charter 8.8 rule 3: "New beneficiaries are never added by an agent alone."
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from permutatio.ledger import EventStore
from permutatio.rails import Disposition, Position
from permutatio.release import AuthorityError, Directory, Mandate, Order, Provenance, ReleaseEngine

NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
RICH = Position(D("100000000"))
BW = "SIM-CLI-BRIGHTWELL"
ORDER = Order(
    order_id="SIM-ORD-21",
    principal=BW,
    debit_account="SIM-DDA-BRIGHTWELL-USD",
    account_owner=BW,
    beneficiary_name="Hartley Steel Supply",
    beneficiary_account="SIM-EXT-HARTLEY",
    beneficiary_bank_rails=("FEDWIRE_FUNDS", "FEDNOW"),
    amount=D("1000.00"),
    currency="USD",
    value_date=date(2027, 3, 3),
    parties=(BW, "SIM-EXT-HARTLEY"),
)
MANDATE = Mandate("SIM-MND-BW", 1, BW, D("1000000"), D("600000"), D("500000"))
PROV = Provenance("agent.intake", "intake-rules-1.0", "sha256:inputs", "POL-8.2-INTAKE")
ON_FILE = "SIM-CALLBACK-ON-FILE-0007"


def engine() -> ReleaseEngine:
    e = ReleaseEngine(EventStore(), Directory.load(), require_verified_beneficiary=True)
    e.set_mandate("head.c", MANDATE)
    return e


def verified(e: ReleaseEngine, order: Order = ORDER) -> None:
    e.propose_beneficiary(
        "agent.intake", order.principal, order.beneficiary_account, order.beneficiary_name
    )
    e.verify_beneficiary(
        "ops.a", order.principal, order.beneficiary_account, order.beneficiary_name, ON_FILE
    )


def ready(e: ReleaseEngine, order: Order = ORDER) -> None:
    digest = e.stage("agent.intake", order, replace(PROV))
    e.approve("risk.b", order.order_id, digest)
    for party in order.required_parties():
        e.screen("screening-service", order.order_id, digest, party, "CLEAR")


def go(e: ReleaseEngine, order_id: str = ORDER.order_id):  # type: ignore[no-untyped-def]
    return e.release("release-engine", order_id, "SIM-MND-BW", RICH, NOW)


@pytest.mark.xfail(
    strict=True,
    reason="Charter 8.7 makes beneficiary verification the main defence against payment "
    "diversion, but the engine setting is off by default: about eighty existing tests, "
    "including fuzzed beneficiary names, and the message lab pay new beneficiaries with no "
    "call-back. Turning it on is the next increment (ORDER PERMUTATIO-21, section 3).",
)
def test_the_control_is_on_by_default() -> None:
    assert ReleaseEngine(EventStore(), Directory.load()).require_verified_beneficiary is True


def test_with_the_setting_off_nothing_changes() -> None:
    e = ReleaseEngine(EventStore(), Directory.load())
    e.set_mandate("head.c", MANDATE)
    ready(e)
    assert go(e).disposition is Disposition.PASS


def test_an_approved_order_to_an_unverified_beneficiary_is_held_not_released() -> None:
    e = engine()
    ready(e)
    r = go(e)
    assert r.disposition is Disposition.HOLD and r.code == "BENE"
    assert "call-back" in r.reason
    assert e.intents() == []


def test_an_agent_proposes_a_different_human_verifies_and_the_order_releases() -> None:
    e = engine()
    verified(e)
    ready(e)
    r = go(e)
    assert r.disposition is Disposition.PASS and len(e.intents()) == 1


def test_an_agent_alone_cannot_add_a_beneficiary() -> None:
    e = engine()
    e.propose_beneficiary("agent.intake", BW, "SIM-EXT-HARTLEY", "Hartley Steel Supply")
    with pytest.raises(AuthorityError):
        e.verify_beneficiary("agent.intake", BW, "SIM-EXT-HARTLEY", "Hartley Steel Supply", ON_FILE)
    ready(e)
    assert go(e).code == "BENE"


def test_a_proposal_without_a_verification_does_not_count() -> None:
    e = engine()
    e.propose_beneficiary("agent.intake", BW, "SIM-EXT-HARTLEY", "Hartley Steel Supply")
    ready(e)
    assert go(e).code == "BENE"


def test_the_verifier_must_be_a_different_person_from_the_proposer() -> None:
    e = engine()
    e.propose_beneficiary("ops.a", BW, "SIM-EXT-HARTLEY", "Hartley Steel Supply")
    with pytest.raises(AuthorityError, match="different"):
        e.verify_beneficiary("alice.mobile", BW, "SIM-EXT-HARTLEY", "Hartley Steel Supply", ON_FILE)
    e.verify_beneficiary("risk.b", BW, "SIM-EXT-HARTLEY", "Hartley Steel Supply", ON_FILE)
    ready(e)
    assert go(e).disposition is Disposition.PASS


def test_a_verification_with_nothing_proposed_is_refused() -> None:
    e = engine()
    with pytest.raises(AuthorityError, match="proposed"):
        e.verify_beneficiary("ops.a", BW, "SIM-EXT-HARTLEY", "Hartley Steel Supply", ON_FILE)


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_verification_must_name_the_call_back_record(blank: str) -> None:
    e = engine()
    e.propose_beneficiary("agent.intake", BW, "SIM-EXT-HARTLEY", "Hartley Steel Supply")
    with pytest.raises(AuthorityError, match="call-back"):
        e.verify_beneficiary("ops.a", BW, "SIM-EXT-HARTLEY", "Hartley Steel Supply", blank)


def test_a_person_not_entitled_for_the_principal_cannot_verify() -> None:
    e = engine()
    e.propose_beneficiary("agent.intake", BW, "SIM-EXT-HARTLEY", "Hartley Steel Supply")
    with pytest.raises(AuthorityError):
        e.verify_beneficiary(
            "bank.coverage", BW, "SIM-EXT-HARTLEY", "Hartley Steel Supply", ON_FILE
        )


def test_changed_bank_details_are_a_new_beneficiary() -> None:
    e = engine()
    verified(e)
    changed = replace(ORDER, order_id="SIM-ORD-21B", beneficiary_account="SIM-EXT-HARTLEY-2")
    ready(e, changed)
    r = go(e, "SIM-ORD-21B")
    assert r.disposition is Disposition.HOLD and r.code == "BENE"


def test_a_changed_name_on_a_verified_account_is_a_new_beneficiary() -> None:
    e = engine()
    verified(e)
    renamed = replace(ORDER, order_id="SIM-ORD-21C", beneficiary_name="Hartley Steel Supplies")
    ready(e, renamed)
    assert go(e, "SIM-ORD-21C").code == "BENE"


def test_a_verification_for_one_principal_does_not_carry_to_another() -> None:
    e = engine()
    verified(e)
    e.set_mandate(
        "head.c", Mandate("SIM-MND-ANA", 1, "SIM-CLI-ANA", D("1000000"), D("600000"), D("500000"))
    )
    other = replace(
        ORDER,
        order_id="SIM-ORD-21D",
        principal="SIM-CLI-ANA",
        debit_account="SIM-DDA-ANA-USD",
        account_owner="SIM-CLI-ANA",
        parties=("SIM-CLI-ANA", "SIM-EXT-HARTLEY"),
    )
    digest = e.stage("agent.intake", other, replace(PROV))
    e.approve("ops.a", other.order_id, digest)
    for party in other.required_parties():
        e.screen("screening-service", other.order_id, digest, party, "CLEAR")
    r = e.release("release-engine", other.order_id, "SIM-MND-ANA", RICH, NOW)
    assert r.code == "BENE"


def test_the_record_keeps_proposer_verifier_and_call_back_reference() -> None:
    e = engine()
    verified(e)
    (entry,) = e.beneficiaries(BW)
    assert entry["account"] == "SIM-EXT-HARTLEY"
    assert entry["maker"] == "agent.intake" and entry["maker_is_agent"] is True
    assert entry["checker"] == "P-ALICE" and entry["callback_reference"] == ON_FILE
