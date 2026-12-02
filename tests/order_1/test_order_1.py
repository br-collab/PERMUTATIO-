"""ORDER PERMUTATIO-1, Section 6: the eighteen must-fail tests.

Written before the build, now passing. Test 12 validates pacs.008, pacs.002 and the
business header against the official ISO 20022 schemas; test 12b validates every
message type against its own official schema (decision M1, closed 2 Dec 2026).
"""

from __future__ import annotations

from decimal import Decimal

import pytest

D = Decimal


@pytest.fixture
def lab():  # type: ignore[no-untyped-def]
    """A fresh simulator with the PERMUTATIO-0 books, a clock and a scripted street."""
    from permutatio.messages.lab import MessageLab

    return MessageLab.fresh(seed=7)


def test_01_repeated_pain001_is_processed_once(lab) -> None:  # type: ignore[no-untyped-def]
    msg = lab.pain001(client="SIM-CLI-BRIGHTWELL", amount="1000.00", currency="USD")
    first = lab.receive(msg)
    second = lab.receive(msg)
    assert second.duplicate_of == first.event_seq
    assert lab.count_payments(msg.end_to_end_id) == 1


def test_02_second_pacs008_with_same_uetr_is_refused(lab) -> None:  # type: ignore[no-untyped-def]
    pay = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
    lab.authorized_send(pay)
    with pytest.raises(lab.errors.DuplicateUetr):
        lab.authorized_send(pay)
    assert lab.postings_for(pay.uetr) == lab.postings_for(pay.uetr, distinct=True)


def test_03_rjct_releases_only_that_payment(lab) -> None:  # type: ignore[no-untyped-def]
    a = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
    b = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "2000.00", "USD")
    lab.authorized_send(a)
    lab.authorized_send(b)
    lab.street.reply(a, "RJCT", reason="AC04")
    assert lab.status(a) == "RELEASED"
    assert lab.status(b) == "IN_FLIGHT"


def test_04_acsc_posts_settlement_balanced_per_entity(lab) -> None:  # type: ignore[no-untyped-def]
    pay = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
    before = lab.available("SIM-DDA-BRIGHTWELL-USD")
    lab.authorized_send(pay)
    lab.street.reply(pay, "ACSC")
    assert lab.status(pay) == "SETTLED"
    assert lab.balance("SIM-DDA-BRIGHTWELL-USD", "IN_FLIGHT") == 0
    assert lab.available("SIM-DDA-BRIGHTWELL-USD") == before
    assert lab.all_entity_trial_balances_zero()


def test_05_silence_past_deadline_is_unresolved_and_blocks_replacement(lab) -> None:  # type: ignore[no-untyped-def]
    pay = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
    lab.authorized_send(pay)
    lab.clock.advance_past_deadline(pay)
    assert lab.status(pay) == "UNRESOLVED"
    replacement = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD", replaces=pay)
    assert replacement.outcome == "REFUSED_ORIGINAL_UNRESOLVED"


def test_06_camt029_is_evidence_not_authority(lab) -> None:  # type: ignore[no-untyped-def]
    pay = lab.unresolved_payment()
    lab.request_cancellation(pay)
    lab.street.answer_cancellation(pay, "CNCL")
    assert lab.status(pay) == "UNRESOLVED"
    with pytest.raises(lab.errors.TransitionRefused):
        lab.resolve_not_executed(pay, authorized_by="ops.a", approved_by="ops.a")
    lab.resolve_not_executed(pay, authorized_by="ops.a", approved_by="risk.b")
    assert lab.status(pay) == "RESOLVED_NOT_EXECUTED"


def test_07_settlement_after_cancel_request_wins(lab) -> None:  # type: ignore[no-untyped-def]
    pay = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
    lab.authorized_send(pay)
    lab.request_cancellation(pay)
    lab.street.reply(pay, "ACSC")
    assert lab.status(pay) == "SETTLED"
    assert lab.cancellation_status(pay) == "FAILED_ALREADY_SETTLED"
    assert lab.release_count(pay) == 0


