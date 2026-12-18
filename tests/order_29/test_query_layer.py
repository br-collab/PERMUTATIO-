"""ORDER PERMUTATIO-29: a read-only query layer over the event store, with worked examples.

SIMULATOR, NO REAL MONEY, NOT A BANK.

Every decision the simulator takes is an event. A person, an auditor or an agent can ask
questions of those events in SQL, and cannot change them. The layer works on a snapshot copy
of the store, accepts SELECT only, and caps rows and run time.
"""

from __future__ import annotations

import json

import pytest

from permutatio.cli import main
from permutatio.query import (
    EXAMPLES,
    QueryRefused,
    QuerySession,
    demo_day,
    to_csv,
    to_json,
    to_table,
)

pytestmark = pytest.mark.filterwarnings("ignore")


@pytest.fixture(scope="module")
def session() -> QuerySession:
    return QuerySession.snapshot(demo_day().store)


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO events (idempotency_key, kind, payload, recorded_at, marker) "
        "VALUES ('x', 'X', '{}', 'now', 'm')",
        "DELETE FROM events",
        "UPDATE events SET kind = 'X'",
        "DROP TABLE events",
        "CREATE TABLE t (a)",
        "CREATE VIEW v AS SELECT 1",
        "ATTACH DATABASE 'other.db' AS other",
        "PRAGMA query_only = OFF",
        "SELECT load_extension('nothing')",
        "SELECT 1; DELETE FROM events",
        "",
    ],
)
def test_anything_but_a_select_is_refused(session: QuerySession, sql: str) -> None:
    with pytest.raises(QueryRefused):
        session.run(sql)


def test_the_real_store_is_never_touched() -> None:
    lab = demo_day()
    before = lab.store.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    snap = QuerySession.snapshot(lab.store)
    with pytest.raises(QueryRefused):
        snap.run("DELETE FROM events")
    assert lab.store.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == before


def test_the_snapshot_does_not_see_later_events() -> None:
    lab = demo_day()
    snap = QuerySession.snapshot(lab.store)
    count = snap.run("SELECT COUNT(*) AS n FROM v_events").rows[0][0]
    lab.release.halt("head.c", True)
    assert snap.run("SELECT COUNT(*) AS n FROM v_events").rows[0][0] == count
    assert QuerySession.snapshot(lab.store).run("SELECT COUNT(*) FROM v_events").rows[0][0] > count


def test_rows_are_capped_and_the_cap_is_reported(session: QuerySession) -> None:
    result = session.run("SELECT * FROM v_events", max_rows=3)
    assert len(result.rows) == 3 and result.truncated is True


def test_a_runaway_query_is_stopped(session: QuerySession) -> None:
    with pytest.raises(QueryRefused, match="too long|interrupted"):
        session.run(
            "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT COUNT(*) FROM c"
        )


def test_the_held_payment_is_explained(session: QuerySession) -> None:
    result = session.run("SELECT order_id, code, reason FROM v_why_held")
    assert result.rows and all(row[1] == "BENE" for row in result.rows)
    assert "call-back" in result.rows[0][2]


def test_the_beneficiary_history_shows_proposer_checker_and_number(
    session: QuerySession,
) -> None:
    result = session.run(
        "SELECT event, maker, checker, callback_reference FROM v_beneficiary_events "
        "WHERE event = 'VERIFIED' ORDER BY seq"
    )
    assert result.rows
    assert all(str(row[3]).startswith("SIM-TEL-") for row in result.rows)


def test_every_example_runs_and_returns_rows(session: QuerySession) -> None:
    assert len(EXAMPLES) >= 5
    for ex in EXAMPLES:
        assert ex.question.endswith("?") and ex.sql.strip().upper().startswith(("SELECT", "WITH"))
        rows = session.run(ex.sql).rows
        assert (not rows) if ex.expect_empty else rows, ex.name


def test_the_outputs_have_no_dashes_and_json_and_csv_parse(session: QuerySession) -> None:
    result = session.run(EXAMPLES[0].sql)
    for text in (to_table(result), to_csv(result), to_json(result)):
        assert "\u2013" not in text and "\u2014" not in text
    assert json.loads(to_json(result))["rows"]
    assert to_csv(result).splitlines()[0].split(",") == list(result.columns)


def test_the_command_lists_and_runs_examples(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["query", "--list"]) == 0
    listing = capsys.readouterr().out
    assert EXAMPLES[0].name in listing
    assert main(["query", "--example", EXAMPLES[0].name]) == 0
    out = capsys.readouterr().out
    assert "SIMULATOR, NO REAL MONEY, NOT A BANK" in out and EXAMPLES[0].question in out


def test_the_command_runs_json_and_refuses_a_write(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["query", "--sql", "SELECT code FROM v_why_held", "--format", "json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["rows"] and doc["marker"] == "SIMULATOR, NO REAL MONEY, NOT A BANK"
    assert main(["query", "--sql", "DELETE FROM events"]) == 2
    assert main(["query", "--example", "no-such-example"]) == 2
