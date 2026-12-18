"""Signed approvals for administrative actions (ORDER PERMUTATIO-48b).

SIMULATOR, NO REAL MONEY, NOT A BANK.

An approval is one registered person's signed statement that one exact action may happen to one
agent, inside a stated window of time. It is bound to the action, the agent and a digest of the
action's parameters, so it cannot be reused for anything else. It has a start and an end (its
valid time). The event store adds the moment the system recorded its use (its recorded time).

What this proves: the signature verifies against the key registered for that person in
``data/people.json``, the person is registered bank staff, and the time of use falls inside the
window. What it does not prove: that the person controls the private key (a stolen key signs as
the person), or that the key in the register is the person's own. Keys in this repository are
labelled stand-ins and no private key exists here.

A window is required and must end. No maximum length is set: that number is the owner's to
choose (ORDER 48b, owner decision D26).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from secrets import token_hex

from permutatio.release import Directory

NAMESPACE = "permutatio-approval-v1"
ACTION_CHANGE_MANDATE = "change_mandate"
ACTION_ROTATE_KEY = "rotate_key"
ACTION_LIFT_QUARANTINE = "lift_quarantine"
ACTIONS = frozenset({ACTION_CHANGE_MANDATE, ACTION_ROTATE_KEY, ACTION_LIFT_QUARANTINE})
Verifier = Callable[[str, bytes, str], bool]


class ApprovalError(ValueError):
    """An approval that does not authorise the action it was offered for."""


@dataclass(frozen=True)
class Approval:
    approval_id: str
    action: str
    subject: str
    """The agent instance the action is done to."""
    params_digest: str
    """Digest of the action's parameters, so an approval covers exactly one change."""
    approver: str
    """A person id from the people register."""
    valid_from: datetime
    valid_to: datetime
    signature: str = field(repr=False)


def params_digest(params: Mapping[str, object]) -> str:
    text = json.dumps(params, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(text.encode()).hexdigest()


STAND_IN = "SIM-SIG:"


def stand_in_signer(key: str) -> Callable[[bytes], str]:
    """A simulation stand-in for a person's signing step: it binds the key to the exact bytes.

    No private key exists in this repository. The demo day and the tests use this so approvals
    can be built and checked without a key ceremony. The real path is ``kya.ssh_verify``.
    """
    return lambda data: STAND_IN + key + ":" + sha256(data).hexdigest()


def stand_in_verify(key: str, payload: bytes, signature: str) -> bool:
    return signature == STAND_IN + key + ":" + sha256(payload).hexdigest()


def mandate_params(tools: Iterable[str], autonomy: str) -> dict[str, object]:
    """What a mandate approval covers: the full new tool list and the autonomy level."""
    return {"tools": sorted(tools), "autonomy": autonomy}


def rotation_params(new_public_key: str, reason: str) -> dict[str, object]:
    """What a rotation approval covers: the new key, as a digest, and the reason."""
    return {"new_key_digest": sha256(new_public_key.encode()).hexdigest(), "reason": reason}


def lift_params(reason: str) -> dict[str, object]:
    """What a quarantine lift approval covers: the stated reason."""
    return {"reason": reason}


def signing_bytes(
    approval_id: str,
    action: str,
    subject: str,
    digest: str,
    approver: str,
    valid_from: datetime,
    valid_to: datetime,
) -> bytes:
    body = {
        "approval_id": approval_id,
        "action": action,
        "subject": subject,
        "params_digest": digest,
        "approver": approver,
        "valid_from": valid_from.isoformat(),
        "valid_to": valid_to.isoformat(),
    }
    return (NAMESPACE + "\n" + json.dumps(body, sort_keys=True, separators=(",", ":"))).encode()


def make_approval(
    *,
    action: str,
    subject: str,
    params: Mapping[str, object],
    approver: str,
    valid_from: datetime,
    valid_to: datetime,
    sign: Callable[[bytes], str],
    approval_id: str | None = None,
) -> Approval:
    """Build an approval. ``sign`` is the approver's own signing step, run on their side."""
    aid = approval_id or "APR-" + token_hex(6)
    digest = params_digest(params)
    data = signing_bytes(aid, action, subject, digest, approver, valid_from, valid_to)
    return Approval(aid, action, subject, digest, approver, valid_from, valid_to, sign(data))


def check_pair(
    approvals: Iterable[Approval],
    *,
    action: str,
    subject: str,
    params: Mapping[str, object],
    now: datetime,
    directory: Directory,
    verifier: Verifier,
    used: set[str],
) -> tuple[Approval, Approval]:
    """Two different registered bank people have signed this exact action, valid now, unused.

    Nothing is recorded here. The caller consumes the pair only once the action itself succeeds.
    """
    pair = tuple(approvals)
    if now.tzinfo is None:
        raise ApprovalError("an approval is checked at a time with a time zone")
    if action not in ACTIONS:
        raise ApprovalError(f"unknown action {action!r}")
    if len(pair) != 2:
        raise ApprovalError("this action needs two signed approvals from two different people")
    want = params_digest(params)
    for a in pair:
        if a.valid_from.tzinfo is None or a.valid_to.tzinfo is None:
            raise ApprovalError("an approval window needs time zones")
        if a.valid_to <= a.valid_from:
            raise ApprovalError("an approval must end after it starts")
        if not a.valid_from <= now < a.valid_to:
            raise ApprovalError(f"approval {a.approval_id} is not valid at this time")
        if (a.action, a.subject) != (action, subject) or a.params_digest != want:
            raise ApprovalError(f"approval {a.approval_id} was not given for this exact action")
        if a.approver not in directory.names or not directory.is_bank_staff(a.approver):
            raise ApprovalError(f"{a.approver} is not registered bank staff")
        key = directory.signing_keys.get(a.approver)
        data = signing_bytes(
            a.approval_id,
            a.action,
            a.subject,
            a.params_digest,
            a.approver,
            a.valid_from,
            a.valid_to,
        )
        if not key or not verifier(key, data, a.signature):
            raise ApprovalError(f"approval {a.approval_id} does not carry {a.approver}'s signature")
        if a.approval_id in used:
            raise ApprovalError(f"approval {a.approval_id} was already used")
    if pair[0].approver == pair[1].approver:
        raise ApprovalError("the two approvals must come from two different people")
    if pair[0].approval_id == pair[1].approval_id:
        raise ApprovalError("the two approvals must be two different approvals")
    return pair[0], pair[1]
