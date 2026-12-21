"""Shared fixture for ORDER PERMUTATIO-49: a Brightwell agent under a client-signed scope.

Real Ed25519 keys made with ssh-keygen. SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

from permutatio import scoped_agent as S
from permutatio.messages.lab import STREET_PARTY, MessageLab

CLIENT = "SIM-CLI-BRIGHTWELL"
SIGNER = "brightwell.treasurer"
OFFICER = "ops.a"
CORBEL = replace(STREET_PARTY, name="Corbel Packaging", account="SIM-EXT-CORBEL")


def keypair(folder: str, name: str) -> tuple[Path, str]:
    key = Path(folder, name)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    return key, " ".join(key.with_suffix(".pub").read_text().split()[:2])


def sign(key: Path, payload: bytes) -> str:
    return subprocess.run(
        ["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", S.NAMESPACE],
        input=payload,
        capture_output=True,
        check=True,
    ).stdout.decode()


class ScopeCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.db = str(Path(tmp.name, "bank.sqlite"))
        self.lab = MessageLab.fresh(path=self.db)
        self.addCleanup(self.lab.store.conn.close)
        self.user_key, self.user_pub = keypair(tmp.name, "user")
        self.agent_key, self.agent_pub = keypair(tmp.name, "agent")
        self.other_key, self.other_pub = keypair(tmp.name, "other")
        proof = sign(
            self.user_key, S.signing_bytes("bind", CLIENT, "P-CLIENT-TREASURER", self.user_pub)
        )
        S.bind_key(self.lab, CLIENT, SIGNER, self.user_pub, proof, OFFICER)
        now = self.lab.clock.now
        self.identity: dict[str, Any] = {
            "type": "identity",
            "id": "SIM-SCOPE-ID-1",
            "client": CLIENT,
            "agent": "SIM-BRIGHTWELL-PAY-AGENT",
            "agent_key": self.agent_pub,
            "valid_from": (now - timedelta(hours=1)).isoformat(),
            "valid_to": (now + timedelta(days=30)).isoformat(),
            "currency": "USD",
            "per_payment_max": "100000.00",
            "cumulative_max": "250000.00",
            "consequential_above": "50000.00",
            "creditors": ["SIM-EXT-CORBEL", "SIM-EXT-HARTLEY"],
        }
        S.issue_identity(self.lab, CLIENT, SIGNER, self.identity, self.sign_scope(self.identity))
        self.task = self.task_scope()
        S.issue_task(self.lab, CLIENT, SIGNER, self.task, self.sign_scope(self.task))

    def task_scope(self, **changes: Any) -> dict[str, Any]:
        base: dict[str, Any] = {
            "type": "task",
            "id": "SIM-SCOPE-TASK-1",
            "client": CLIENT,
            "identity_id": self.identity["id"],
            "identity_digest": S.digest(self.identity),
            "currency": "USD",
            "per_payment_max": "80000.00",
            "cumulative_max": "150000.00",
            "consequential_above": "50000.00",
            "creditors": ["SIM-EXT-CORBEL"],
            "valid_to": (self.lab.clock.now + timedelta(days=7)).isoformat(),
        }
        base.update(changes)
        return base

    def sign_scope(self, scope: dict[str, Any], key: Path | None = None) -> str:
        kind = scope["type"]
        return sign(key or self.user_key, S.signing_bytes(kind, S.canonical(scope).decode()))

    def payment(self, amount: str = "40000.00", remittance: str = "Invoice 4410", **kw: Any):
        creditor = kw.pop("creditor", CORBEL)
        return self.lab.pain001(
            CLIENT, amount, kw.pop("currency", "USD"), creditor=creditor, remittance=remittance
        )

    def agent_sign(self, msg, task_id: str = "SIM-SCOPE-TASK-1", key: Path | None = None) -> str:
        return sign(key or self.agent_key, S.action_bytes(task_id, CLIENT, msg))

    def approve(self, msg, task_id: str = "SIM-SCOPE-TASK-1", key: Path | None = None):
        nonce = S.approval_nonce(self.lab, task_id)
        act = S.action_digest(task_id, CLIENT, msg)
        return (SIGNER, nonce, sign(key or self.user_key, S.approval_bytes(task_id, act, nonce)))

    def nothing_taken_in(self) -> None:
        self.assertEqual(self.lab.store.events("SCOPE_ACTION_ACCEPTED"), [])
        self.assertEqual(self.lab.instructions(), {})
        self.assertEqual(self.lab.release.intents(), [])
