"""Single-threaded simulator control plane. Workers receive tokens and task IDs only.

Charter 8.8 (Know Your Agent), as built: the register (Identity), who disabled an agent
(Registry.disable), the mandate rule (BLOCK, logged, the principal told on a separate
channel), the sealed audit (Handoff.audit_intact) and per-agent monitoring (Handoff.behaviour).
A refusal returns no reason to the agent that asked (charter 8.9, one deliberate difference).

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

import hmac
import json
import subprocess
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from secrets import compare_digest, token_bytes, token_hex, token_urlsafe
from tempfile import TemporaryDirectory
from typing import Protocol

from permutatio.alert_policy import AlertPolicy, AlertTracker
from permutatio.approvals import (
    ACTION_CHANGE_MANDATE,
    ACTION_LIFT_QUARANTINE,
    ACTION_ROTATE_KEY,
    Approval,
    check_pair,
    lift_params,
    mandate_params,
    rotation_params,
)
from permutatio.key_policy import SCHEDULED, KeyPolicy
from permutatio.ledger import EventStore
from permutatio.release import Directory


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
    """One register entry (charter 8.8). Every field is required and none may be blank."""

    instance: str
    owner: str
    principal: str
    scope: str
    role: str
    version: str
    mandate: str
    expires: datetime
    operator: str
    """Who runs the agent, and where (charter 8.8, Operator)."""
    model_version: str
    """The model or rule version the agent runs (charter 8.8, Model)."""
    prompt_version: str
    """The prompt version, or a statement that the agent has none (charter 8.8, Model)."""
    validation_status: str
    """The model's validation status, declared and not trusted (charter 8.8, Model)."""


@dataclass(frozen=True)
class Credential:
    instance: str
    token: str = field(repr=False)


HANDOFF_POLICY = "POL-001 v0.12 section 8.8 rule 5"
MANDATE_POLICY = "POL-001 v0.12 section 8.8 rule 1"
MONITOR_POLICY = "POL-001 v0.12 section 8.8 rule 6"
UNVALIDATED_POLICY = "POL-001 v0.12 section 8.9 items 2 and 3"
NOTICE_CHANNEL = "separate from the agent channel"
SIGNING_NAMESPACE = "permutatio-kya-handoff-v1"
SIGNING_POLICY = "POL-001 v0.12 section 8.8 rule 4"
DISPOSITION = {"assigned": "PASS", "accepted": "PASS", "held": "HOLD", "blocked": "BLOCK"}
"""Audit outcome to the charter's disposition words (section 8.6)."""


class Refused(PermissionError):
    def __init__(self) -> None:
        super().__init__("HOLD")


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


AUTONOMY_LEVELS = ("A0", "A1", "A2", "A3")
"""The charter's tiers an agent may hold. A4 is "Not used in v0.1" (section 8.9 item 1)."""


@dataclass(frozen=True)
class AgentMandate:
    """What an agent may ask for, and its autonomy level (charter 8.8, Mandate).

    No tool listed means no action (rule 1). Limits are not modelled: the charter gives no
    numbers and they are the owner's to set.
    """

    tools: frozenset[str]
    autonomy: str

    def __post_init__(self) -> None:
        if self.autonomy not in AUTONOMY_LEVELS:
            raise ValueError("autonomy must be one of " + ", ".join(AUTONOMY_LEVELS))


Verifier = Callable[[str, bytes, str], bool]
"""(public key, signed bytes, signature) to whether the signature is genuine."""


