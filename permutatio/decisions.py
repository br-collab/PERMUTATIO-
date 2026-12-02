"""The decision register: decisions handed to people, as controlled records (ORDER PERMUTATIO-7).

When the engine cannot act within its authority (a HOLD), or a policy must change, a
decision record is raised. It names who raised it, who owns it, when, the evidence it
rests on, the options, and any recommendation with its author. Its status is computed
by code, never typed:

* **FROZEN** when the decision rests on a source that is not verified: decide nothing
  on figures that may be wrong.
* **DECIDED** once its owner, or senior management, records a choice. An agent never
  decides; a recommendation is only a recommendation.
* **ESCALATED** when an open policy decision passes 48 hours, or when half the time to
  a payment decision's cut-off has gone (the rhythm on the operator screen).
* **OPEN** otherwise.

Ages are the register's clock against the record's raised time, so the screen shows
what the record says, not a number someone typed.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from permutatio.clock import Clock
from permutatio.errors import PermutatioError
from permutatio.ledger import EventStore
from permutatio.release import AuthorityError, Directory

POLICY_ESCALATION = timedelta(hours=48)
"""An open policy decision escalates after 48 hours. POLICY."""
ESCALATE_TO = "P-HTB"
"""Escalations go to the head of transaction banking. POLICY."""
SENIOR = frozenset({"P-CARA", "P-HTB"})
"""Senior management may decide any record in place of its owner. POLICY."""
VERIFIED = frozenset({"SOURCED", "POLICY"})
"""Window statuses a decision may rest on. SYNTHETIC and UNVERIFIED sources freeze it."""


class Kind(StrEnum):
    PAYMENT = "PAYMENT"
    POLICY = "POLICY"
    ROUTING = "ROUTING"


class Status(StrEnum):
    OPEN = "OPEN"
    ESCALATED = "ESCALATED"
    FROZEN = "FROZEN"
    DECIDED = "DECIDED"


@dataclass(frozen=True)
class DecisionRecord:
    decision_id: str
    title: str
    kind: Kind
    raised_at: datetime
    raised_by: str
    owner: str
    """A registered person id: the one accountable for the choice."""
    evidence: tuple[str, ...]
    """References into the engine's records, e.g. ``decision:BW-005``."""
    options: tuple[tuple[str, str], ...] = ()
    recommendation: str | None = None
    """An option key. Drafted by ``recommended_by``; never a decision."""
    recommended_by: str | None = None
    rationale: str = ""
    cost_of_waiting: str = ""
    due_utc: datetime | None = None
    rests_on_window: str | None = None
    """A clock window whose source status the decision depends on."""

    def payload(self) -> dict[str, Any]:
        d = asdict(self)
        d["kind"] = self.kind.value
        d["raised_at"] = self.raised_at.isoformat()
        d["due_utc"] = self.due_utc.isoformat() if self.due_utc else None
        d["options"] = [list(o) for o in self.options]
        d["evidence"] = list(self.evidence)
        return d

    @classmethod
    def from_payload(cls, p: dict[str, Any]) -> DecisionRecord:
        return cls(
            p["decision_id"], p["title"], Kind(p["kind"]), datetime.fromisoformat(p["raised_at"]),
            p["raised_by"], p["owner"], tuple(p["evidence"]),
            tuple((o[0], o[1]) for o in p["options"]), p["recommendation"], p["recommended_by"],
            p["rationale"], p["cost_of_waiting"],
            datetime.fromisoformat(p["due_utc"]) if p["due_utc"] else None, p["rests_on_window"],
        )  # fmt: skip


@dataclass(frozen=True)
class Assessment:
    status: Status
    age: timedelta
    reason: str
    escalated_to: str | None = None
    decided: dict[str, Any] | None = None


@dataclass
class DecisionRegister:
    store: EventStore
    directory: Directory
    clock: Clock = field(default_factory=Clock)

    def raise_decision(self, actor: str, record: DecisionRecord) -> None:
        """A person or an agent (A1 and above) brings a decision. The owner must be a person."""
        self.directory.require(actor, "recommend")
        if record.owner not in self.directory.approve_for:
            raise PermutatioError(f"owner {record.owner} is not a registered person")
        if record.recommendation and record.recommendation not in dict(record.options):
            raise PermutatioError("the recommendation must be one of the options")
        self.store.append(f"decision-raised:{record.decision_id}", "DECISION_RAISED",
                          {**record.payload(), "raised_by": actor})  # fmt: skip

    def records(self) -> list[DecisionRecord]:
        raised = self.store.events("DECISION_RAISED")
        return [DecisionRecord.from_payload(e.payload) for e in raised]

    def record(self, decision_id: str) -> DecisionRecord:
        for r in self.records():
            if r.decision_id == decision_id:
                return r
        raise PermutatioError(f"no decision {decision_id}")

    def decide(self, actor: str, decision_id: str, option: str, note: str, now: datetime) -> None:
        """The owner, or senior management, records the choice. Agents are refused."""
        if self.directory.is_agent(actor):
            raise AuthorityError(f"agent {actor} cannot decide; it may only recommend")
        person = self.directory.require(actor, "approve")
        rec = self.record(decision_id)
        if person != rec.owner and person not in SENIOR:
            raise AuthorityError(f"{actor} does not own {decision_id} and is not senior management")
        if option not in dict(rec.options):
            raise PermutatioError(f"{option} is not an option of {decision_id}")
        if self.assess(rec, now).status is Status.FROZEN:
            raise PermutatioError(f"{decision_id} rests on an unverified source; decide nothing")
        self.store.append(f"decision-made:{decision_id}", "DECISION_MADE",
                          {"decision_id": decision_id, "option": option, "by": person,
                           "note": note, "at": now.isoformat()})  # fmt: skip

    def assess(self, rec: DecisionRecord, now: datetime) -> Assessment:
        age = now - rec.raised_at
        made = self.store.find(f"decision-made:{rec.decision_id}")
        if made is not None:
            return Assessment(Status.DECIDED, age, f"decided by {made.payload['by']}",
                              decided=made.payload)  # fmt: skip
        if rec.rests_on_window is not None:
            window = self.clock.windows.get(rec.rests_on_window)
            status = window.status if window else "MISSING"
            if status not in VERIFIED:
                return Assessment(
                    Status.FROZEN, age,
                    f"rests on the {rec.rests_on_window} window, whose source is {status}",
                )  # fmt: skip
        if rec.kind is Kind.POLICY and age > POLICY_ESCALATION:
            return Assessment(
                Status.ESCALATED, age,
                f"open {age.total_seconds() / 3600:.0f}h, past the 48-hour rule", ESCALATE_TO,
            )  # fmt: skip
        if rec.due_utc is not None:
            half = rec.raised_at + (rec.due_utc - rec.raised_at) / 2
            if now >= rec.due_utc:
                return Assessment(Status.ESCALATED, age, "the cut-off has passed", ESCALATE_TO)
            if now >= half:
                return Assessment(Status.ESCALATED, age, "half the time to cut-off has gone",
                                  ESCALATE_TO)  # fmt: skip
        return Assessment(Status.OPEN, age, "open")