def test_08_return_credits_once_and_unmatched_goes_to_suspense(lab) -> None:  # type: ignore[no-untyped-def]
    pay = lab.settled_payment("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
    before = lab.available("SIM-DDA-BRIGHTWELL-USD")
    ret = lab.street.return_funds(pay, reason="AC03")
    lab.receive(ret)
    lab.receive(ret)
    assert lab.available("SIM-DDA-BRIGHTWELL-USD") == before + D("1000.00")
    orphan = lab.street.return_funds_unknown_uetr("1000.00", "USD")
    lab.receive(orphan)
    assert lab.exceptions()[-1].kind == "UNMATCHED_RETURN"
    assert lab.balance("SIM-SUS-NA-USD", "SETTLED_CASH") != 0


def test_09_unstructured_address_is_refused(lab) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(lab.errors.UnstructuredAddress):
        lab.pain001(
            client="SIM-CLI-BRIGHTWELL", amount="10.00", currency="USD", address_lines=["1 Main St"]
        )


def test_10_excess_decimals_refused_not_rounded(lab) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(lab.errors.InvalidAmount):
        lab.pain001(client="SIM-CLI-BRIGHTWELL", amount="10.005", currency="USD")


def test_11_truncation_is_refused(lab) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(lab.errors.WouldTruncate):
        lab.pain001(
            client="SIM-CLI-BRIGHTWELL", amount="10.00", currency="USD", remittance="X" * 141
        )


def test_12_payment_status_and_header_validate_against_the_official_schemas(lab) -> None:  # type: ignore[no-untyped-def]
    from permutatio.messages import Pacs002, Pacs008

    held = [m for m in lab.sample_of_every_message_type() if isinstance(m, (Pacs008, Pacs002))]
    assert {type(m) for m in held} == {Pacs008, Pacs002}
    for message in held:
        assert lab.schema_errors(message.render()) == []
    # The validator is not a rubber stamp: a payment missing its charge bearer fails.
    broken = held[0].render().replace("<ChrgBr>SHAR</ChrgBr>", "")
    assert broken != held[0].render()
    assert lab.schema_errors(broken) != []


def test_12b_every_message_type_validates_against_its_schema(lab) -> None:  # type: ignore[no-untyped-def]
    from permutatio.messages import parse
    from permutatio.messages.model import MESSAGE_TYPES

    sample = lab.sample_of_every_message_type()
    assert {type(m) for m in sample} == set(MESSAGE_TYPES)  # every type is covered
    for message in sample:
        xml = message.render()
        assert lab.schema_errors(xml) == [], type(message).__name__
        assert parse(xml) == message  # and still round-trips
    # Not a rubber stamp for the newly validated types either: a statement balance
    # without its credit or debit indicator fails.
    statement = next(m for m in sample if type(m).__name__ == "Camt053").render()
    broken = statement.replace("<CdtDbtInd>CRDT</CdtDbtInd>", "", 1)
    assert broken != statement
    assert lab.schema_errors(broken) != []


def test_13_render_then_parse_round_trips() -> None:
    from hypothesis import given, settings

    from permutatio.messages import parse
    from permutatio.messages.strategies import any_message

    @settings(max_examples=1000, deadline=None)
    @given(any_message())
    def check(message) -> None:  # type: ignore[no-untyped-def]
        assert parse(message.render()) == message

    check()


def test_14_statement_reconciles_to_the_ledger(lab) -> None:  # type: ignore[no-untyped-def]
    lab.run_scenario("busy_day")
    stmt = lab.camt053("SIM-DDA-BRIGHTWELL-USD")
    assert stmt.opening + sum(e.signed_amount for e in stmt.entries) == stmt.closing
    assert stmt.closing == lab.ledger_balance("SIM-DDA-BRIGHTWELL-USD")
    tampered = stmt.with_entry_removed(0)
    assert lab.reconcile(tampered).breaks


def test_15_status_before_send_is_held_then_applied_once(lab) -> None:  # type: ignore[no-untyped-def]
    pay = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD")
    early = lab.street.status_for(pay, "ACSC")
    lab.receive(early)
    assert lab.orphans() == [early.msg_id]
    lab.authorized_send(pay)
    assert lab.status(pay) == "SETTLED"
    assert lab.orphans() == []


def test_16_live_network_bic_is_refused(lab) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(lab.errors.NotATestBic):
        lab.bic("TALVUS33")
    assert lab.bic("TALVUS30").is_test


def test_17_every_message_carries_the_simulator_marker(lab) -> None:  # type: ignore[no-untyped-def]
    from permutatio import SIMULATOR_MARKER

    for message in lab.sample_of_every_message_type():
        xml = message.render()
        assert SIMULATOR_MARKER in xml
        assert message.msg_id.startswith("SIM")


def test_18_replay_of_the_message_log_rebuilds_the_same_state(lab) -> None:  # type: ignore[no-untyped-def]
    lab.run_scenario("busy_day")
    rebuilt = lab.replay_from_message_log()
    assert rebuilt.reservations() == lab.reservations()
    assert rebuilt.postings() == lab.postings()