def handoff_signing_bytes(
    sender: str, recipient: str, case: str, task: str, evidence: str
) -> bytes:
    """The exact bytes a keyed agent signs to ask for a handoff. Every field is bound."""
    return json.dumps(
        {
            "namespace": SIGNING_NAMESPACE,
            "purpose": "request",
            "sender": sender,
            "recipient": recipient,
            "case": case,
            "task": task,
            "evidence_digest": digest(evidence),
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()


def result_signing_bytes(task_id: str, worker: str, sender: str, case: str, result: str) -> bytes:
    """The exact bytes a keyed agent signs to return a result. Another purpose, so a request
    signature cannot be replayed as a result signature."""
    return json.dumps(
        {
            "namespace": SIGNING_NAMESPACE,
            "purpose": "result",
            "task": task_id,
            "worker": worker,
            "sender": sender,
            "case": case,
            "result_digest": digest(result),
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()


def ssh_verify(public_key: str, payload: bytes, signature: str) -> bool:
    """Verify an ssh-keygen signature (ed25519), the same tool `signed_payment.py` uses."""
    with TemporaryDirectory() as tmp:
        allowed, sig = Path(tmp, "allowed"), Path(tmp, "signature")
        allowed.write_text("sim-agent " + public_key + "\n")
        sig.write_text(signature)
        result = subprocess.run(  # noqa: S603
            ["ssh-keygen", "-Y", "verify", "-I", "sim-agent", "-n", SIGNING_NAMESPACE]
            + ["-f", str(allowed), "-s", str(sig)],
            input=payload,
            capture_output=True,
            check=False,
        )
    return result.returncode == 0


class Registry:
    """Trusted registrar fixture. Instance IDs are never reassigned."""

    def __init__(
        self,
        verifier: Verifier = ssh_verify,
        store: EventStore | None = None,
        key_policy: KeyPolicy | None = None,
    ) -> None:
        self.key_policy = key_policy
        """With a key policy, a signature is refused once its key is older than the cryptoperiod
        plus the overlap, so a rotation that fails fails safe (ORDER 45). None means no age rule."""
        self._key_since: dict[str, datetime | None] = {}
        self._key_version: dict[str, int] = {}
        self._previous_key: dict[str, tuple[str, datetime]] = {}
        """Instance to the retired key and the moment its overlap ends."""
        self._key_digests: set[str] = set()
        """Every key ever used, as digests, so a key is never used twice."""
        self._rotations: dict[str, tuple[datetime, str]] = {}
        self.store = store
        """With a store, every enrolment, disablement and mandate change is also written to it
        as an append-only event (ORDER PERMUTATIO-36). No secret is ever written."""
        self.id = token_hex(4)
        self._events = 0
        self._entries: dict[str, tuple[Identity, str, str]] = {}
        self._disabled_by: dict[str, str] = {}
        self._keys: dict[str, str] = {}
        self._mandates: dict[str, AgentMandate] = {}
        self._mandate_log: list[dict[str, object]] = []
        self._verifier = verifier
        self.approval_verifier: Verifier = verifier
        """Verifies a person's signed approval against the key in the people register. It is the
        agent verifier unless a simulation replaces it (ORDER 48b)."""
        self._used_approvals: set[str] = set()

    def _consume(
        self, pair: tuple[Approval, Approval], action: str, subject: str, now: datetime
    ) -> None:
        """Record each approval as used, once. Called only after the action itself is valid."""
        for a in pair:
            self._used_approvals.add(a.approval_id)
            self._emit(
                "KYA_APPROVAL_USED",
                {
                    "approval_id": a.approval_id,
                    "action": action,
                    "subject": subject,
                    "approver": a.approver,
                    "valid_from": a.valid_from.isoformat(),
                    "valid_to": a.valid_to.isoformat(),
                    "used_at": now.isoformat(),
                },
            )

    def _emit(self, kind: str, payload: Mapping[str, object]) -> None:
        if self.store is None:
            return
        self._events += 1
        self.store.append(
            f"kya:{self.id}:{kind}:{self._events}", kind, {"registry": self.id, **payload}
        )

    def enroll(
        self,
        identity: Identity,
        *,
        mandate: AgentMandate,
        public_key: str | None = None,
        key_since: datetime | None = None,
    ) -> Credential:
        if (
            identity.instance in self._entries
            or identity.expires.tzinfo is None
            or not all(str(value).strip() for value in asdict(identity).values())
            or (
                public_key is not None
                and (not public_key.strip() or public_key in self._keys.values())
            )
        ):
            raise ValueError("invalid or duplicate identity")
        if public_key is not None:
            self._keys[identity.instance] = public_key
            self._key_since[identity.instance] = key_since
            self._key_version[identity.instance] = 1
            self._key_digests.add(digest(public_key))
        self._mandates[identity.instance] = mandate
        token = token_urlsafe(32)
        self._entries[identity.instance] = (identity, digest(token), "active")
        self._emit(
            "KYA_ENROLLED",
            {
                **asdict(identity),
                "expires": identity.expires.isoformat(),
                "mandate_tools": sorted(mandate.tools),
                "autonomy": mandate.autonomy,
                "keyed": public_key is not None,
                "public_key_digest": digest(public_key) if public_key is not None else None,
                "key_since": key_since.isoformat() if key_since is not None else None,
            },
        )
        return Credential(identity.instance, token)

    def keyed_instances(self) -> list[str]:
        return sorted(self._keys)

    def key_since(self, instance: str) -> datetime | None:
        return self._key_since.get(instance)

    def key_version(self, instance: str) -> int:
        return self._key_version.get(instance, 0)

    def key_status(self, instance: str) -> str:
        return self._entries[instance][2]

    def last_rotation(self, instance: str) -> tuple[datetime, str] | None:
        return self._rotations.get(instance)

    def rotate_key(
        self,
        instance: str,
        new_public_key: str,
        *,
        reason: str,
        generated_by: str,
        held_in: str,
        approvals: tuple[Approval, ...] | None,
        now: datetime,
    ) -> None:
        """Accept event rotations only. The trusted host runs Rotator for scheduled work."""
        self._rotate_key(
            instance,
            new_public_key,
            reason=reason,
            generated_by=generated_by,
            held_in=held_in,
            approvals=approvals,
            now=now,
            automated=False,
        )

    def _rotate_key(
        self,
        instance: str,
        new_public_key: str,
        *,
        reason: str,
        generated_by: str,
        held_in: str,
        approvals: tuple[Approval, ...] | None,
        now: datetime,
        automated: bool,
    ) -> None:
        """Replace an agent's signing key (decision D24, ORDER 45).

        Custody is split: whoever generated the key and whoever holds the private half are
        different, and neither is the agent. A scheduled rotation needs no person. A rotation
        for an event needs two different people (dual control) and the old key stops at once.
        """
        if self.key_policy is None:
            raise ValueError("rotation needs a key policy")
        if now.tzinfo is None:
            raise ValueError("a rotation needs a time zone")
        if instance not in self._keys:
            raise ValueError("only a keyed agent has a key to rotate")
        if self._entries[instance][2] == "revoked":
            raise ValueError("a revoked agent cannot be given a key")
        if reason != SCHEDULED and reason not in self.key_policy.events:
            raise ValueError("unknown rotation reason")
        if (
            not generated_by.strip()
            or not held_in.strip()
            or generated_by == held_in
            or instance in (generated_by, held_in)
            or {generated_by, held_in} & set(self._entries)
        ):
            raise ValueError(
                "custody is split: the generator and the holder differ and are not agents"
            )
        pair: tuple[Approval, Approval] | None = None
        if reason == SCHEDULED:
            if approvals:
                raise ValueError("a scheduled rotation is automated and names no approver")
        else:
            pair = check_pair(
                approvals or (),
                action=ACTION_ROTATE_KEY,
                subject=instance,
                params=rotation_params(new_public_key, reason),
                now=now,
                directory=Directory.load(),
                verifier=self.approval_verifier,
                used=self._used_approvals,
            )
        if not new_public_key.strip() or digest(new_public_key) in self._key_digests:
            raise ValueError("a key is never reused")
        if reason == SCHEDULED:
            if not automated or self.key_status(instance) != "active":
                raise ValueError("scheduled rotation requires Rotator and an active agent")
            since = self.key_since(instance)
            if since is None or now - since < self.key_policy.cryptoperiod:
                raise ValueError("scheduled rotation requires a known, due key")
            retire_by = since + self.key_policy.cryptoperiod + self.key_policy.overlap
        if pair is not None:
            self._consume(pair, ACTION_ROTATE_KEY, instance, now)
        old = self._keys[instance]
        version = self._key_version[instance] + 1
        if reason == SCHEDULED:
            # The retired key is accepted until its absolute deadline, which a late rotation
            # cannot move: the key's own start plus the cryptoperiod plus the overlap.
            self._previous_key[instance] = (old, min(now + self.key_policy.overlap, retire_by))
        else:
            self._previous_key.pop(instance, None)
        self._keys[instance] = new_public_key
        self._key_since[instance] = now
        self._key_version[instance] = version
        self._key_digests.add(digest(new_public_key))
        self._rotations[instance] = (now, reason)
        self._emit(
            "KYA_KEY_ROTATED",
            {
                "instance": instance,
                "version": version,
                "reason": reason,
                "old_key_digest": digest(old),
                "new_key_digest": digest(new_public_key),
                "generated_by": generated_by,
                "held_in": held_in,
                "approved_by": [a.approver for a in pair] if pair else None,
                "overlap_seconds": int(self.key_policy.overlap.total_seconds())
                if reason == SCHEDULED
                else 0,
                "at": now.isoformat(),
            },
        )

    def quarantine(self, instance: str, now: datetime, reason: str) -> None:
        """Stop an active agent for this session. Never overwrite a human disable."""
        identity, secret, status = self._entries[instance]
        if status != "active":
            return
        self._entries[instance] = (identity, secret, "quarantined")
        self._emit(
            "KYA_QUARANTINED",
            {"instance": instance, "at": now.isoformat(), "reason": reason},
        )

    def lift_quarantine(
        self,
        instance: str,
        *,
        reason: str,
        approvals: tuple[Approval, ...],
        now: datetime,
    ) -> None:
        """Restore a quarantined agent. Two signed approvals bound to this agent and this reason.

        Only a quarantine can be lifted. An agent a person suspended or revoked stays as it is.
        """
        if not reason.strip():
            raise ValueError("lifting a quarantine needs a stated reason")
        identity, secret, status = self._entries[instance]
        if status != "quarantined":
            raise ValueError(f"{instance} is not quarantined")
        pair = check_pair(
            approvals,
            action=ACTION_LIFT_QUARANTINE,
            subject=instance,
            params=lift_params(reason),
            now=now,
            directory=Directory.load(),
            verifier=self.approval_verifier,
            used=self._used_approvals,
        )
        self._consume(pair, ACTION_LIFT_QUARANTINE, instance, now)
        self._entries[instance] = (identity, secret, "active")
        self._emit(
            "KYA_QUARANTINE_LIFTED",
            {
                "instance": instance,
                "at": now.isoformat(),
                "reason": reason,
                "approvers": [a.approver for a in pair],
                "approvals": [a.approval_id for a in pair],
            },
        )

    def disable(self, instance: str, status: str = "revoked", *, by: str) -> None:
        """Revoke or suspend at once, and record who did it. Only a person may (charter 8.8)."""
        if status not in {"revoked", "suspended"}:
            raise ValueError("unsupported status")
        if not by.strip() or by in self._entries:
            raise ValueError("a person must be named; an agent cannot disable an agent")
        identity, secret, previous = self._entries[instance]
        if not self._may_disable(by, identity):
            raise ValueError(
                f"{by} is not a registered person of the bank or of the agent's principal"
            )
        if previous == "revoked":
            raise ValueError("revocation is terminal")
        self._entries[instance] = (identity, secret, status)
        self._disabled_by[instance] = by
        self._emit(
            "KYA_DISABLED",
            {"instance": instance, "status": status, "previous": previous, "by": by},
        )

    @staticmethod
    def _may_disable(by: str, identity: Identity) -> bool:
        """Charter 8.8: the client and the bank can each revoke. One registered person is enough.

        A registered person is a name in the people register. A person of the bank may stop any
        agent. A person of another organisation may stop only an agent whose principal is theirs.
        """
        directory = Directory.load()
        if by not in directory.names:
            return False
        return directory.is_bank_staff(by) or directory.names[by].get("org") == identity.principal

    def mandate_of(self, instance: str) -> AgentMandate:
        return self._mandates[instance]

    def mandate_history(self, instance: str) -> list[dict[str, object]]:
        return [entry for entry in self._mandate_log if entry["instance"] == instance]

    def change_mandate(
        self,
        instance: str,
        new: AgentMandate,
        *,
        approvals: tuple[Approval, ...],
        now: datetime,
    ) -> None:
        """Two different registered bank people sign this exact change (charter 8.8 rule 2).

        Each approval is bound to the agent and to the full new mandate, is valid only inside its
        own window, and is used once (ORDER 48b). A person's name alone is no longer enough.
        """
        if self._entries[instance][2] == "revoked":
            raise ValueError("a revoked agent cannot be given a mandate")
        pair = check_pair(
            approvals,
            action=ACTION_CHANGE_MANDATE,
            subject=instance,
            params=mandate_params(new.tools, new.autonomy),
            now=now,
            directory=Directory.load(),
            verifier=self.approval_verifier,
            used=self._used_approvals,
        )
        self._consume(pair, ACTION_CHANGE_MANDATE, instance, now)
        maker, checker = pair[0].approver, pair[1].approver
        self._mandate_log.append(
            {
                "instance": instance,
                "maker": maker,
                "checker": checker,
                "old": self._mandates[instance],
                "new": new,
            }
        )
        self._emit(
            "KYA_MANDATE_CHANGED",
            {
                "instance": instance,
                "maker": maker,
                "checker": checker,
                "old": {
                    "tools": sorted(self._mandates[instance].tools),
                    "autonomy": self._mandates[instance].autonomy,
                },
                "new": {"tools": sorted(new.tools), "autonomy": new.autonomy},
            },
        )
        self._mandates[instance] = new

    def disabled_by(self, instance: str) -> str | None:
        return self._disabled_by.get(instance)

    def authenticate(self, credential: Credential) -> Identity:
        entry = self._entries.get(credential.instance)
        if entry is None or not compare_digest(entry[1], digest(credential.token)):
            raise Refused()
        return entry[0]

    def is_keyed(self, instance: str) -> bool:
        return instance in self._keys

    def signature_ok(
        self,
        instance: str,
        payload: bytes,
        signature: str | None,
        now: datetime | None = None,
    ) -> bool:
        """Rule 4: a keyed agent proves a request with its key, not only with its token.

        With a key policy and a time, a key older than the cryptoperiod plus the overlap is
        refused (a failed rotation fails safe), and after a scheduled rotation the retired key
        is still accepted until its overlap ends (ORDER 45).
        """
        key = self._keys.get(instance)
        if key is None or not signature:
            return False
        if now is not None and self.key_policy is not None:
            since = self._key_since.get(instance)
            limit = self.key_policy.cryptoperiod + self.key_policy.overlap
            if since is None or now - since > limit:
                return False
            retired = self._previous_key.get(instance)
            if self._verifier(key, payload, signature):
                return True
            return bool(
                retired and now < retired[1] and self._verifier(retired[0], payload, signature)
            )
        return self._verifier(key, payload, signature)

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
    """Control-plane methods are called by the trusted simulator host.

    `alert_after` refusals inside `alert_window` raise an alert (charter 8.8 rule 6). The
    charter does not say how many or how long, so both are None unless the owner sets them
    (proposed decision D22). Refusals are counted either way.
    """

    def __init__(
        self,
        registry: Registry,
        clock: Callable[[], datetime],
        scope: str,
        bank: str,
        *,
        alert_after: int | None = None,
        alert_window: timedelta | None = None,
        policy: AlertPolicy | None = None,
        signed_only: bool = False,
        store: EventStore | None = None,
    ) -> None:
        if (alert_after is None) != (alert_window is None):
            raise ValueError("set both the alert count and its window, or neither")
        if alert_after is not None and alert_after < 1:
            raise ValueError("the alert count must be at least one")
        self.registry = registry
        self.store = store if store is not None else registry.store
        """Where the audit, refusals, alerts, notices and incidents are also written, as
        append-only events (ORDER PERMUTATIO-36). The sealing key is never written."""
        self.id = token_hex(4)
        self._events = 0
        self.clock = clock
        self.scope = scope
        self.bank = bank
        self.alert_after = alert_after
        self.alert_window = alert_window
        self.policy = policy
        """The refusal alert policy (D22, ORDER 43). None means the policy alerts are off."""
        self._tracker = AlertTracker(policy) if policy is not None else None
        self.signed_only = signed_only
        self._tasks: dict[str, Assignment] = {}
        self._closed: set[str] = set()
        self.audit: list[dict[str, object]] = []
        self.notices: list[dict[str, object]] = []
        self.alerts: list[dict[str, object]] = []
        self.incidents: list[dict[str, object]] = []
        self._seal_key = token_bytes(32)
        self._last_seal = ""
        self._counts: dict[str, dict[str, int]] = defaultdict(
            lambda: {"requests": 0, "completions": 0, "refusals": 0}
        )
        self._refusal_times: dict[str, list[datetime]] = defaultdict(list)

    def _emit(self, kind: str, payload: Mapping[str, object]) -> None:
        if self.store is None:
            return
        self._events += 1
        self.store.append(
            f"kya:{self.id}:{kind}:{self._events}",
            kind,
            {"handoff": self.id, "registry": self.registry.id, **payload},
        )

    def _seal(self, body: dict[str, object]) -> str:
        text = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
        return hmac.new(self._seal_key, text.encode(), sha256).hexdigest()

    def audit_intact(self) -> bool:
        """True when every record's seal checks, in order, with none changed, added or removed."""
        previous = ""
        for record in self.audit:
            body = {k: v for k, v in record.items() if k != "seal"}
            if body.get("prev_seal") != previous:
                return False
            if not compare_digest(str(record.get("seal")), self._seal(body)):
                return False
            previous = str(record["seal"])
        return previous == self._last_seal

    def behaviour(self, instance: str) -> dict[str, int]:
        """Requests made, completions accepted and refusals, for one authenticated agent."""
        return dict(self._counts.get(instance, {"requests": 0, "completions": 0, "refusals": 0}))

    def _refused(self, instance: str, now: datetime, reason_id: str) -> None:
        """Count and record a refusal. The reason (ORDER 40) goes to the record for people, and
        never back to the agent, which is told only HOLD (charter 8.9)."""
        self._counts[instance]["refusals"] += 1
        self._emit(
            "KYA_REFUSAL",
            {
                "instance": instance,
                "at": now.isoformat(),
                "rule_code": reason_id[:4],
                "reason_id": reason_id,
            },
        )
        if self._tracker is not None:
            rotation = self.registry.last_rotation(instance)
            policy = self.registry.key_policy
            quiet = bool(
                rotation
                and policy
                and rotation[1] == SCHEDULED
                and now - rotation[0] < policy.quiet_after_scheduled
            )
            for rule, codes in self._tracker.refused(
                instance, now, reason_id[:4], after_scheduled_rotation=quiet
            ):
                policy_alert: dict[str, object] = {
                    "instance": instance,
                    "alert_id": rule.id,
                    "severity": rule.severity,
                    "route": rule.route,
                    "rule_codes": codes,
                    "refusals": len(codes),
                    "window_seconds": int(rule.window.total_seconds()),
                    "at": now.isoformat(),
                    "policy": MONITOR_POLICY,
                }
                self.alerts.append(policy_alert)
                self._emit("KYA_ALERT", policy_alert)
        if self.alert_after is None or self.alert_window is None:
            return
        recent = [t for t in self._refusal_times[instance] if now - t < self.alert_window]
        recent.append(now)
        self._refusal_times[instance] = recent
        if len(recent) >= self.alert_after:
            alert: dict[str, object] = {
                "instance": instance,
                "refusals": len(recent),
                "window_seconds": int(self.alert_window.total_seconds()),
                "at": now.isoformat(),
                "policy": MONITOR_POLICY,
            }
            self.alerts.append(alert)
            self._emit("KYA_ALERT", alert)

    def _notify(self, item: Assignment, now: datetime) -> None:
        """Tell the requesting agent's principal, outside the agent channel (rule 1)."""
        notice: dict[str, object] = {
            "to": item.sender.principal,
            "channel": NOTICE_CHANNEL,
            "disposition": "BLOCK",
            "instance": item.sender.instance,
            "recipient": item.recipient.instance,
            "case": item.case,
            "task": item.task,
            "at": now.isoformat(),
            "policy": MANDATE_POLICY,
        }
        self.notices.append(notice)
        self._emit("KYA_NOTICE", notice)

    def _record(
        self,
        task_id: str,
        item: Assignment,
        now: datetime,
        stage: str,
        states: tuple[str, ...],
        outcome: str,
        result: str | None = None,
        checked: bool | None = None,
        *,
        reason_id: str,
    ) -> None:
        def identity_view(identity: Identity, status: str) -> dict[str, object]:
            return {
                **asdict(identity),
                "expires": identity.expires.isoformat(),
                "status": status,
                "disabled_by": self.registry.disabled_by(identity.instance),
                "mandate_tools": sorted(self.registry.mandate_of(identity.instance).tools),
                "autonomy": self.registry.mandate_of(identity.instance).autonomy,
            }

        body: dict[str, object] = {
            "assignment": task_id,
            "policy": HANDOFF_POLICY,
            "case": item.case,
            "evidence": item.evidence,
            "evidence_digest": digest(item.evidence),
            "task": item.task,
            "at": now.isoformat(),
            "stage": stage,
            "outcome": outcome,
            "disposition": DISPOSITION[outcome],
            "rule_code": reason_id[:4],
            "reason_id": reason_id,
            "sender": identity_view(item.sender, states[0]),
            "recipient": identity_view(item.recipient, states[1]),
            "submitted_result": result,
            "checked_against_source": checked,
            "fallback_owner": item.recipient.owner if outcome == "held" else None,
            "prev_seal": self._last_seal,
        }
        seal = self._seal(body)
        self.audit.append({**body, "seal": seal})
        self._last_seal = seal
        self._emit("KYA_HANDOFF", {**body, "seal": seal})

    def assign(
        self,
        case: HandoffCase,
        sender_key: Credential,
        recipient_key: Credential,
        task: str,
        *,
        signature: str | None = None,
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
        scope_ok = case.scope == self.scope and sender.scope == recipient.scope == case.scope
        route_ok = routes.get(task) == (
            (sender.role, sender.principal),
            (recipient.role, recipient.principal),
        )
        tool_ok = task in self.registry.mandate_of(sender.instance).tools
        signature_needed = self.signed_only or self.registry.is_keyed(sender.instance)
        signature_ok = not signature_needed or self.registry.signature_ok(
            sender.instance,
            handoff_signing_bytes(
                sender.instance, recipient.instance, case.reference, task, case.evidence.value
            ),
            signature,
            now,
        )
        if not scope_ok:
            outcome, reason_id = "blocked", "KYAM-01"
        elif not route_ok:
            outcome, reason_id = "blocked", "KYAM-02"
        elif not tool_ok:
            outcome, reason_id = "blocked", "KYAM-03"
        elif not signature_ok:
            outcome, reason_id = "held", "KYAS-01"
        elif states != ("active", "active"):
            outcome, reason_id = "held", "KYAA-01"
        else:
            outcome, reason_id = "assigned", "KYAP-01"
        task_id = token_urlsafe(16)
        self._record(task_id, item, now, "dispatch", states, outcome, reason_id=reason_id)
        self._counts[sender.instance]["requests"] += 1
        if outcome == "blocked":
            if signature_ok:
                self.registry.quarantine(sender.instance, now, reason_id)
            self._notify(item, now)
        if outcome != "assigned":
            self._refused(sender.instance, now, reason_id)
            raise Refused()
        self._tasks[task_id] = item
        return task_id

    def complete(
        self,
        task_id: str,
        worker_key: Credential,
        result: str,
        *,
        signature: str | None = None,
        source_check: Callable[[str], bool] | None = None,
    ) -> None:
        """Accept a result. A keyed worker signs it (rule 4). `source_check` is the host's own
        check of the result against its source (charter 8.9 item 3). With none supplied the
        result is accepted but counted as an unvalidated handoff, which is an incident."""
        worker = self.registry.authenticate(worker_key)
        item = self._tasks.get(task_id)
        if item is None or task_id in self._closed or worker != item.recipient:
            self._refused(worker.instance, self.clock(), "KYAT-01")
            raise Refused()
        now = self.clock()
        states = tuple(self.registry.status(i, now) for i in (item.sender, worker))
        if (self.signed_only or self.registry.is_keyed(worker.instance)) and not (
            self.registry.signature_ok(
                worker.instance,
                result_signing_bytes(
                    task_id, worker.instance, item.sender.instance, item.case, result
                ),
                signature,
                now,
            )
        ):
            self._record(
                task_id, item, now, "completion", states, "held", result, False,
                reason_id="KYAS-02",
            )  # fmt: skip
            self._refused(worker.instance, now, "KYAS-02")
            raise Refused()
        active = states == ("active", "active")
        checked = source_check is not None and source_check(result)
        accepted = active and not (source_check is not None and not checked)
        if not active:
            reason_id = "KYAA-02"
        elif not accepted:
            reason_id = "KYAV-01"
        else:
            reason_id = "KYAP-02"
        self._record(
            task_id,
            item,
            now,
            "completion",
            states,
            "accepted" if accepted else "held",
            result,
            checked,
            reason_id=reason_id,
        )
        self._closed.add(task_id)
        if not accepted:
            self._refused(worker.instance, now, reason_id)
            raise Refused()
        self._counts[worker.instance]["completions"] += 1
        if not checked:
            incident: dict[str, object] = {
                "kind": "unvalidated handoff",
                "assignment": task_id,
                "instance": worker.instance,
                "at": now.isoformat(),
                "policy": UNVALIDATED_POLICY,
            }
            self.incidents.append(incident)
            self._emit("KYA_INCIDENT", incident)

    def unvalidated_handoffs(self) -> int:
        """Accepted results not checked against their source (charter 8.9, daily metric)."""
        return sum(
            1
            for row in self.audit
            if row["outcome"] == "accepted" and row["checked_against_source"] is False
        )
