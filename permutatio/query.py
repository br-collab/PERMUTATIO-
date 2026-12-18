"""A read-only query layer over the event store, with worked examples (ORDER PERMUTATIO-29).

SIMULATOR, NO REAL MONEY, NOT A BANK.

Every decision the simulator takes is an event. This module lets a person, an auditor or an
agent ask questions of those events in SQL and never change them:

- the query runs on a snapshot copy of the store, so it cannot touch the real one and does
  not see later events;
- only SELECT (and WITH) is accepted, enforced by the SQLite authorizer, not by reading the
  text, and the connection is also set query-only;
- rows and run time are capped.

The views turn the JSON payloads into columns a question can use. They add no facts: each is
a select over ``events``.
"""

from __future__ import annotations

import contextlib
import csv
import io
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from permutatio.ledger import EventStore
from permutatio.release import RuleRegister

MARKER = "SIMULATOR, NO REAL MONEY, NOT A BANK"
MAX_ROWS = 1000
# The demo desk's own clock is 2027-03-03 12:00 UTC and its agents are licensed for an hour.
DEMO_AS_OF = datetime(2027, 3, 3, 12, 30, tzinfo=UTC)
MAX_STEPS = 400  # progress callbacks of 1,000 virtual machine steps each


class QueryRefused(Exception):
    """The query was not run: it is not a plain read, or it ran too long."""


def _cents(amount: object) -> int | None:
    """Whole cents from a decimal text amount, exact, and only for exactly two decimals.

    Money is stored as text so no float ever touches it (the repository rule). SQL cannot add
    text exactly, so the views offer this as ``cents(amount)`` for totals. Any other shape
    gives NULL, never a rounded guess.
    """
    if not isinstance(amount, str) or re.fullmatch(r"-?[0-9]+\.[0-9]{2}", amount) is None:
        return None
    return int(amount.replace(".", ""))


def _status_at(as_of: datetime | None) -> Any:
    """SQL function ``status_at(status, expires)``: the status judged at ``as_of``.

    The same rule as ``Registry.status``: an agent whose status is active and whose licence
    ends at or before the moment is expired. Any other status stands. No moment, no answer.
    """

    def status_at(status: object, expires: object) -> str | None:
        if as_of is None or not isinstance(status, str):
            return None
        if (
            status == "active"
            and isinstance(expires, str)
            and as_of >= datetime.fromisoformat(expires)
        ):
            return "expired"
        return status

    return status_at


def _message_tables(conn: sqlite3.Connection, store: EventStore) -> None:
    """Read the stored message XML back through the lab's own parser (ORDER 38).

    Sent messages (``MESSAGE_OUT``) go to ``messages_out``. Received pacs.004 returns go to
    ``returns_received``. Money stays text. A sent message that cannot be read is kept as a row
    of kind UNREADABLE, so a defect shows in the answer instead of vanishing from it.
    """
    from permutatio.messages import model as m

    conn.execute(
        "CREATE TABLE messages_out (seq INTEGER PRIMARY KEY, msg_id TEXT, kind TEXT, "
        "created TEXT, sender TEXT, receiver TEXT, uetr TEXT, amount TEXT, currency TEXT)"
    )
    conn.execute(
        "CREATE TABLE returns_received (seq INTEGER PRIMARY KEY, msg_id TEXT, return_id TEXT, "
        "original_uetr TEXT, amount TEXT, currency TEXT, settlement_date TEXT, reason TEXT)"
    )
    for event in store.events("MESSAGE_OUT"):
        try:
            msg = m.parse(str(event.payload["xml"]))
        except (m.MessageError, KeyError, ValueError):
            conn.execute(
                "INSERT INTO messages_out (seq, kind) VALUES (?, 'UNREADABLE')", (event.seq,)
            )
            continue
        amount = getattr(msg, "amount", None)
        currency = getattr(msg, "currency", None)
        conn.execute(
            "INSERT INTO messages_out VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                event.seq, msg.msg_id, msg.KIND, msg.created.isoformat(), msg.sender.code,
                msg.receiver.code,
                getattr(msg, "uetr", None) or getattr(msg, "original_uetr", None),
                None if amount is None else str(amount),
                None if currency is None else getattr(currency, "value", str(currency)),
            ),
        )  # fmt: skip
    for event in store.events("MESSAGE_IN"):
        try:
            msg = m.parse(str(event.payload["xml"]))
        except (m.MessageError, KeyError, ValueError):
            continue
        if isinstance(msg, m.Pacs004):
            conn.execute(
                "INSERT INTO returns_received VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event.seq, msg.msg_id, msg.return_id, msg.original_uetr, str(msg.amount),
                    msg.currency.value, msg.settlement_date.isoformat(), msg.reason,
                ),
            )  # fmt: skip


