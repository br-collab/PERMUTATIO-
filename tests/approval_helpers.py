"""Shared helpers: build signed approvals with the stand-in keys of the people register.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime, timedelta

from permutatio.approvals import ACTION_CHANGE_MANDATE, Approval, make_approval, mandate_params
from permutatio.kya import AgentMandate, Registry
from permutatio.release import Directory


def stand_in_verify(key: str, payload: bytes, signature: str) -> bool:
    """The test registries' verifier: a signature is "sig:" plus the key."""
    return signature == "sig:" + key


def signer_for(person: str) -> Callable[[bytes], str]:
    key = Directory.load().signing_keys[person]
    return lambda _data: "sig:" + key


def approve(
    action: str,
    subject: str,
    params: Mapping[str, object],
    person: str,
    now: datetime,
    *,
    start: timedelta = timedelta(minutes=-5),
    length: timedelta = timedelta(hours=1),
    approval_id: str | None = None,
) -> Approval:
    return make_approval(
        action=action,
        subject=subject,
        params=params,
        approver=person,
        valid_from=now + start,
        valid_to=now + start + length,
        sign=signer_for(person),
        approval_id=approval_id,
    )


def pair(
    action: str,
    subject: str,
    params: Mapping[str, object],
    now: datetime,
    people: tuple[str, str] = ("P-ALICE", "P-BOB"),
) -> tuple[Approval, Approval]:
    return (
        approve(action, subject, params, people[0], now),
        approve(action, subject, params, people[1], now),
    )


def change_mandate(
    reg: Registry,
    instance: str,
    new: AgentMandate,
    now: datetime,
    people: tuple[str, str] = ("P-ALICE", "P-BOB"),
) -> None:
    """Change a mandate the way the code now requires: two signed, exact, current approvals."""
    reg.approval_verifier = stand_in_verify
    reg.change_mandate(
        instance,
        new,
        approvals=pair(
            ACTION_CHANGE_MANDATE, instance, mandate_params(new.tools, new.autonomy), now, people
        ),
        now=now,
    )
