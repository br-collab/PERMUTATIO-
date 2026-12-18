"""A read-only replica of the agent registry, rebuilt from KYA events (ORDER PERMUTATIO-42).

SIMULATOR, NO REAL MONEY, NOT A BANK.

Charter 8.9 says every decision must be reconstructable from the record. This module proves it
for the register: replaying the KYA events alone gives the same agents, statuses and mandates
as the live Registry. Bill's decision (18 Dec 2026): the replica is for reading only. No
decision path may consult it, because a replica can lag and a lagging copy that still shows an
agent as active after a revocation would break charter 8.8, Revocation: "effective immediately".

It takes events, not a store, so it has no way to write. A test reads every decision module and
fails if one imports this one.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from permutatio.errors import PermutatioError
from permutatio.ledger import EventRecord

KYA_KINDS = frozenset(
    {
        "KYA_ENROLLED",
        "KYA_DISABLED",
        "KYA_MANDATE_CHANGED",
        "KYA_KEY_ROTATED",
        "KYA_QUARANTINED",
        "KYA_QUARANTINE_LIFTED",
    }
)


@dataclass(frozen=True)
class ReplicaAgent:
    """One register entry as the events describe it. No token, key or digest of one."""

    instance: str
    owner: str
    principal: str
    role: str
    version: str
    operator: str
    expires: datetime
    keyed: bool
    public_key_digest: str | None
    tools: frozenset[str]
    autonomy: str
    status: str
    """active, quarantined, suspended or revoked. Expiry is computed by `status_at`."""
    disabled_by: str | None
    mandate_changes: int
    key_version: int = 1
    key_since: datetime | None = None
    key_rotations: int = 0


class RegistryReplica:
    """Immutable once built. Rebuild it from the events to see newer state."""

    def __init__(self, registry: str, agents: dict[str, ReplicaAgent], last_seq: int) -> None:
        self.registry = registry
        self._agents = dict(agents)
        self.last_seq = last_seq
        """The last event used. A reader can compare it with the store's to see how stale."""

    @classmethod
    def from_events(
        cls,
        events: Iterable[EventRecord],
        *,
        registry: str | None = None,
        up_to_seq: int | None = None,
    ) -> RegistryReplica:
        """Replay in sequence order. With more than one registry in the events, name one."""
        rows = [
            e for e in events if e.kind in KYA_KINDS and (up_to_seq is None or e.seq <= up_to_seq)
        ]
        ids = {str(e.payload["registry"]) for e in rows}
        if registry is None:
            if len(ids) > 1:
                raise PermutatioError("the events hold more than one registry: name one")
            registry = next(iter(ids), "")
        agents: dict[str, ReplicaAgent] = {}
        last = 0
        for e in sorted(rows, key=lambda r: r.seq):
            p: dict[str, Any] = e.payload
            if p["registry"] != registry:
                continue
            last = e.seq
            if e.kind == "KYA_ENROLLED":
                agents[p["instance"]] = ReplicaAgent(
                    instance=p["instance"], owner=p["owner"], principal=p["principal"],
                    role=p["role"], version=p["version"], operator=p["operator"],
                    expires=datetime.fromisoformat(p["expires"]), keyed=bool(p["keyed"]),
                    public_key_digest=p["public_key_digest"],
                    tools=frozenset(p["mandate_tools"]), autonomy=p["autonomy"],
                    status="active", disabled_by=None, mandate_changes=0,
                    key_version=1,
                    key_since=(
                        datetime.fromisoformat(p["key_since"]) if p.get("key_since") else None
                    ),
                )  # fmt: skip
                continue
            current = agents.get(p["instance"])
            if current is None:
                raise PermutatioError(f"{e.kind} for {p['instance']} before it was enrolled")
            if e.kind == "KYA_KEY_ROTATED":
                agents[p["instance"]] = _with(
                    current,
                    public_key_digest=p["new_key_digest"],
                    key_version=p["version"],
                    key_since=datetime.fromisoformat(p["at"]),
                    key_rotations=current.key_rotations + 1,
                )
            elif e.kind == "KYA_QUARANTINED":
                agents[p["instance"]] = _with(current, status="quarantined")
            elif e.kind == "KYA_QUARANTINE_LIFTED":
                agents[p["instance"]] = _with(current, status="active")
            elif e.kind == "KYA_DISABLED":
                agents[p["instance"]] = _with(current, status=p["status"], disabled_by=p["by"])
            else:
                agents[p["instance"]] = _with(
                    current,
                    tools=frozenset(p["new"]["tools"]),
                    autonomy=p["new"]["autonomy"],
                    mandate_changes=current.mandate_changes + 1,
                )
        return cls(registry, agents, last)

    def agent(self, instance: str) -> ReplicaAgent | None:
        return self._agents.get(instance)

    def agents(self) -> list[ReplicaAgent]:
        return [self._agents[k] for k in sorted(self._agents)]

    def status_at(self, instance: str, now: datetime) -> str:
        """Same rule as Registry.status: an active agent past its expiry is expired."""
        agent = self._agents[instance]
        return "expired" if agent.status == "active" and now >= agent.expires else agent.status


def _with(agent: ReplicaAgent, **changes: Any) -> ReplicaAgent:
    values = {**agent.__dict__, **changes}
    return ReplicaAgent(**values)
