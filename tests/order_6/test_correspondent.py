"""ORDER PERMUTATIO-6: the correspondent banking platform. Must-fail tests.

Charter section 7 rules 1 to 9, rules B10, B28, B29; Annex C test 22; Annex F tests
C48 and C52. Each refusal is paired with a nearby valid case.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from permutatio.correspondent import (
    CorrespondentError,
    EddDraft,
    InboundPayment,
    Party,
    RespondentRegister,
    admit,
    approve_edd,
    approve_relationship,
    reconcile_nostro,
)
from permutatio.rails import Disposition
from permutatio.release import AuthorityError, Directory, Tier

REG = RespondentRegister.load()
TODAY = date(2027, 3, 3)
DIRECTORY = Directory(
    people={"head.c": "P-CARA", "risk.b": "P-BOB"}, agents={"agent.correspondent": Tier.A2}
)
ORIG = Party("Pesquera del Norte SRL", "SIM-DO-ACC-7781", "Calle Duarte 12, Santiago, DO")
BEN = Party("Hartley Steel Supply", "SIM-EXT-HARTLEY", "Furnace Road 40, Pittsburgh, US")
PAY = InboundPayment(
    "SIM-IN-1", "pacs.008", "CSERDO20", "CSERDO20", D("250000.00"), "USD", ORIG, BEN
)


def gate(p: InboundPayment = PAY, reg: RespondentRegister = REG, vostro: str = "1000000.00"):  # type: ignore[no-untyped-def]
    return admit(p, reg, D(vostro), TODAY)


def test_c1_a_clean_payment_from_an_approved_respondent_is_admitted() -> None:
    a = gate()
    assert a.disposition is Disposition.PASS and len(a.checks) >= 5


# Rule 1: no relationship without approval ------------------------------------------------------
def test_c2_a_pending_relationship_carries_nothing() -> None:
    a = gate(replace(PAY, sender_bic="VLMTPA20", ordering_bic="VLMTPA20"))
    assert a.disposition is Disposition.BLOCK and "PENDING" in a.reason


def test_c2_only_senior_management_opens_a_relationship_and_never_an_agent() -> None:
    with pytest.raises(AuthorityError):
        approve_relationship(DIRECTORY, "agent.correspondent", REG, "VLMTPA20")
    with pytest.raises(AuthorityError):
        approve_relationship(DIRECTORY, "risk.b", REG, "VLMTPA20")
    opened = approve_relationship(DIRECTORY, "head.c", REG, "VLMTPA20")
    a = gate(replace(PAY, sender_bic="VLMTPA20", ordering_bic="VLMTPA20"), opened)
    assert a.disposition is Disposition.PASS


def test_c2_no_relationship_at_all_is_refused() -> None:
    assert (
        gate(replace(PAY, sender_bic="NOPEXX20", ordering_bic="NOPEXX20")).disposition
        is Disposition.BLOCK
    )


# Rule 2 and B10: no shell banks ----------------------------------------------------------------
def test_c3_shell_banks_are_refused_even_if_marked_approved() -> None:
    a = gate(replace(PAY, sender_bic="NCAYKY20", ordering_bic="NCAYKY20"))
    assert a.disposition is Disposition.BLOCK and "shell bank" in a.reason
    with pytest.raises(CorrespondentError):
        approve_relationship(DIRECTORY, "head.c", REG, "NCAYKY20")


# Rule 3 and B29: nested banks (Annex C test 22, C52) ------------------------------------------
def test_c4_an_undeclared_nested_bank_is_held() -> None:
    a = gate(replace(PAY, ordering_bic="HDNBDO20"))
    assert a.disposition is Disposition.HOLD and "not a declared nested bank" in a.reason


def test_c4_a_declared_nested_bank_that_failed_its_assessment_is_refused() -> None:
    a = gate(replace(PAY, ordering_bic="MRNADO20"))
    assert a.disposition is Disposition.BLOCK and "despite its declaration" in a.reason
    ok = gate(replace(PAY, ordering_bic="PLYRDO20"))
    assert ok.disposition is Disposition.PASS


# Rule 4: payable-through off -------------------------------------------------------------------
def test_c5_payable_through_use_is_off_by_default() -> None:
    a = gate(replace(PAY, direct_use_by_customer=True))
    assert a.disposition is Disposition.BLOCK and "payable-through" in a.reason


# Rule 5: RMA -------------------------------------------------------------------------------------
def test_c6_only_rma_permitted_message_types_are_accepted() -> None:
    a = gate(replace(PAY, sender_bic="ALDHGB20", ordering_bic="ALDHGB20", message_type="pacs.009"))
    assert a.disposition is Disposition.BLOCK and "RMA" in a.reason


# Rule 6: transparency ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "change",
    [
        {"originator": None},
        {"originator": Party("Pesquera del Norte SRL", "", "Calle Duarte 12")},
        {"beneficiary": Party("Hartley Steel Supply", "SIM-EXT-HARTLEY", " ")},
    ],
)
def test_c7_incomplete_originator_or_beneficiary_is_held_never_guessed(change: dict) -> None:  # type: ignore[type-arg]
    a = gate(replace(PAY, **change))
    assert a.disposition is Disposition.HOLD and "never guessed" in a.reason


# Rule 7: daylight overdraft ---------------------------------------------------------------------
def test_c8_the_daylight_overdraft_limit_is_hard() -> None:
    at_limit = gate(vostro="-4750000.00")  # 250k takes it to exactly -5m: allowed
    assert at_limit.disposition is Disposition.PASS
    over = gate(vostro="-4750000.01")
    assert over.disposition is Disposition.HOLD and "daylight overdraft" in over.reason


# Rule 8: periodic review --------------------------------------------------------------------------
def test_c9_an_overdue_edd_refresh_holds_until_a_person_approves_the_draft() -> None:
    p = replace(PAY, sender_bic="ALDHGB20", ordering_bic="ALDHGB20")
    assert gate(p).disposition is Disposition.HOLD
    draft = EddDraft("ALDHGB20", "agent.correspondent", date(2027, 11, 30), "refresh drafted")
    with pytest.raises(AuthorityError):
        approve_edd(DIRECTORY, "agent.correspondent", REG, draft)
    refreshed = approve_edd(DIRECTORY, "risk.b", REG, draft)
    assert gate(p, refreshed).disposition is Disposition.PASS


# B28: disabled products on every leg (C48) ------------------------------------------------------
def test_c10_a_disabled_currency_on_any_leg_blocks_the_whole_route() -> None:
    a = gate(replace(PAY, onward_currencies=("JPY",)))
    assert a.disposition is Disposition.BLOCK and "JPY" in a.reason
    direct = gate(replace(PAY, sender_bic="ALDHGB20", ordering_bic="ALDHGB20", currency="JPY"))
    assert direct.disposition is Disposition.BLOCK


def test_c10_a_currency_without_a_vostro_is_refused() -> None:
    assert gate(replace(PAY, currency="GBP")).disposition is Disposition.BLOCK


# Nostro reconciliation -------------------------------------------------------------------------
def test_c11_nostro_reconciles_to_the_correspondents_statement() -> None:
    clean = reconcile_nostro(
        "SIM-NOS-EUR", D("1000.00"), D("800.00"), [D("300.00"), D("-100.00")], D("1000.00")
    )
    assert clean.breaks == ()
    off = reconcile_nostro("SIM-NOS-EUR", D("1000.00"), D("800.00"), [D("300.00")], D("1100.00"))
    assert len(off.breaks) == 1 and "difference 100.00" in off.breaks[0]
    unfooted = reconcile_nostro(
        "SIM-NOS-EUR", D("1000.00"), D("800.00"), [D("300.00")], D("1000.00")
    )
    assert any("does not foot" in b for b in unfooted.breaks)


def test_c12_every_respondent_uses_a_test_bic() -> None:
    for bic in REG.respondents:
        assert len(bic) == 8 and bic[7] == "0", bic


def test_c13_correspondent_command_shows_every_outcome(capsys: pytest.CaptureFixture[str]) -> None:
    from permutatio.cli import main

    assert main(["correspondent"]) == 0
    out = capsys.readouterr().out
    for word in ("PASS", "HOLD", "BLOCK", "shell bank", "despite its declaration"):
        assert word in out