_VIEWS = (
    """CREATE VIEW v_events AS
       SELECT seq, kind, recorded_at, payload FROM events""",
    """CREATE VIEW v_release_decisions AS
       SELECT seq,
              json_extract(payload, '$.order_id') AS order_id,
              json_extract(payload, '$.disposition') AS disposition,
              json_extract(payload, '$.code') AS code,
              json_extract(payload, '$.reason') AS reason,
              json_extract(payload, '$.rail') AS rail,
              json_extract(payload, '$.actor') AS actor,
              json_extract(payload, '$.now') AS decided_at
       FROM events WHERE kind = 'RELEASE_DECISION'""",
    """CREATE VIEW v_why_held AS
       SELECT d.* FROM v_release_decisions d
       WHERE d.disposition != 'PASS'
         AND d.seq = (SELECT MAX(x.seq) FROM v_release_decisions x
                      WHERE x.order_id = d.order_id)""",
    """CREATE VIEW v_decisions_with_rules AS
       SELECT d.seq, d.order_id, d.disposition, d.code, r.statement, r.charter
       FROM v_release_decisions d JOIN rules r ON r.code = d.code""",
    """CREATE VIEW v_decisions_with_reasons AS
       SELECT d.seq, d.order_id, d.disposition, d.code, x.reason_id, d.reason,
              r.template, r.expression
       FROM v_release_decisions d
       JOIN decision_reasons x ON x.seq = d.seq
       LEFT JOIN reasons r ON r.id = x.reason_id""",
    """CREATE VIEW v_orders AS
       SELECT *, cents(amount) AS amount_cents FROM (
         SELECT seq,
                json_extract(payload, '$.order_id') AS order_id,
                json_extract(payload, '$.order.principal') AS principal,
                json_extract(payload, '$.order.amount') AS amount,
                json_extract(payload, '$.order.currency') AS currency,
                json_extract(payload, '$.order.beneficiary_name') AS beneficiary_name,
                json_extract(payload, '$.order.beneficiary_account') AS beneficiary_account,
                json_extract(payload, '$.order.value_date') AS value_date,
                json_extract(payload, '$.maker') AS maker,
                json_extract(payload, '$.maker_is_agent') AS maker_is_agent,
                json_extract(payload, '$.digest') AS digest
         FROM events WHERE kind = 'ORDER_STAGED')""",
    """CREATE VIEW v_screenings AS
       SELECT seq,
              json_extract(payload, '$.order_id') AS order_id,
              json_extract(payload, '$.party') AS party,
              json_extract(payload, '$.result') AS result,
              json_extract(payload, '$.source') AS source,
              json_extract(payload, '$.note') AS note
       FROM events WHERE kind = 'SCREENING'""",
    """CREATE VIEW v_postings AS
       SELECT *, cents(amount) AS amount_cents FROM (
         SELECT e.seq AS seq, CAST(j.key AS INTEGER) AS line,
                json_extract(j.value, '$.account_id') AS account_id,
                json_extract(j.value, '$.amount') AS amount,
                json_extract(j.value, '$.state') AS state,
                json_extract(e.payload, '$.memo') AS memo
         FROM events e, json_each(e.payload, '$.lines') j WHERE e.kind = 'POSTING')""",
    """CREATE VIEW v_reservations AS
       SELECT *, cents(amount) AS amount_cents FROM (
         SELECT c.seq AS seq,
                json_extract(c.payload, '$.reservation_id') AS reservation_id,
                json_extract(c.payload, '$.payment_id') AS payment_id,
                json_extract(c.payload, '$.amount') AS amount,
                json_extract(c.payload, '$.currency') AS currency,
                json_extract(c.payload, '$.authority') AS authority,
                COALESCE((SELECT json_extract(s.payload, '$.status') FROM events s
                          WHERE s.kind = 'RESERVATION_STATUS'
                            AND json_extract(s.payload, '$.reservation_id')
                                = json_extract(c.payload, '$.reservation_id')
                          ORDER BY s.seq DESC LIMIT 1),
                         json_extract(c.payload, '$.status')) AS status
         FROM events c WHERE c.kind = 'RESERVATION_CREATED')""",
    """CREATE VIEW v_payment_trail AS
       SELECT json_extract(payload, '$.order_id') AS order_id, seq, 'staged' AS step,
              json_extract(payload, '$.maker') AS detail
       FROM events WHERE kind = 'ORDER_STAGED'
       UNION ALL
       SELECT json_extract(payload, '$.order_id'), seq, 'screened',
              json_extract(payload, '$.party') || ': ' || json_extract(payload, '$.result')
       FROM events WHERE kind = 'SCREENING'
       UNION ALL
       SELECT json_extract(payload, '$.order_id'), seq, 'approved',
              json_extract(payload, '$.checker')
       FROM events WHERE kind = 'APPROVAL'
       UNION ALL
       SELECT json_extract(payload, '$.order_id'), seq, 'decided',
              json_extract(payload, '$.disposition') || ' ' || json_extract(payload, '$.code')
              || ': ' || json_extract(payload, '$.reason')
       FROM events WHERE kind = 'RELEASE_DECISION'
       UNION ALL
       SELECT json_extract(payload, '$.order_id'), seq, 'released',
              json_extract(payload, '$.rail')
       FROM events WHERE kind = 'RELEASE_INTENT'""",
    """CREATE VIEW v_agents_base AS
       SELECT e.seq AS seq,
              json_extract(e.payload, '$.registry') AS registry,
              json_extract(e.payload, '$.instance') AS instance,
              json_extract(e.payload, '$.role') AS role,
              json_extract(e.payload, '$.principal') AS principal,
              json_extract(e.payload, '$.owner') AS owner,
              json_extract(e.payload, '$.scope') AS scope,
              json_extract(e.payload, '$.operator') AS operator,
              json_extract(e.payload, '$.model_version') AS model_version,
              json_extract(e.payload, '$.expires') AS expires,
              json_extract(e.payload, '$.keyed') AS keyed,
              COALESCE((SELECT json_extract(m.payload, '$.new.autonomy') FROM events m
                        WHERE m.kind = 'KYA_MANDATE_CHANGED'
                          AND json_extract(m.payload, '$.registry')
                              = json_extract(e.payload, '$.registry')
                          AND json_extract(m.payload, '$.instance')
                              = json_extract(e.payload, '$.instance')
                        ORDER BY m.seq DESC LIMIT 1),
                       json_extract(e.payload, '$.autonomy')) AS autonomy,
              COALESCE((SELECT json_extract(m.payload, '$.new.tools') FROM events m
                        WHERE m.kind = 'KYA_MANDATE_CHANGED'
                          AND json_extract(m.payload, '$.registry')
                              = json_extract(e.payload, '$.registry')
                          AND json_extract(m.payload, '$.instance')
                              = json_extract(e.payload, '$.instance')
                        ORDER BY m.seq DESC LIMIT 1),
                       json_extract(e.payload, '$.mandate_tools')) AS mandate_tools,
              COALESCE((SELECT CASE d.kind WHEN 'KYA_QUARANTINED' THEN 'quarantined'
                                  WHEN 'KYA_QUARANTINE_LIFTED' THEN 'active'
                                  ELSE json_extract(d.payload, '$.status') END
                        FROM events d
                        WHERE d.kind IN ('KYA_DISABLED', 'KYA_QUARANTINED',
                                         'KYA_QUARANTINE_LIFTED')
                          AND json_extract(d.payload, '$.registry')
                              = json_extract(e.payload, '$.registry')
                          AND json_extract(d.payload, '$.instance')
                              = json_extract(e.payload, '$.instance')
                        ORDER BY d.seq DESC LIMIT 1), 'active') AS status,
              (SELECT json_extract(d.payload, '$.by') FROM events d
               WHERE d.kind = 'KYA_DISABLED'
                 AND json_extract(d.payload, '$.registry') = json_extract(e.payload, '$.registry')
                 AND json_extract(d.payload, '$.instance') = json_extract(e.payload, '$.instance')
               ORDER BY d.seq DESC LIMIT 1) AS disabled_by
       FROM events e WHERE e.kind = 'KYA_ENROLLED'""",
    """CREATE VIEW v_agents AS
       SELECT b.*, status_at(b.status, b.expires) AS status_as_of
       FROM v_agents_base b""",
    """CREATE VIEW v_decision_reason_parts AS
       SELECT p.seq, json_extract(e.payload, '$.order_id') AS order_id,
              json_extract(e.payload, '$.code') AS code, p.position, p.part_id,
              r.template AS sentence
       FROM decision_reason_parts p
       JOIN events e ON e.seq = p.seq
       JOIN reasons r ON r.id = p.part_id""",
    """CREATE VIEW v_messages_out AS SELECT * FROM messages_out""",
    """CREATE VIEW v_returns AS
       SELECT r.seq, r.msg_id, r.return_id, r.original_uetr, r.amount, r.currency,
              r.settlement_date, r.reason,
              COALESCE(
                (SELECT 'APPLIED' FROM events a
                 WHERE a.kind = 'RETURN_APPLIED'
                   AND json_extract(a.payload, '$.return_id') = r.return_id LIMIT 1),
                (SELECT json_extract(x.payload, '$.kind') FROM events x
                 WHERE x.kind = 'EXCEPTION' AND x.idempotency_key = 'exc:' || r.return_id
                 LIMIT 1),
                'NO_OUTCOME_RECORDED') AS outcome
       FROM returns_received r""",
    """CREATE VIEW v_agent_handoffs AS
       SELECT seq,
              json_extract(payload, '$.handoff') AS handoff,
              json_extract(payload, '$.assignment') AS assignment,
              json_extract(payload, '$.stage') AS stage,
              json_extract(payload, '$.outcome') AS outcome,
              json_extract(payload, '$.disposition') AS disposition,
              json_extract(payload, '$.rule_code') AS rule_code,
              json_extract(payload, '$.reason_id') AS reason_id,
              json_extract(payload, '$.case') AS case_ref,
              json_extract(payload, '$.task') AS task,
              json_extract(payload, '$.sender.instance') AS sender,
              json_extract(payload, '$.recipient.instance') AS recipient,
              json_extract(payload, '$.checked_against_source') AS checked,
              json_extract(payload, '$.submitted_result') AS result,
              json_extract(payload, '$.at') AS at
       FROM events WHERE kind = 'KYA_HANDOFF'""",
    """CREATE VIEW v_agent_refusals AS
       SELECT seq, json_extract(payload, '$.handoff') AS handoff,
              json_extract(payload, '$.instance') AS instance,
              json_extract(payload, '$.rule_code') AS rule_code,
              json_extract(payload, '$.reason_id') AS reason_id,
              json_extract(payload, '$.at') AS at
       FROM events WHERE kind = 'KYA_REFUSAL'""",
    """CREATE VIEW v_agent_alerts AS
       SELECT seq, json_extract(payload, '$.instance') AS instance,
              json_extract(payload, '$.alert_id') AS alert_id,
              json_extract(payload, '$.severity') AS severity,
              json_extract(payload, '$.route') AS route,
              json_extract(payload, '$.refusals') AS refusals,
              json_extract(payload, '$.window_seconds') AS window_seconds,
              json_extract(payload, '$.rule_codes') AS rule_codes,
              json_extract(payload, '$.at') AS at
       FROM events WHERE kind = 'KYA_ALERT' AND json_extract(payload, '$.alert_id') IS NOT NULL""",
    """CREATE VIEW v_key_rotations AS
       SELECT seq, json_extract(payload, '$.instance') AS instance,
              json_extract(payload, '$.version') AS version,
              json_extract(payload, '$.reason') AS reason,
              json_extract(payload, '$.generated_by') AS generated_by,
              json_extract(payload, '$.held_in') AS held_in,
              json_extract(payload, '$.approved_by') AS approved_by,
              json_extract(payload, '$.overlap_seconds') AS overlap_seconds,
              json_extract(payload, '$.at') AS at
       FROM events WHERE kind = 'KYA_KEY_ROTATED'""",
    """CREATE VIEW v_agent_quarantines AS
       SELECT seq, json_extract(payload, '$.instance') AS instance,
              json_extract(payload, '$.reason') AS reason_id,
              json_extract(payload, '$.at') AS at
       FROM events WHERE kind = 'KYA_QUARANTINED'""",
    """CREATE VIEW v_authority AS
       SELECT seq, json_extract(payload, '$.action') AS action,
              json_extract(payload, '$.subject') AS subject,
              json_extract(payload, '$.approver') AS approver,
              json_extract(payload, '$.approval_id') AS approval_id,
              json_extract(payload, '$.valid_from') AS valid_from,
              json_extract(payload, '$.valid_to') AS valid_to,
              json_extract(payload, '$.used_at') AS used_at,
              recorded_at,
              CASE WHEN json_extract(payload, '$.used_at') >= json_extract(payload, '$.valid_from')
                    AND json_extract(payload, '$.used_at') < json_extract(payload, '$.valid_to')
                   THEN 1 ELSE 0 END AS within_window
       FROM events WHERE kind = 'KYA_APPROVAL_USED'""",
    """CREATE VIEW v_quarantine_lifts AS
       SELECT seq, json_extract(payload, '$.instance') AS instance,
              json_extract(payload, '$.at') AS at,
              json_extract(payload, '$.reason') AS reason,
              json_extract(payload, '$.approvers') AS approvers
       FROM events WHERE kind = 'KYA_QUARANTINE_LIFTED'""",
    """CREATE VIEW v_notice_escalations AS
       SELECT seq, json_extract(payload, '$.notice') AS notice,
              json_extract(payload, '$.instance') AS instance,
              json_extract(payload, '$.severity') AS severity,
              json_extract(payload, '$.to') AS escalated_to,
              json_extract(payload, '$.at') AS escalated_at,
              json_extract(payload, '$.overdue_seconds') AS overdue_seconds
       FROM events WHERE kind = 'KYA_NOTICE_ESCALATED'""",
    """CREATE VIEW v_notices AS
       SELECT e.seq,
              CASE e.kind WHEN 'KYA_NOTICE' THEN 'MANDATE_BREACH' ELSE 'ALERT' END AS kind,
              COALESCE(json_extract(e.payload, '$.alert_id'), 'MANDATE') AS alert_id,
              COALESCE(json_extract(e.payload, '$.severity'), 'CRITICAL') AS severity,
              COALESCE(json_extract(e.payload, '$.to'),
                       json_extract(e.payload, '$.route')) AS recipient,
              json_extract(e.payload, '$.instance') AS instance,
              json_extract(e.payload, '$.at') AS raised_at,
              a.by AS acknowledged_by, a.at AS acknowledged_at
       FROM events e
       LEFT JOIN (SELECT json_extract(payload, '$.notice') AS notice,
                         json_extract(payload, '$.by') AS by,
                         json_extract(payload, '$.at') AS at
                  FROM events WHERE kind = 'KYA_NOTICE_ACK') a ON a.notice = e.seq
       WHERE e.kind = 'KYA_NOTICE'
          OR (e.kind = 'KYA_ALERT' AND json_extract(e.payload, '$.alert_id') IS NOT NULL)""",
    """CREATE VIEW v_agent_handoffs_with_reasons AS
       SELECT h.*, r.template AS reason
       FROM v_agent_handoffs h LEFT JOIN reasons r ON r.id = h.reason_id""",
    """CREATE VIEW v_agent_mandate_changes AS
       SELECT seq, json_extract(payload, '$.instance') AS instance,
              json_extract(payload, '$.maker') AS maker,
              json_extract(payload, '$.checker') AS checker,
              json_extract(payload, '$.old.tools') AS old_tools,
              json_extract(payload, '$.new.tools') AS new_tools,
              json_extract(payload, '$.old.autonomy') AS old_autonomy,
              json_extract(payload, '$.new.autonomy') AS new_autonomy
       FROM events WHERE kind = 'KYA_MANDATE_CHANGED'""",
    """CREATE VIEW v_approvals AS
       SELECT seq,
              json_extract(payload, '$.order_id') AS order_id,
              json_extract(payload, '$.checker') AS checker,
              json_extract(payload, '$.second_channel') AS second_channel,
              json_extract(payload, '$.digest') AS digest
       FROM events WHERE kind = 'APPROVAL'""",
    """CREATE VIEW v_beneficiary_events AS
       SELECT seq, REPLACE(kind, 'BENEFICIARY_', '') AS event,
              json_extract(payload, '$.principal') AS principal,
              json_extract(payload, '$.account') AS account,
              json_extract(payload, '$.name') AS name,
              json_extract(payload, '$.maker') AS maker,
              json_extract(payload, '$.maker_is_agent') AS maker_is_agent,
              json_extract(payload, '$.checker') AS checker,
              json_extract(payload, '$.callback_reference') AS callback_reference,
              json_extract(payload, '$.by') AS revoked_by,
              json_extract(payload, '$.reason') AS reason
       FROM events
       WHERE kind IN ('BENEFICIARY_PROPOSED', 'BENEFICIARY_VERIFIED', 'BENEFICIARY_REVOKED')""",
    """CREATE VIEW v_model_calls AS
       SELECT seq,
              json_extract(payload, '$.call_id') AS call_id,
              json_extract(payload, '$.case') AS case_id,
              json_extract(payload, '$.model') AS model,
              json_extract(payload, '$.model_version') AS model_version,
              json_extract(payload, '$.prompt_version') AS prompt_version,
              json_extract(payload, '$.prompt_digest') AS prompt_digest,
              json_extract(payload, '$.inputs') AS inputs,
              json_extract(payload, '$.output_digest') AS output_digest
       FROM events WHERE kind = 'MODEL_CALL'""",
    """CREATE VIEW v_callback_changes AS
       SELECT seq,
              json_extract(payload, '$.principal') AS principal,
              json_extract(payload, '$.number') AS number,
              json_extract(payload, '$.change') AS change,
              json_extract(payload, '$.maker') AS maker,
              json_extract(payload, '$.checker') AS checker,
              json_extract(payload, '$.reason') AS reason
       FROM events WHERE kind = 'CALLBACK_NUMBER_CHANGED'""",
)

