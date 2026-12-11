"""A single-instruction client agent mandate, for the offline message lab."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from permutatio.errors import PermutatioError
from permutatio.ledger import EventStore

if TYPE_CHECKING:
    from permutatio.messages.lab import MessageLab, Payment
    from permutatio.messages.model import Pain001

POLICY = "POL-001 v0.12 section 8.8 rules 1 and 4"
NAMESPACE = "permutatio-synthetic-payment-v1"


def signing_bytes(agent: str, client: str, msg: Pain001) -> bytes:
    return json.dumps([NAMESPACE, agent, client, msg.render()], separators=(",", ":")).encode()


def _entitled(lab: MessageLab, login: str, client: str) -> str:
    directory = lab.release.directory
    person = directory.person(login)
    if person is None or not directory.entitled(person, client):
        raise PermutatioError("an entitled person is required")
    return person


def grant(
    lab: MessageLab,
    client: str,
    msg: Pain001,
    agent: str,
    public_key: str,
    proposer: str,
    checker: str,
) -> None:
    """Two people register a synthetic agent key for one exact instruction."""
    from permutatio.messages.lab import CLIENTS

    people = [_entitled(lab, login, client) for login in (proposer, checker)]
    if len(set(people)) != 2 or not agent.strip():
        raise PermutatioError("two different people and a named agent are required")
    if msg.debtor.account != CLIENTS[client][1]:
        raise PermutatioError("the debtor account must belong to the principal")
    if not re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/]+=*", public_key):
        raise PermutatioError("expected a single Ed25519 public key")
    order = lab._instruction_order(msg, client)
    with lab.store.transaction():
        if lab.store.find(f"instr:{msg.end_to_end_id}") or lab.store.find(
            f"intent:{order.order_id}"
        ):
            raise PermutatioError("mandate must precede payment intake")
        lab.store.append(
            f"agent-grant:{order.order_id}",
            "AGENT_PAYMENT_GRANT",
            {
                "order_id": order.order_id,
                "order_digest": order.digest(),
                "principal": client,
                "agent": agent,
                "public_key": public_key,
                "people": people,
                "policy": POLICY,
                "instruction_digest": hashlib.sha256(signing_bytes(agent, client, msg)).hexdigest(),
            },
        )


def revoke(lab: MessageLab, order_id: str, by: str) -> None:
    with lab.store.transaction():
        row = lab.store.find(f"agent-grant:{order_id}")
        if row is None:
            raise PermutatioError("unknown agent mandate")
        who = _entitled(lab, by, row.payload["principal"])
        lab.store.append(
            f"agent-revoked:{order_id}",
            "AGENT_PAYMENT_REVOKED",
            {
                "order_id": order_id,
                "by": who,
                "agent": row.payload["agent"],
                "policy": POLICY,
            },
        )


def receive_signed(lab: MessageLab, client: str, msg: Pain001, signature: str) -> Payment:
    """Authenticate the exact instruction before recording intake or reserving cash."""
    order_id = f"PAY-{msg.end_to_end_id}"
    with lab.store.transaction():
        row = lab.store.find(f"agent-grant:{order_id}")
        if row is None or lab.store.find(f"agent-revoked:{order_id}"):
            raise PermutatioError("HOLD")
        grant_data = row.payload
        payload = signing_bytes(grant_data["agent"], client, msg)
        digest = hashlib.sha256(payload).hexdigest()
        if client != grant_data["principal"] or digest != grant_data["instruction_digest"]:
            raise PermutatioError("HOLD")
        with TemporaryDirectory() as tmp:
            allowed, sig = Path(tmp, "allowed"), Path(tmp, "signature")
            allowed.write_text("sim-agent " + grant_data["public_key"] + "\n")
            sig.write_text(signature)
            result = subprocess.run(
                [
                    "ssh-keygen",
                    "-Y",
                    "verify",
                    "-I",
                    "sim-agent",
                    "-n",
                    NAMESPACE,
                    "-f",
                    str(allowed),
                    "-s",
                    str(sig),
                ],
                input=payload,
                capture_output=True,
                check=False,
            )
        if result.returncode:
            raise PermutatioError("HOLD")
        lab.store.append(
            f"agent-verified:{order_id}",
            "AGENT_PAYMENT_VERIFIED",
            {
                "order_id": order_id,
                "agent": grant_data["agent"],
                "instruction_digest": digest,
                "signature": signature,
                "policy": POLICY,
            },
        )
        receipt = lab.receive(msg)
        if receipt.duplicate_of is not None:
            from permutatio.messages.lab import uetr_for

            return lab.payment(uetr_for(lab.seed, msg.end_to_end_id))
        return lab._reserve(msg, client, None)


def refusal(store: EventStore, order_id: str, order_digest: str) -> str | None:
    """Called under the release transaction, before writing the outbound intent."""
    grant_row = store.find(f"agent-grant:{order_id}")
    if grant_row is None:
        return None
    if store.find(f"agent-revoked:{order_id}"):
        return "client agent mandate revoked before release"
    if grant_row.payload["order_digest"] != order_digest:
        return "order differs from the client agent mandate"
    if store.find(f"agent-verified:{order_id}") is None:
        return "client agent signature missing"
    return None
