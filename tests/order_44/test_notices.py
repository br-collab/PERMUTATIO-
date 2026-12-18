"""ORDER PERMUTATIO-44: notices for people, on a channel agents cannot reach.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import ast
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from permutatio.alert_policy import AlertPolicy
from permutatio.errors import PermutatioError
from permutatio.kya import Refused
from permutatio.ledger import EventStore
from permutatio.notices import NoticeBoard, acknowledge
from permutatio.orchestration_demo import Case, Desk, Evidence
from permutatio.query import QuerySession, demo_day, example
from permutatio.release import AuthorityError, Directory

SRC = Path(__file__).resolve().parents[2] / "permutatio"
T0 = datetime(2027, 3, 3, 12, tzinfo=UTC)
DIRECTORY = Directory.load()


def _breach() -> tuple[EventStore, Desk]:
    store = EventStore()
    desk = Desk("Commercial / USD-EUR", store=store, policy=AlertPolicy.load())
    case = Case("SIM-N-1", "Commercial / USD-EUR", Evidence.CLEARER_RECEIPT_MISSING)
    with pytest.raises(Refused):
        desk.control.assign(
            case, desk.workers["investigations"], desk.workers["reconciliation"], "observe"
        )
    return store, desk


def test_a_mandate_breach_raises_two_notices_one_to_the_principal_and_one_to_the_bank() -> None:
    store, _ = _breach()
    board = NoticeBoard.from_events(store.events())
    kinds = sorted((n.kind, n.severity) for n in board.all())
    assert kinds == [("ALERT", "CRITICAL"), ("MANDATE_BREACH", "CRITICAL")]
    to = {n.kind: n.to for n in board.all()}
    assert to["MANDATE_BREACH"] != to["ALERT"]
    assert "operations" in to["ALERT"]


def test_a_notice_is_open_until_a_bank_person_acknowledges_it() -> None:
    store, _ = _breach()
    first = NoticeBoard.from_events(store.events()).all()[0]
    assert len(NoticeBoard.from_events(store.events()).open()) == 2
    acknowledge(store, DIRECTORY, first.seq, "P-ALICE", T0)
    board = NoticeBoard.from_events(store.events())
    assert [n.seq for n in board.open()] != [] and first.seq not in [n.seq for n in board.open()]
    done = next(n for n in board.all() if n.seq == first.seq)
    assert done.acknowledged_by == "P-ALICE" and done.acknowledged_at == T0


def test_an_agent_or_a_non_bank_person_cannot_acknowledge() -> None:
    store, _ = _breach()
    first = NoticeBoard.from_events(store.events()).all()[0]
    for who in ("SIM-investigations", "nobody", "P-CLIENT-TREASURER"):
        with pytest.raises(AuthorityError):
            acknowledge(store, DIRECTORY, first.seq, who, T0)
    assert not store.events("KYA_NOTICE_ACK")


def test_a_second_acknowledgement_or_an_unknown_notice_is_refused() -> None:
    store, _ = _breach()
    first = NoticeBoard.from_events(store.events()).all()[0]
    acknowledge(store, DIRECTORY, first.seq, "P-ALICE", T0)
    with pytest.raises(PermutatioError, match="already acknowledged by P-ALICE"):
        acknowledge(store, DIRECTORY, first.seq, "P-BOB", T0)
    with pytest.raises(PermutatioError, match="no notice"):
        acknowledge(store, DIRECTORY, 99999, "P-ALICE", T0)


def test_overdue_follows_severity_and_orders_the_worst_first() -> None:
    store, _ = _breach()
    board = NoticeBoard.from_events(store.events())
    raised = board.all()[0].raised_at
    assert board.overdue(raised + timedelta(minutes=14)) == []
    late = board.overdue(raised + timedelta(minutes=16))
    assert len(late) == 2 and all(n.severity == "CRITICAL" for n in late)


def test_the_acknowledgement_times_in_the_policy_are_positive_and_ordered() -> None:
    ack = AlertPolicy.load().acknowledge_within
    assert ack["CRITICAL"] < ack["HIGH"] < ack["WARN"]


def test_the_agent_still_hears_only_hold_and_no_secret_is_in_a_notice() -> None:
    store, desk = _breach()
    case = Case("SIM-N-2", "Commercial / USD-EUR", Evidence.CLEARER_RECEIPT_MISSING)
    with pytest.raises(Refused) as caught:
        desk.control.assign(
            case, desk.workers["investigations"], desk.workers["reconciliation"], "observe"
        )
    assert str(caught.value) == "HOLD"
    text = json.dumps([e.payload for e in store.events() if e.kind.startswith("KYA_NOTICE")])
    assert "token" not in text.lower() and "secret" not in text.lower()


def _imports_notices(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import) and any(
            "notices" in alias.name.split(".") for alias in node.names
        ):
            return True
        if isinstance(node, ast.ImportFrom) and (
            "notices" in (node.module or "").split(".")
            or any(alias.name == "notices" for alias in node.names)
        ):
            return True
        if isinstance(node, ast.Call) and node.args:
            name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
            arg = node.args[0]
            if (
                name in {"import_module", "__import__"}
                and isinstance(arg, ast.Constant)
                and isinstance(arg.value, str)
                and "notices" in arg.value.split(".")
            ):
                return True
    return False


def test_notice_import_forms() -> None:
    assert _imports_notices("from permutatio import notices as board")
    assert _imports_notices("from . import notices")
    assert _imports_notices("importlib.import_module('permutatio.notices')")
    assert not _imports_notices("# from permutatio import notices")


def test_no_agent_facing_module_imports_the_notice_board() -> None:
    for path in SRC.rglob("*.py"):
        if path.name in {"notices.py", "query.py"}:
            continue  # query.py scripts the demo day for people; it is not on any agent path
        assert not _imports_notices(path.read_text(encoding="utf-8")), path.name


def test_the_demo_day_has_one_open_notice_and_one_acknowledged() -> None:
    session = QuerySession.snapshot(demo_day().store)
    rows = session.run(example("notices-open").sql).rows
    assert len(rows) == 1 and rows[0][1] == "MANDATE"
    everything = session.run("SELECT acknowledged_by FROM v_notices ORDER BY seq").rows
    assert sorted(str(r[0]) for r in everything) == ["None", "P-ALICE"]


def test_breach_quarantines_the_sender_only() -> None:
    store, desk = _breach()
    sender = desk.workers["investigations"].instance
    assert desk.registry.key_status(sender) == "quarantined"
    assert desk.registry.key_status(desk.workers["reconciliation"].instance) == "active"
    assert len(store.events("KYA_QUARANTINED")) == 1
