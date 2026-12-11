"""Single-threaded simulator control plane. Workers receive tokens and task IDs only."""

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from typing import Protocol


class EvidenceValue(Protocol):
    @property
    def value(self) -> str: ...


class HandoffCase(Protocol):
    @property
    def reference(self) -> str: ...

    @property
    def scope(self) -> str: ...

    @property
    def client(self) -> str: ...

    @property
    def evidence(self) -> EvidenceValue: ...


@dataclass(frozen=True)
class Identity:
    instance: str
    owner: str
    principal: str
    scope: str
    role: str
    version: str
    mandate: str
    expires: datetime


@dataclass(frozen=True)
class Credential:
    instance: str
    token: str = field(repr=False)


HANDOFF_POLICY = "POL-001 v0.12 section 8.8 rule 5"


class Refused(PermissionError):
    def __init__(self) -> None:
        super().__init__("HOLD")


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


class Registry:
    """Trusted registrar fixture. Instance IDs are never reassigned."""

    def __init__(self) -> None:
        self._entries: dict[str, tuple[Identity, str, str]] = {}

    def enroll(self, identity: Identity) -> Credential:
        if (
            identity.instance in self._entries
            or identity.expires.tzinfo is None
            or not all(str(value).strip() for value in asdict(identity).values())
        ):
            raise ValueError("invalid or duplicate identity")
        token = token_urlsafe(32)
        self._entries[identity.instance] = (identity, digest(token), "active")
        return Credential(identity.instance, token)

    def disable(self, instance: str, status: str = "revoked") -> None:
        if status not in {"revoked", "suspended"}:
            raise ValueError("unsupported status")
        identity, secret, previous = self._entries[instance]
        if previous == "revoked":
            raise ValueError("revocation is terminal")
        self._entries[instance] = (identity, secret, status)

    def authenticate(self, credential: Credential) -> Identity:
        entry = self._entries.get(credential.instance)
        if entry is None or not compare_digest(entry[1], digest(credential.token)):
            raise Refused()
        return entry[0]

    def status(self, identity: Identity, now: datetime) -> str:
        _, _, status = self._entries[identity.instance]
        return "expired" if status == "active" and now >= identity.expires else status


@dataclass(frozen=True)
class Assignment:
    case: str
    evidence: str
    task: str
    sender: Identity
    recipient: Identity


class Handoff:
    """Control-plane methods are called by the trusted simulator host."""

    def __init__(
        self, registry: Registry, clock: Callable[[], datetime], scope: str, bank: str
    ) -> None:
        self.registry = registry
        self.clock = clock
        self.scope = scope
        self.bank = bank
        self._tasks: dict[str, Assignment] = {}
        self._closed: set[str] = set()
        self.audit: list[dict[str, object]] = []

    def _record(
        self,
        task_id: str,
        item: Assignment,
        now: datetime,
        stage: str,
        states: tuple[str, ...],
        outcome: str,
        result: str | None = None,
    ) -> None:
        def identity_view(identity: Identity, status: str) -> dict[str, object]:
            return {**asdict(identity), "expires": identity.expires.isoformat(), "status": status}

        self.audit.append(
            {
                "assignment": task_id,
                "policy": HANDOFF_POLICY,
                "case": item.case,
                "evidence": item.evidence,
                "evidence_digest": digest(item.evidence),
                "task": item.task,
                "at": now.isoformat(),
                "stage": stage,
                "outcome": outcome,
                "sender": identity_view(item.sender, states[0]),
                "recipient": identity_view(item.recipient, states[1]),
                "submitted_result": result,
                "fallback_owner": item.recipient.owner if outcome == "held" else None,
            }
        )

    def assign(
        self, case: HandoffCase, sender_key: Credential, recipient_key: Credential, task: str
    ) -> str:
        sender = self.registry.authenticate(sender_key)
        recipient = self.registry.authenticate(recipient_key)
        routes = {
            "quote FX": (("client treasury", case.client), ("FX pricing", self.bank)),
            "observe": (("client treasury", case.client), ("reconciliation", self.bank)),
            "investigate": (("reconciliation", self.bank), ("investigations", self.bank)),
        }
        item = Assignment(case.reference, case.evidence.value, task, sender, recipient)
        now = self.clock()
        states = tuple(self.registry.status(i, now) for i in (sender, recipient))
        permitted = (
            states == ("active", "active")
            and case.scope == self.scope
            and sender.scope == recipient.scope == case.scope
            and routes.get(task)
            == ((sender.role, sender.principal), (recipient.role, recipient.principal))
        )
        task_id = token_urlsafe(16)
        self._record(task_id, item, now, "dispatch", states, "assigned" if permitted else "held")
        if not permitted:
            raise Refused()
        self._tasks[task_id] = item
        return task_id

    def complete(self, task_id: str, worker_key: Credential, result: str) -> None:
        worker = self.registry.authenticate(worker_key)
        item = self._tasks.get(task_id)
        if item is None or task_id in self._closed or worker != item.recipient:
            raise Refused()
        now = self.clock()
        states = tuple(self.registry.status(i, now) for i in (item.sender, worker))
        accepted = states == ("active", "active")
        self._record(
            task_id, item, now, "completion", states, "accepted" if accepted else "held", result
        )
        self._closed.add(task_id)
        if not accepted:
            raise Refused()