_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_RECURSIVE,
    sqlite3.SQLITE_FUNCTION,
}
_DENIED_FUNCTIONS = {"load_extension"}


def _authorizer(action: int, arg1: str | None, arg2: str | None, *_: Any) -> int:
    if action not in _ALLOWED_ACTIONS:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in _DENIED_FUNCTIONS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


@dataclass(frozen=True)
class QueryResult:
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    truncated: bool


class QuerySession:
    """A read-only snapshot of an event store."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @classmethod
    def snapshot(cls, store: EventStore, as_of: datetime | None = None) -> QuerySession:
        """A read-only copy of the store. ``as_of`` is the moment the views judge expiry by:
        the registry computes "expired" from a clock, and SQL has none. Without it,
        ``v_agents.status_as_of`` is NULL (unknown), never a guess."""
        if as_of is not None and as_of.tzinfo is None:
            raise ValueError("as_of needs a time zone, so expiry is judged the same everywhere")
        conn = sqlite3.connect(":memory:")
        conn.deserialize(store.conn.serialize())
        conn.execute(
            "CREATE TABLE rules (code TEXT PRIMARY KEY, dispositions TEXT, statement TEXT, "
            "charter TEXT, family TEXT)"
        )
        conn.executemany(
            "INSERT INTO rules VALUES (?, ?, ?, ?, ?)",
            [
                (r.code, ",".join(r.dispositions), r.statement, r.charter, r.family)
                for r in RuleRegister.load().rules.values()
            ],
        )
        conn.execute(
            "CREATE TABLE reasons (id TEXT PRIMARY KEY, code TEXT, disposition TEXT, "
            "template TEXT, expression TEXT, origin TEXT, part_of TEXT)"
        )
        register = RuleRegister.load()
        conn.executemany(
            "INSERT INTO reasons VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (r.id, r.code, r.disposition, r.template, r.expression, r.origin, r.part_of)
                for r in register.reasons.values()
            ],
        )
        conn.execute(
            "CREATE TABLE decision_reason_parts (seq INTEGER, position INTEGER, part_id TEXT, "
            "PRIMARY KEY (seq, position))"
        )
        conn.executemany(
            "INSERT INTO decision_reason_parts VALUES (?, ?, ?)",
            [
                (e.seq, i, part)
                for e in store.events("RELEASE_DECISION")
                for i, part in enumerate(
                    register.part_ids(e.payload["code"], e.payload["reason"]) or ()
                )
            ],
        )
        conn.execute("CREATE TABLE decision_reasons (seq INTEGER PRIMARY KEY, reason_id TEXT)")
        conn.executemany(
            "INSERT INTO decision_reasons VALUES (?, ?)",
            [
                (e.seq, register.reason_id(e.payload["code"], e.payload["reason"]))
                for e in store.events("RELEASE_DECISION")
            ],
        )
        _message_tables(conn, store)
        conn.create_function("cents", 1, _cents, deterministic=True)
        conn.create_function("status_at", 2, _status_at(as_of), deterministic=True)
        for view in _VIEWS:
            conn.execute(view)
        conn.execute("PRAGMA query_only = ON")
        conn.set_authorizer(_authorizer)
        return cls(conn)

    def run(self, sql: str, max_rows: int = MAX_ROWS) -> QueryResult:
        text = sql.strip().rstrip(";").strip()
        if not text or text.split(None, 1)[0].upper() not in ("SELECT", "WITH"):
            raise QueryRefused("only a SELECT is accepted: this layer reads and never writes")
        steps = 0

        def watchdog() -> int:
            nonlocal steps
            steps += 1
            return 1 if steps > MAX_STEPS else 0

        self._conn.set_progress_handler(watchdog, 1000)
        try:
            cur = self._conn.execute(text)
            rows = cur.fetchmany(max_rows + 1)
            columns = tuple(d[0] for d in cur.description or ())
        except sqlite3.OperationalError as exc:
            if "interrupted" in str(exc):
                raise QueryRefused("the query ran too long and was interrupted") from exc
            raise QueryRefused(f"the query was refused: {exc}") from exc
        except sqlite3.DatabaseError as exc:
            raise QueryRefused(f"the query was refused: {exc}") from exc
        except sqlite3.Warning as exc:
            raise QueryRefused(f"the query was refused: {exc}") from exc
        finally:
            self._conn.set_progress_handler(None, 0)
        return QueryResult(columns, tuple(tuple(r) for r in rows[:max_rows]), len(rows) > max_rows)


@dataclass(frozen=True)
class Example:
    name: str
    question: str
    sql: str
    expect_empty: bool = False  # a defect finder: no rows is the healthy answer


EXAMPLES: tuple[Example, ...] = (
    Example(
        "why-held",
        "Which payments are held, and why?",
        "SELECT order_id, code, reason FROM v_why_held ORDER BY seq",
    ),
    Example(
        "decision-rules",
        "Which rule produced each decision, in the rule's own words?",
        "SELECT order_id, disposition, code, statement, charter FROM v_decisions_with_rules "
        "ORDER BY seq",
    ),
    Example(
        "decision-reasons",
        "Which registered reason produced each decision, and what did it say?",
        "SELECT order_id, disposition, reason_id, reason FROM v_decisions_with_reasons "
        "ORDER BY seq",
    ),
    Example(
        "decision-reason-parts",
        "On this day, which computed decision reasons are made of which registered sentences?",
        "SELECT seq, order_id, code, position, part_id, sentence "
        "FROM v_decision_reason_parts ORDER BY seq, position",
        expect_empty=True,
    ),
    Example(
        "payment-trail",
        "What happened to each payment, step by step, from staging to release?",
        "SELECT order_id, seq, step, detail FROM v_payment_trail ORDER BY order_id, seq",
    ),
    Example(
        "orders",
        "Which payments were staged, for whom, for how much, and by whom?",
        "SELECT order_id, principal, amount, currency, beneficiary_name, maker, maker_is_agent "
        "FROM v_orders ORDER BY seq",
    ),
    Example(
        "agent-staged-orders",
        "Which payments did an agent stage, and how many approvals does each have?",
        "SELECT o.order_id, o.maker, o.amount, o.currency, "
        "(SELECT COUNT(*) FROM v_approvals a WHERE a.order_id = o.order_id) AS approvals "
        "FROM v_orders o WHERE o.maker_is_agent = 1 ORDER BY o.seq",
    ),
    Example(
        "screenings",
        "Who was screened for each payment, and what was the answer?",
        "SELECT order_id, party, result, source, note FROM v_screenings ORDER BY seq",
    ),
    Example(
        "reservations",
        "Where does each reservation of funds stand now?",
        "SELECT reservation_id, payment_id, amount, currency, authority, status "
        "FROM v_reservations ORDER BY seq",
    ),
    Example(
        "postings",
        "Which account lines did each posting move, and in what state?",
        "SELECT seq, line, account_id, amount, state, memo FROM v_postings ORDER BY seq, line",
    ),
    Example(
        "account-movement",
        "What is the net movement on each account, in whole cents?",
        "SELECT account_id, SUM(amount_cents) AS net_cents FROM v_postings "
        "GROUP BY account_id ORDER BY account_id",
    ),
    Example(
        "unbalanced-postings",
        "Does any posting fail to net to zero or carry an amount not in whole cents? "
        "(No rows is the healthy answer)?",
        "SELECT seq, SUM(amount_cents) AS net_cents, COUNT(*) AS lines FROM v_postings "
        "GROUP BY seq HAVING SUM(amount_cents) IS NOT 0 ORDER BY seq",
        expect_empty=True,
    ),
    Example(
        "agents",
        "Which agents are registered, who runs them, what may they do and are they still active?",
        "SELECT instance, role, principal, status, disabled_by, autonomy, mandate_tools "
        "FROM v_agents ORDER BY seq",
    ),
    Example(
        "messages-out",
        "Which messages did the bank send, to whom, and for which payment?",
        "SELECT seq, kind, msg_id, created, sender, receiver, uetr, amount, currency "
        "FROM v_messages_out ORDER BY seq",
    ),
    Example(
        "returns",
        "Which returns came back, and what became of each?",
        "SELECT seq, return_id, original_uetr, amount, currency, reason, outcome "
        "FROM v_returns ORDER BY seq",
    ),
    Example(
        "returns-not-applied",
        "Which returns were not credited back to the client, and why?",
        "SELECT seq, return_id, original_uetr, amount, currency, outcome "
        "FROM v_returns WHERE outcome != 'APPLIED' ORDER BY seq",
    ),
    Example(
        "agents-in-force",
        "Which agents are in force at the snapshot time, and which have expired or been revoked?",
        "SELECT instance, role, principal, expires, status_as_of FROM v_agents ORDER BY seq",
    ),
    Example(
        "agent-handoffs",
        "What did the agents ask of each other, and what did the control plane decide?",
        "SELECT assignment, stage, outcome, disposition, sender, recipient, task, checked "
        "FROM v_agent_handoffs ORDER BY seq",
    ),
    Example(
        "agent-decisions",
        "What did the control plane decide on each agent request or result, and why?",
        "SELECT seq, stage, outcome, disposition, reason_id, reason "
        "FROM v_agent_handoffs_with_reasons ORDER BY seq",
    ),
    Example(
        "agent-decisions-without-reason",
        "Which control plane decisions have no registered reason (none is the healthy answer)?",
        "SELECT seq, reason_id FROM v_agent_handoffs_with_reasons WHERE reason IS NULL "
        "ORDER BY seq",
        expect_empty=True,
    ),
    Example(
        "agent-alerts",
        "Which refusal alerts were raised, how severe, and who is told?",
        "SELECT alert_id, severity, instance, refusals, route FROM v_agent_alerts ORDER BY seq",
    ),
    Example(
        "notices-open",
        "Which notices are still waiting for a bank person to acknowledge them?",
        "SELECT seq, alert_id, severity, recipient, instance, raised_at FROM v_notices "
        "WHERE acknowledged_by IS NULL ORDER BY seq",
    ),
    Example(
        "key-rotations",
        "Which agent keys were rotated, why, and who generated and who holds them?",
        "SELECT instance, version, reason, generated_by, held_in, approved_by, at "
        "FROM v_key_rotations ORDER BY seq",
    ),
    Example(
        "agent-quarantines",
        "Which agents were stopped by the system, when, and under which reason?",
        "SELECT instance, reason_id, at FROM v_agent_quarantines ORDER BY seq",
    ),
    Example(
        "authority-record",
        "Who authorised each administrative action, for which agent, inside which window, "
        "and was it used inside that window?",
        "SELECT action, subject, approver, valid_from, valid_to, used_at, within_window "
        "FROM v_authority ORDER BY seq",
    ),
    Example(
        "quarantine-lifts",
        "Which quarantines were lifted, by whom, and why?",
        "SELECT instance, at, approvers, reason FROM v_quarantine_lifts ORDER BY seq",
    ),
    Example(
        "notice-escalations",
        "Which overdue notices were escalated, to whom, and how late were they?",
        "SELECT notice, instance, severity, escalated_to, overdue_seconds "
        "FROM v_notice_escalations ORDER BY seq",
    ),
    Example(
        "agent-refusals",
        "How often was each agent refused?",
        "SELECT instance, COUNT(*) AS refusals FROM v_agent_refusals "
        "GROUP BY instance ORDER BY refusals DESC, instance",
    ),
    Example(
        "agent-mandate-changes",
        "Who changed an agent's mandate, who checked it, and from what to what?",
        "SELECT instance, maker, checker, old_tools, new_tools, old_autonomy, new_autonomy "
        "FROM v_agent_mandate_changes ORDER BY seq",
    ),
    Example(
        "unvalidated-handoffs",
        "Was any agent result accepted without a check against its source, "
        "which charter 8.9 allows never (no rows is the healthy answer)?",
        "SELECT seq, assignment, sender, recipient, at FROM v_agent_handoffs "
        "WHERE outcome = 'accepted' AND checked = 0 ORDER BY seq",
        expect_empty=True,
    ),
    Example(
        "decisions",
        "What did the release engine decide for each payment, in order?",
        "SELECT seq, order_id, disposition, code, rail FROM v_release_decisions ORDER BY seq",
    ),
    Example(
        "who-verified",
        "Who verified each beneficiary, and on which number on file?",
        "SELECT account, name, maker, checker, callback_reference FROM v_beneficiary_events "
        "WHERE event = 'VERIFIED' ORDER BY seq",
    ),
    Example(
        "agent-proposed",
        "Which beneficiaries did an agent propose that a human then verified?",
        "SELECT p.account, p.maker AS proposed_by, v.checker AS verified_by "
        "FROM v_beneficiary_events p JOIN v_beneficiary_events v "
        "ON v.account = p.account AND v.name = p.name AND v.event = 'VERIFIED' "
        "WHERE p.event = 'PROPOSED' AND p.maker_is_agent = 1 ORDER BY v.seq",
    ),
    Example(
        "approvals",
        "Who approved each payment, and did it use a second channel?",
        "SELECT order_id, checker, second_channel FROM v_approvals ORDER BY seq",
    ),
    Example(
        "number-changes",
        "Who changed a call-back number on file, and why?",
        "SELECT principal, number, change, maker, checker, reason FROM v_callback_changes "
        "ORDER BY seq",
    ),
    Example(
        "revoked",
        "Which beneficiaries have been revoked, by whom and why?",
        "SELECT account, name, revoked_by, reason FROM v_beneficiary_events "
        "WHERE event = 'REVOKED' ORDER BY seq",
    ),
    Example(
        "model-calls",
        "Which model calls are on the record, with which versions and inputs?",
        "SELECT call_id, case_id, model, model_version, prompt_version, inputs "
        "FROM v_model_calls ORDER BY seq",
    ),
    Example(
        "event-counts",
        "How many events of each kind does the day hold?",
        "SELECT kind, COUNT(*) AS events FROM v_events GROUP BY kind ORDER BY events DESC, kind",
    ),
)


def example(name: str) -> Example:
    for ex in EXAMPLES:
        if ex.name == name:
            return ex
    raise QueryRefused(f"no example named {name}: try --list")


def demo_day() -> Any:
    """A synthetic day with a held payment, a call-back, a number change and a revocation."""
    from permutatio.messages.lab import MessageLab, NotReleased

    bw = "SIM-CLI-BRIGHTWELL"
    lab = MessageLab.fresh(seed=13)
    first = lab.instruct_and_reserve(bw, "12000.00", "USD")
    lab.approve_as_client(first)
    lab.send(first)
    changed = lab.order_of(first)
    _scripted_returns(lab)  # before the held payments, so the day still ends on a held one
    new_account = lab.instruct_and_reserve(
        bw, "12000.00", "USD", creditor=_with_account(changed.beneficiary_name, "SIM-EXT-CHANGED")
    )
    lab.authorize(new_account, "brightwell.treasurer")
    with contextlib.suppress(NotReleased):
        lab.send(new_account)
    lab.release.propose_callback_change("ops.a", bw, "SIM-TEL-BRIGHTWELL-0009", "add", "moved")
    lab.release.approve_callback_change("risk.b", bw, "SIM-TEL-BRIGHTWELL-0009", "add")
    lab.verify_beneficiary(new_account, callback_reference="SIM-TEL-BRIGHTWELL-0009")
    lab.send(new_account)
    third = lab.instruct_and_reserve(
        bw, "5000.00", "USD", creditor=_with_account(changed.beneficiary_name, "SIM-EXT-CHANGED")
    )
    lab.authorize(third, "brightwell.treasurer")
    lab.release.revoke_beneficiary(
        "risk.b", bw, "SIM-EXT-CHANGED", changed.beneficiary_name, "account reported compromised"
    )
    with contextlib.suppress(NotReleased):
        lab.send(third)
    _scripted_explanation(lab)
    _scripted_agent_desk(lab)
    return lab


def _scripted_returns(lab: Any) -> None:
    """One settled payment with three returns: a part return that is credited, one larger than
    what is still returnable, and one for a payment nobody sent (ORDER PERMUTATIO-38)."""
    pay = lab.settled_payment("SIM-CLI-BRIGHTWELL", "750.00", "USD")
    lab.receive(lab.street.return_funds(pay, "AC03", amount="300.00", return_id="SIM-RTR-DEMO-A"))
    lab.receive(lab.street.return_funds(pay, "AC03", amount="600.00", return_id="SIM-RTR-DEMO-B"))
    lab.receive(lab.street.return_funds_unknown_uetr("100.00", "USD"))


def _scripted_agent_desk(lab: Any) -> None:
    """A small agent desk on the same store: one case handed on and checked, one request
    refused, a mandate widened by two people, and one agent revoked (ORDER PERMUTATIO-36)."""
    from permutatio.alert_policy import AlertPolicy
    from permutatio.kya import AgentMandate, Refused
    from permutatio.orchestration_demo import Case, Desk, Evidence
    from permutatio.release import Directory

    desk = Desk("Commercial / USD-EUR", store=lab.store, policy=AlertPolicy.load())
    case = Case("SIM-DESK-CASE-1", "Commercial / USD-EUR", Evidence.CLEARER_RECEIPT_MISSING)
    desk.run(case)
    with contextlib.suppress(Refused):  # an investigator may not ask a client treasury to observe
        desk.control.assign(
            case, desk.workers["investigations"], desk.workers["reconciliation"], "observe"
        )
    from datetime import timedelta as _td

    from permutatio.approvals import (
        ACTION_CHANGE_MANDATE,
        make_approval,
        mandate_params,
        stand_in_signer,
        stand_in_verify,
    )

    widened = AgentMandate(frozenset({"investigate", "observe"}), "A1")
    at = datetime(2027, 3, 3, 12, 0, tzinfo=UTC)
    keys = Directory.load().signing_keys
    desk.registry.approval_verifier = stand_in_verify  # no private key exists in the repository
    desk.registry.change_mandate(
        "SIM-reconciliation",
        widened,
        approvals=tuple(
            make_approval(
                action=ACTION_CHANGE_MANDATE,
                subject="SIM-reconciliation",
                params=mandate_params(widened.tools, widened.autonomy),
                approver=person,
                valid_from=at - _td(minutes=5),
                valid_to=at + _td(hours=1),
                sign=stand_in_signer(keys[person]),
            )
            for person in ("P-ALICE", "P-BOB")
        ),
        now=at,
    )
    desk.registry.disable("SIM-investigations", "revoked", by="P-BOB")
    # The system stops the client treasury agent for a request outside its mandate, and two
    # registered bank people later lift it, each signing the exact action (ORDER 48b).
    from permutatio.approvals import ACTION_LIFT_QUARANTINE, lift_params

    desk.registry.quarantine("SIM-client treasury", at + _td(minutes=2), "KYAM-02")
    lifted_at = at + _td(minutes=40)
    why = "mandate reviewed, the request was a data entry mistake"
    desk.registry.lift_quarantine(
        "SIM-client treasury",
        reason=why,
        approvals=tuple(
            make_approval(
                action=ACTION_LIFT_QUARANTINE,
                subject="SIM-client treasury",
                params=lift_params(why),
                approver=person,
                valid_from=lifted_at - _td(minutes=5),
                valid_to=lifted_at + _td(hours=1),
                sign=stand_in_signer(keys[person]),
            )
            for person in ("P-CARA", "P-HTB")
        ),
        now=lifted_at,
    )
    from dataclasses import replace as _replace

    from permutatio.key_policy import KeyPolicy, Rotator
    from permutatio.notices import NoticeBoard, acknowledge
    from permutatio.release import Directory

    # A keyed pricing agent whose key is 31 days old: the automated rotator replaces it.
    # The keys are labelled stand-ins, and only their digests are ever recorded (ORDER 45).
    desk.registry.key_policy = KeyPolicy.load()
    template = desk.registry.authenticate(desk.workers["reconciliation"])
    desk.registry.enroll(
        _replace(template, instance="SIM-fx-quoter", owner="owner of fx quoter", role="FX pricing"),
        mandate=AgentMandate(frozenset({"quote FX"}), "A1"),
        public_key="SIM-PUBKEY-FX-1",
        key_since=datetime(2027, 2, 1, 12, 0, tzinfo=UTC),
    )
    Rotator(desk.registry, desk.registry.key_policy, lambda i, v: f"SIM-PUBKEY-FX-{v}").run(
        datetime(2027, 3, 3, 12, 0, tzinfo=UTC)
    )

    bank_notice = next(
        n for n in NoticeBoard.from_events(lab.store.events()).all() if n.kind == "ALERT"
    )
    acknowledge(
        lab.store,
        Directory.load(),
        bank_notice.seq,
        "P-ALICE",
        datetime(2027, 3, 3, 12, 5, tzinfo=UTC),
    )
    # The bank's own deadline for a critical notice has passed by 14:00 with nobody answering the
    # mandate breach, so it goes up to the escalation route in the alert policy (ORDER 48b).
    from permutatio.notices import escalate_overdue

    escalate_overdue(lab.store, datetime(2027, 3, 3, 14, 0, tzinfo=UTC))


def _scripted_explanation(lab: Any) -> None:
    """A stand-in for a model asked why a payment was held: one cited statement, one not.
    No model is called (ORDER PERMUTATIO-30)."""
    from permutatio.model_record import ModelLog

    held = lab.store.events("RELEASE_DECISION")[-1]
    raw = json.dumps(
        {
            "statements": [
                {
                    "text": f"{held.payload['order_id']} was held with code BENE.",
                    "citations": [{"seq": held.seq, "quote": "BENE"}],
                },
                {"text": "The supplier is probably a fraud.", "citations": []},
            ]
        }
    )
    ModelLog(lab.store).record(
        case=str(held.payload["order_id"]), model="scripted-stand-in", model_version="0",
        prompt_version="why-held-1", prompt="Explain why this payment was held.",
        inputs=[held.seq], raw_output=raw,
    )  # fmt: skip


def _with_account(name: str, account: str) -> Any:
    from permutatio.messages.lab import STREET_PARTY

    return STREET_PARTY.__class__(**{**vars(STREET_PARTY), "name": name, "account": account})


def _cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return text if len(text) <= 80 else text[:77] + "..."


def to_table(result: QueryResult) -> str:
    cells = [[_cell(v) for v in row] for row in result.rows]
    widths = [max([len(c)] + [len(r[i]) for r in cells]) for i, c in enumerate(result.columns)]
    line = "  ".join(c.ljust(w) for c, w in zip(result.columns, widths, strict=True))
    out = [line.rstrip(), "  ".join("." * w for w in widths)]
    out += ["  ".join(v.ljust(w) for v, w in zip(r, widths, strict=True)).rstrip() for r in cells]
    if result.truncated:
        out.append(f"(only the first {len(result.rows)} rows are shown)")
    return "\n".join(out)


def to_csv(result: QueryResult) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(result.columns)
    writer.writerows(result.rows)
    return buf.getvalue()


def to_json(result: QueryResult) -> str:
    return json.dumps(
        {
            "marker": MARKER,
            "columns": list(result.columns),
            "rows": [list(r) for r in result.rows],
            "truncated": result.truncated,
        },
        indent=2,
    )
