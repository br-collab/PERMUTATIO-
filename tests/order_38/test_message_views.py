"""ORDER PERMUTATIO-38, item 4: the query layer reads messages out and returns.

SIMULATOR, NO REAL MONEY, NOT A BANK.

ORDER 29 to 36 covered decisions, payments and agents. Messages sent (``MESSAGE_OUT``) and
returns received (pacs.004, with their outcome) were stored but not queryable. The views
read the message XML back through the same parser the lab uses, so a view row is what the
lab would see. A message that cannot be read is shown as UNREADABLE, never dropped.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from permutatio.ledger import EventStore
from permutatio.query import EXAMPLES, QuerySession, demo_day, example


@pytest.fixture(scope="module")
def day() -> Any:
    return demo_day()


@pytest.fixture(scope="module")
def session(day: Any) -> QuerySession:
    return QuerySession.snapshot(day.store)


def test_every_message_out_has_a_row(day: Any, session: QuerySession) -> None:
    rows = session.run("SELECT seq, msg_id, kind FROM v_messages_out ORDER BY seq").rows
    assert len(rows) == len(day.store.events("MESSAGE_OUT")) > 0
    assert all(r[1] and r[2] for r in rows)


def test_a_sent_payment_shows_its_uetr_and_amount(day: Any, session: QuerySession) -> None:
    sent = day.sent()
    rows = session.run(
        "SELECT uetr, amount, currency FROM v_messages_out WHERE kind = 'pacs.008'"
    ).rows
    assert {r[0] for r in rows} == set(sent)
    for uetr, amount, currency in rows:
        assert Decimal(amount) == sent[uetr].amount
        assert currency == sent[uetr].currency.value


def test_an_unreadable_message_is_shown_not_dropped() -> None:
    store = EventStore()
    store.append("out:x", "MESSAGE_OUT", {"xml": "not xml at all"})
    rows = QuerySession.snapshot(store).run("SELECT msg_id, kind FROM v_messages_out").rows
    assert rows == ((None, "UNREADABLE"),)


def test_every_return_received_has_a_row_with_an_outcome(day: Any, session: QuerySession) -> None:
    rows = session.run("SELECT return_id, outcome FROM v_returns ORDER BY seq").rows
    assert len(rows) >= 3
    outcomes = {r[1] for r in rows}
    assert {"APPLIED", "EXCESS_RETURN", "UNMATCHED_RETURN"} <= outcomes


def test_applied_returns_agree_with_the_labs_own_total(day: Any, session: QuerySession) -> None:
    rows = session.run(
        "SELECT original_uetr, SUM(cents(amount)) FROM v_returns "
        "WHERE outcome = 'APPLIED' GROUP BY original_uetr"
    ).rows
    assert rows
    for uetr, cents in rows:
        assert Decimal(cents) / 100 == day.returned(uetr)


def test_a_return_received_twice_is_one_row(day: Any, session: QuerySession) -> None:
    ids = [r[0] for r in session.run("SELECT return_id FROM v_returns").rows]
    assert len(ids) == len(set(ids))


def test_a_return_with_no_recorded_outcome_says_so() -> None:
    store = EventStore()
    lab_day = demo_day()
    first = lab_day.store.events("MESSAGE_IN")
    ret = next(e for e in first if "pacs.004" in e.payload["xml"])
    store.append("in:ret", "MESSAGE_IN", ret.payload)
    rows = QuerySession.snapshot(store).run("SELECT outcome FROM v_returns").rows
    assert rows == (("NO_OUTCOME_RECORDED",),)


def test_the_new_examples_run_and_end_with_a_question_mark(session: QuerySession) -> None:
    for name in ("messages-out", "returns", "returns-not-applied"):
        ex = example(name)
        assert ex.question.endswith("?")
        assert session.run(ex.sql).rows, name
    assert {"messages-out", "returns", "returns-not-applied"} <= {e.name for e in EXAMPLES}


def test_the_books_still_balance_with_the_scripted_returns(session: QuerySession) -> None:
    assert not session.run(example("unbalanced-postings").sql).rows
