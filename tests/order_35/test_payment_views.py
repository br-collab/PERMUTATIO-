"""ORDER PERMUTATIO-35: the query layer reads payments, not just decisions.

SIMULATOR, NO REAL MONEY, NOT A BANK.

ORDER 29 gave views over the release decisions, approvals, beneficiaries and model calls. A
person could not yet ask what happened to a payment from staging to posting. These views add
the order, its screening, its reservation and its postings, and a trail that joins them. Each
view is a select over ``events``: it adds no fact. Every test reads the raw events a second
way, in Python, and compares.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from permutatio.query import EXAMPLES, QueryRefused, QuerySession, demo_day, example


@pytest.fixture(scope="module")
def day() -> object:
    return demo_day()


def _run(day: object, sql: str) -> list[tuple[object, ...]]:
    return list(QuerySession.snapshot(day.store).run(sql).rows)  # type: ignore[attr-defined]


def _events(day: object, kind: str) -> list[object]:
    return day.store.events(kind)  # type: ignore[attr-defined]


def test_orders_match_the_staged_events(day: object) -> None:
    rows = _run(
        day,
        "SELECT order_id, principal, amount, currency, beneficiary_account, maker, "
        "maker_is_agent, digest FROM v_orders ORDER BY seq",
    )
    staged = _events(day, "ORDER_STAGED")
    assert len(rows) == len(staged) >= 3
    for row, e in zip(rows, staged, strict=True):
        o = e.payload["order"]  # type: ignore[attr-defined]
        assert row == (
            e.payload["order_id"],  # type: ignore[attr-defined]
            o["principal"],
            o["amount"],
            o["currency"],
            o["beneficiary_account"],
            e.payload["maker"],  # type: ignore[attr-defined]
            int(e.payload["maker_is_agent"]),  # type: ignore[attr-defined]
            e.payload["digest"],  # type: ignore[attr-defined]
        )


def test_amount_cents_is_exact_and_only_for_two_decimal_amounts(day: object) -> None:
    for amount, cents in _run(day, "SELECT amount, amount_cents FROM v_orders"):
        assert cents == int(Decimal(str(amount)) * 100)
    for amount, cents in _run(day, "SELECT amount, amount_cents FROM v_postings"):
        assert cents == int(Decimal(str(amount)) * 100)


def test_the_amount_itself_is_text_never_a_float(day: object) -> None:
    rows = _run(day, "SELECT typeof(amount), typeof(amount_cents) FROM v_orders")
    assert set(rows) == {("text", "integer")}


def test_screenings_match(day: object) -> None:
    rows = _run(day, "SELECT order_id, party, result, source FROM v_screenings ORDER BY seq")
    want = [
        (e.payload["order_id"], e.payload["party"], e.payload["result"], e.payload["source"])  # type: ignore[attr-defined]
        for e in _events(day, "SCREENING")
    ]
    assert rows == want and rows


def test_postings_flatten_every_line(day: object) -> None:
    rows = _run(day, "SELECT seq, account_id, amount, state FROM v_postings ORDER BY seq, line")
    want = [
        (e.seq, ln["account_id"], ln["amount"], ln["state"])  # type: ignore[attr-defined]
        for e in _events(day, "POSTING")
        for ln in e.payload["lines"]  # type: ignore[attr-defined]
    ]
    assert rows == want and rows


def test_every_posting_nets_to_zero_so_the_defect_finder_is_empty(day: object) -> None:
    for e in _events(day, "POSTING"):
        assert sum(Decimal(ln["amount"]) for ln in e.payload["lines"]) == 0  # type: ignore[attr-defined]
    ex = example("unbalanced-postings")
    assert _run(day, ex.sql) == []


def test_the_defect_finder_does_find_an_unbalanced_posting() -> None:
    day = demo_day()
    day.store.append(  # type: ignore[attr-defined]
        "test:unbalanced",
        "POSTING",
        {
            "disposition": None,
            "memo": "deliberately wrong",
            "value_date": None,
            "lines": [
                {"account_id": "A", "amount": "10.00", "state": "SETTLED_CASH"},
                {"account_id": "B", "amount": "-9.99", "state": "SETTLED_CASH"},
            ],
        },
    )
    rows = QuerySession.snapshot(day.store).run(example("unbalanced-postings").sql).rows  # type: ignore[attr-defined]
    assert len(rows) == 1
    assert rows[0][1] == 1  # one cent out


def test_reservations_show_the_latest_status(day: object) -> None:
    rows = dict(
        _run(day, "SELECT reservation_id, status FROM v_reservations")  # type: ignore[arg-type]
    )
    latest: dict[str, str] = {}
    for e in _events(day, "RESERVATION_CREATED"):
        latest[e.payload["reservation_id"]] = e.payload["status"]  # type: ignore[attr-defined]
    for e in _events(day, "RESERVATION_STATUS"):
        latest[e.payload["reservation_id"]] = e.payload["status"]  # type: ignore[attr-defined]
    assert rows == latest and rows


def test_the_trail_orders_one_payments_steps_by_sequence(day: object) -> None:
    first = _run(day, "SELECT order_id FROM v_orders ORDER BY seq LIMIT 1")[0][0]
    trail = _run(
        day, f"SELECT seq, step FROM v_payment_trail WHERE order_id = '{first}' ORDER BY seq"
    )
    steps = [s for _, s in trail]
    assert steps[0] == "staged"
    assert "approved" in steps and "released" in steps
    assert steps.index("staged") < steps.index("approved") < steps.index("decided")
    assert [q for q, _ in trail] == sorted(q for q, _ in trail)


def test_the_trail_of_a_held_payment_ends_in_a_hold(day: object) -> None:
    held = _run(day, "SELECT order_id FROM v_why_held ORDER BY seq LIMIT 1")[0][0]
    trail = _run(
        day, f"SELECT step, detail FROM v_payment_trail WHERE order_id = '{held}' ORDER BY seq"
    )
    last_decision = [d for s, d in trail if s == "decided"][-1]
    assert "HOLD" in str(last_decision) or "BLOCK" in str(last_decision)


def test_every_new_example_runs(day: object) -> None:
    names = {"payment-trail", "orders", "screenings", "postings", "agent-staged-orders",
             "reservations", "account-movement", "unbalanced-postings"}  # fmt: skip
    assert names <= {e.name for e in EXAMPLES}
    session = QuerySession.snapshot(day.store)  # type: ignore[attr-defined]
    for name in names:
        res = session.run(example(name).sql)
        assert not res.truncated
        assert bool(res.rows) == (not example(name).expect_empty), name


def test_account_movement_sums_in_integer_cents(day: object) -> None:
    rows = dict(_run(day, example("account-movement").sql))  # type: ignore[arg-type]
    want: dict[str, int] = {}
    for e in _events(day, "POSTING"):
        for ln in e.payload["lines"]:  # type: ignore[attr-defined]
            want[ln["account_id"]] = want.get(ln["account_id"], 0) + int(
                Decimal(ln["amount"]) * 100
            )
    assert {k: v for k, v in rows.items()} == want


def test_the_new_views_stay_read_only(day: object) -> None:
    session = QuerySession.snapshot(day.store)  # type: ignore[attr-defined]
    for sql in (
        "DELETE FROM v_orders",
        "UPDATE events SET payload = '{}'",
        "SELECT load_extension('x')",
    ):
        with pytest.raises(QueryRefused):
            session.run(sql)


def test_cents_is_exact_and_refuses_anything_that_is_not_two_decimals(day: object) -> None:
    row = _run(
        day,
        "SELECT cents('12.50'), cents('-0.01'), cents('12.5'), cents('12.505'), cents('1e3'), "
        "cents('1.2.34'), cents('abc'), cents(NULL), cents(12.5)",
    )[0]
    assert row == (1250, -1, None, None, None, None, None, None, None)
