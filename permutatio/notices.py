"""Notices for people, on a channel the agents cannot reach (ORDER PERMUTATIO-44).

SIMULATOR, NO REAL MONEY, NOT A BANK. Nothing is sent: a notice is a record, and this module
reads and acknowledges records. It is how the bank shows that a person was told.

Charter 8.8 rule 1: an action outside a mandate is BLOCK, logged, and the principal is notified
through a separate channel. Until now the notice was only written down. Here a notice can be
acknowledged by a named bank person, can be overdue, and can be listed.

The channel is separate in three ways, each tested:
1. no agent-facing module imports this one, so an agent has no way to read or acknowledge;
2. only registered bank staff may acknowledge, and an agent is not bank staff;
3. the content names rules and counts, never a secret, and the agent still hears only HOLD.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from permutatio.alert_policy import AlertPolicy
from permutatio.errors import PermutatioError
from permutatio.ledger import EventRecord, EventStore
from permutatio.release import AuthorityError, Directory

MANDATE = "MANDATE"
"""The alert id used for the principal's notice of a mandate breach (charter 8.8 rule 1)."""


@dataclass(frozen=True)
class Notice:
    seq: int
    """The event that raised it. This is the notice's id."""
    kind: str
    """MANDATE_BREACH (to the principal) or ALERT (to a bank route)."""
    alert_id: str
    severity: str
    to: str
    instance: str
    subject: str
    raised_at: datetime
    due: datetime
    acknowledged_by: str | None
    acknowledged_at: datetime | None
    escalated_to: str | None = None
    """The route an overdue notice went up to (ORDER 48b). Kept even after it is acknowledged."""
    escalated_at: datetime | None = None

    def state(self, now: datetime) -> str:
        """OPEN, OVERDUE, ACKNOWLEDGED ON TIME or ACKNOWLEDGED LATE.

        A late acknowledgement stays late: the deadline breach is part of the record.
        """
        if self.acknowledged_at is None:
            return "OVERDUE" if now > self.due else "OPEN"
        return "ACKNOWLEDGED LATE" if self.acknowledged_at > self.due else "ACKNOWLEDGED ON TIME"


class NoticeBoard:
    """Every notice, with its acknowledgement, rebuilt from the events."""

    def __init__(self, notices: list[Notice]) -> None:
        self._notices = notices

    @classmethod
    def from_events(
        cls, events: Iterable[EventRecord], policy: AlertPolicy | None = None
    ) -> NoticeBoard:
        policy = policy or AlertPolicy.load()
        rows = list(events)
        acks = {int(e.payload["notice"]): e.payload for e in rows if e.kind == "KYA_NOTICE_ACK"}
        ups = {
            int(e.payload["notice"]): e.payload for e in rows if e.kind == "KYA_NOTICE_ESCALATED"
        }
        out: list[Notice] = []
        for e in rows:
            p: dict[str, Any] = e.payload
            if e.kind == "KYA_NOTICE":
                kind, alert_id, severity, to = "MANDATE_BREACH", MANDATE, "CRITICAL", p["to"]
                subject = f"{p['instance']} asked outside its mandate (task {p['task']})"
            elif e.kind == "KYA_ALERT" and "alert_id" in p:
                kind, alert_id, severity, to = "ALERT", p["alert_id"], p["severity"], p["route"]
                subject = (
                    f"{p['instance']}: {p['refusals']} refusals "
                    f"({', '.join(sorted(set(p['rule_codes'])))}) in {p['window_seconds']} seconds"
                )
            else:
                continue
            raised = datetime.fromisoformat(p["at"])
            ack = acks.get(e.seq)
            up = ups.get(e.seq)
            out.append(
                Notice(
                    seq=e.seq,
                    kind=kind,
                    alert_id=alert_id,
                    severity=severity,
                    to=to,
                    instance=p["instance"],
                    subject=subject,
                    raised_at=raised,
                    due=raised + policy.acknowledge_within[severity],
                    acknowledged_by=ack["by"] if ack else None,
                    acknowledged_at=datetime.fromisoformat(ack["at"]) if ack else None,
                    escalated_to=up["to"] if up else None,
                    escalated_at=datetime.fromisoformat(up["at"]) if up else None,
                )  # fmt: skip
            )
        return cls(out)

    def all(self) -> list[Notice]:
        return list(self._notices)

    def open(self) -> list[Notice]:
        return [n for n in self._notices if n.acknowledged_by is None]

    def overdue(self, now: datetime) -> list[Notice]:
        """Open notices past their due time, most severe first, then oldest."""
        rank = {"CRITICAL": 0, "HIGH": 1, "WARN": 2}
        late = [n for n in self.open() if now > n.due]
        return sorted(late, key=lambda n: (rank[n.severity], n.raised_at))


def acknowledge(
    store: EventStore, directory: Directory, notice_seq: int, by: str, now: datetime
) -> None:
    """A registered bank person confirms the notice reached a person. Recorded once.

    For a mandate breach this means the bank told the principal. For an alert it means the
    named route has taken it on. It does not disable anything.
    """
    if now.tzinfo is None:
        raise ValueError("an acknowledgement needs a time zone")
    if not directory.is_bank_staff(by):
        raise AuthorityError(f"{by} is not bank staff and may not acknowledge a notice")
    board = NoticeBoard.from_events(store.events())
    notice = next((n for n in board.all() if n.seq == notice_seq), None)
    if notice is None:
        raise PermutatioError(f"no notice has the id {notice_seq}")
    if notice.acknowledged_by is not None:
        raise PermutatioError(
            f"notice {notice_seq} was already acknowledged by {notice.acknowledged_by}"
        )
    if now < notice.raised_at:
        raise PermutatioError(f"notice {notice_seq} cannot be acknowledged before it was raised")
    store.append(
        f"kya-notice-ack:{notice_seq}",
        "KYA_NOTICE_ACK",
        {"notice": notice_seq, "by": by, "at": now.isoformat(), "alert_id": notice.alert_id},
    )


def escalate_overdue(
    store: EventStore, now: datetime, policy: AlertPolicy | None = None
) -> list[int]:
    """Send every overdue, unacknowledged notice of an escalating severity up, once each.

    Detection alone does not show that a responsible person acted (Daybreak, 18 Dec 2026), so a
    critical notice that passes its deadline is recorded as escalated to the route in the alert
    policy. The escalation is a record on the notice channel. It disables nothing, and an agent
    cannot read it. Running this again changes nothing for a notice already escalated.
    """
    if now.tzinfo is None:
        raise ValueError("an escalation needs a time zone")
    policy = policy or AlertPolicy.load()
    board = NoticeBoard.from_events(store.events(), policy)
    done: list[int] = []
    for n in board.overdue(now):
        if n.severity not in policy.escalate_severities or n.escalated_at is not None:
            continue
        store.append(
            f"kya-notice-escalated:{n.seq}",
            "KYA_NOTICE_ESCALATED",
            {
                "notice": n.seq,
                "to": policy.escalate_to,
                "at": now.isoformat(),
                "alert_id": n.alert_id,
                "instance": n.instance,
                "severity": n.severity,
                "overdue_seconds": int((now - n.due).total_seconds()),
            },
        )
        done.append(n.seq)
    return done
