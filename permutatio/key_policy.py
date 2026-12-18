"""Key rotation policy and the automated rotator (decision D24, ORDER PERMUTATIO-45).

SIMULATOR, NO REAL MONEY, NOT A BANK.

Owner's decision, 18 Dec 2026: custody of keys is split, rotation is automated every 30 days,
and an event overrides the schedule. The numbers and their basis are in data/key_policy.json.
No private key is ever handled here: the generator hands only a public key back, and the
registry stores only digests in the event store.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from permutatio.errors import PermutatioError
from permutatio.refdata import DEFAULT_DATA_DIR

if TYPE_CHECKING:
    from permutatio.kya import Registry

SCHEDULED = "SCHEDULED"
SERVICE_GENERATOR = "SIM-key-service"
SERVICE_VAULT = "SIM-key-vault"


@dataclass(frozen=True)
class KeyPolicy:
    cryptoperiod: timedelta
    overlap: timedelta
    quiet_after_scheduled: timedelta
    events: frozenset[str]
    version: str = "inline"

    @classmethod
    def load(cls, data_dir: Path = DEFAULT_DATA_DIR) -> KeyPolicy:
        doc: dict[str, Any] = json.loads((data_dir / "key_policy.json").read_text("utf-8"))
        policy = cls(
            cryptoperiod=timedelta(days=int(doc["cryptoperiod_days"])),
            overlap=timedelta(seconds=int(doc["overlap_seconds"])),
            quiet_after_scheduled=timedelta(
                seconds=int(doc["quiet_after_scheduled_rotation_seconds"])
            ),
            events=frozenset(doc["events"]),
            version=doc["version"],
        )
        if policy.cryptoperiod <= timedelta(0) or policy.overlap < timedelta(0):
            raise PermutatioError("cryptoperiod must be positive and overlap not negative")
        if policy.overlap >= policy.cryptoperiod or SCHEDULED in policy.events:
            raise PermutatioError("overlap must be shorter than the cryptoperiod")
        for field in ("cryptoperiod_basis", "overlap_basis", "events_basis", "custody"):
            if not str(doc.get(field, "")).strip():
                raise PermutatioError(f"the key policy needs a {field}")
        return policy


@dataclass(frozen=True)
class Rotation:
    instance: str
    version: int
    reason: str


class Rotator:
    """Finds keys at the end of their cryptoperiod and rotates them without a person.

    A key whose start time is unknown counts as due: failing to know the age is not a reason
    to keep a key.
    """

    def __init__(
        self,
        registry: Registry,
        policy: KeyPolicy,
        generate_public_key: Callable[[str, int], str],
    ) -> None:
        self.registry = registry
        self.policy = policy
        self._generate = generate_public_key
        """Called with the instance and the new version. Returns the new public key. The
        private half goes to the vault inside the generator and never comes back."""

    def due(self, now: datetime) -> list[str]:
        out = []
        for instance in self.registry.keyed_instances():
            if self.registry.key_status(instance) != "active":
                continue
            since = self.registry.key_since(instance)
            if since is not None and now - since >= self.policy.cryptoperiod:
                out.append(instance)
        return sorted(out)

    def run(self, now: datetime) -> list[Rotation]:
        done: list[Rotation] = []
        for instance in self.due(now):
            version = self.registry.key_version(instance) + 1
            self.registry._rotate_key(
                instance,
                self._generate(instance, version),
                automated=True,
                reason=SCHEDULED,
                generated_by=SERVICE_GENERATOR,
                held_in=SERVICE_VAULT,
                approved_by=None,
                now=now,
            )
            done.append(Rotation(instance, version, SCHEDULED))
        return done
