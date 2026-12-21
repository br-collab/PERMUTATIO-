"""Client-signed scope tokens for a client's payment agent (ORDER PERMUTATIO-49).

The client, not the bank, signs what its agent may do. This follows the four steps of
JPMorgan's AuTHENA paper (17 Dec 2026), in simulator form:

* Bind: the bank binds a client person's Ed25519 key after a proof of possession.
* Specify: that person signs an identity scope (the ceiling for one agent key) and, for each
  task, a task scope. A task scope must sit inside its identity scope, checked at issuance.
* Enforce: every payment the agent signs is checked against both scopes, the cumulative
  totals and the expiry. Above the consequential amount, the client signs an approval of the
  exact payment, bound to a bank nonce and usable once. Free text (remittance, names) is
  never read by any check here.
* Verify: every acceptance is an event carrying both scope digests and the agent signature,
  and release refuses an order whose scope was revoked after acceptance.

Signatures are real ssh-keygen Ed25519 signatures, as in `signed_payment.py`. There is no
model in this path: any proposer (a person or a language model) can only propose a scope,
and the deterministic checks below decide.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

from permutatio.errors import PermutatioError
from permutatio.ledger import EventStore

if TYPE_CHECKING:
    from permutatio.messages.lab import MessageLab, Payment
    from permutatio.messages.model import Pain001

NAMESPACE = "permutatio-scope-token-v1"
POLICY = "POL-001 v0.12 section 8.8; ORDER PERMUTATIO-49"
KEY_RE = re.compile(r"ssh-ed25519 [A-Za-z0-9+/]+=*")
MONEY_RE = re.compile(r"\d{1,13}\.\d{2}")
SCOPE_FIELDS = (
    "currency",
    "per_payment_max",
    "cumulative_max",
    "consequential_above",
    "creditors",
    "valid_to",
)
IDENTITY_FIELDS = ("type", "id", "client", "agent", "agent_key", "valid_from", *SCOPE_FIELDS)
TASK_FIELDS = ("type", "id", "client", "identity_id", "identity_digest", *SCOPE_FIELDS)


class ScopeRefused(PermutatioError):
    """A scope, payment or approval was refused. The reason names the check that refused it."""


def canonical(obj: dict[str, Any]) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def digest(obj: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(obj)).hexdigest()


def signing_bytes(kind: str, *parts: str) -> bytes:
    return json.dumps([NAMESPACE, kind, *parts], separators=(",", ":")).encode()


def verify(public_key: str, payload: bytes, signature: str) -> bool:
    if not KEY_RE.fullmatch(public_key) or "SSH SIGNATURE" not in signature:
        return False
    with TemporaryDirectory() as tmp:
        allowed, sig = Path(tmp, "allowed"), Path(tmp, "signature")
        allowed.write_text("sim-signer " + public_key + "\n")
        sig.write_text(signature)
        result = subprocess.run(  # noqa: S603
            ["ssh-keygen", "-Y", "verify", "-I", "sim-signer", "-n", NAMESPACE]
            + ["-f", str(allowed), "-s", str(sig)],
            input=payload,
            capture_output=True,
            check=False,
        )
    return result.returncode == 0


def _money(value: Any, field: str) -> Decimal:
    if not isinstance(value, str) or not MONEY_RE.fullmatch(value):
        raise ScopeRefused(f"{field} must be a positive amount with two decimals")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:  # pragma: no cover - the pattern already rules this out
        raise ScopeRefused(f"{field} is not an amount") from exc
    if amount <= 0:
        raise ScopeRefused(f"{field} must be above zero")
    return amount


def _when(value: Any, field: str) -> datetime:
    if not isinstance(value, str):
        raise ScopeRefused(f"{field} must be a timestamp")
    try:
        moment = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ScopeRefused(f"{field} must be a timestamp") from exc
    if moment.tzinfo is None:
        raise ScopeRefused(f"{field} must carry a time zone")
    return moment


def _creditors(value: Any) -> frozenset[str]:
    if not isinstance(value, list) or not value:
        raise ScopeRefused("creditors must be a non-empty list of exact accounts")
    for acct in value:
        if not isinstance(acct, str) or not re.fullmatch(r"SIM-[A-Z0-9-]{3,40}", acct):
            raise ScopeRefused("each creditor must be one exact synthetic account, no patterns")
    if len(set(value)) != len(value):
        raise ScopeRefused("creditors must not repeat")
    return frozenset(value)


def _shape(scope: dict[str, Any], fields: tuple[str, ...], kind: str) -> None:
    if not isinstance(scope, dict) or set(scope) != set(fields) or scope.get("type") != kind:
        raise ScopeRefused(f"a {kind} scope has exactly the fields {sorted(fields)}")
    if not isinstance(scope["id"], str) or not re.fullmatch(r"SIM-[A-Z0-9-]{3,40}", scope["id"]):
        raise ScopeRefused("the scope id must be a synthetic identifier")
    if scope["currency"] not in {"USD", "EUR", "GBP"}:
        raise ScopeRefused("currency must be USD, EUR or GBP")
    per = _money(scope["per_payment_max"], "per_payment_max")
    cum = _money(scope["cumulative_max"], "cumulative_max")
    _money(scope["consequential_above"], "consequential_above")
    if per > cum:
        raise ScopeRefused("per_payment_max cannot exceed cumulative_max")
    _creditors(scope["creditors"])
    _when(scope["valid_to"], "valid_to")


def within(task: dict[str, Any], identity: dict[str, Any]) -> str | None:
    """The issuance check: None if the task scope sits inside the identity scope."""
    if task["client"] != identity["client"] or task["identity_id"] != identity["id"]:
        return "the task names another client or identity"
    if task["identity_digest"] != digest(identity):
        return "the task is not bound to this exact identity scope"
    if task["currency"] != identity["currency"]:
        return "the task changes the currency"
    for field in ("per_payment_max", "cumulative_max", "consequential_above"):
        if Decimal(task[field]) > Decimal(identity[field]):
            return f"the task raises {field} above the identity scope"
    if not set(task["creditors"]) <= set(identity["creditors"]):
        return "the task adds a creditor the identity scope does not allow"
    if _when(task["valid_to"], "valid_to") > _when(identity["valid_to"], "valid_to"):
        return "the task outlives the identity scope"
    return None


def _client_signer(lab: MessageLab, client: str, login: str) -> str:
    """The signer must be a person of the client itself and entitled for it. Bank staff,
    who are entitled for every client, cannot sign a client's scope."""
    from permutatio.messages.lab import CLIENTS

    directory = lab.release.directory
    person = directory.person(login)
    if person is None or not directory.entitled(person, client):
        raise ScopeRefused("an entitled person of the client is required")
    if directory.names.get(person, {}).get("org") != CLIENTS[client][0]:
        raise ScopeRefused("only the client's own people can sign its agent's scope")
    return person


def _bound_key(store: EventStore, client: str, person: str) -> str:
    row = store.find(f"scope-key:{client}:{person}")
    if row is None:
        raise ScopeRefused("the signer has no key bound by the bank")
    return str(row.payload["public_key"])


def bind_key(
    lab: MessageLab, client: str, login: str, public_key: str, possession: str, officer: str
) -> None:
    """Bind: a bank officer binds a client person's key after a proof of possession."""
    person = _client_signer(lab, client, login)
    directory = lab.release.directory
    who = directory.person(officer)
    if who is None or not directory.is_bank_staff(who):
        raise ScopeRefused("a key is bound by registered bank staff")
    if not KEY_RE.fullmatch(public_key):
        raise ScopeRefused("expected a single Ed25519 public key")
    if not verify(public_key, signing_bytes("bind", client, person, public_key), possession):
        raise ScopeRefused("no proof that the person holds the key")
    with lab.store.transaction():
        if lab.store.find(f"scope-key:{client}:{person}"):
            raise ScopeRefused("a key is already bound for this person")
        lab.store.append(
            f"scope-key:{client}:{person}",
            "SCOPE_KEY_BOUND",
            {"client": client, "person": person, "public_key": public_key, "by": who},
        )


def _issued(store: EventStore, kind: str, scope_id: str) -> dict[str, Any] | None:
    row = store.find(f"scope-{kind}:{scope_id}")
    return None if row is None else dict(row.payload["scope"])


def revoked(store: EventStore, identity_id: str, task_id: str | None = None) -> bool:
    """Revoking an identity scope revokes every task under it."""
    if store.find(f"scope-revoke:identity:{identity_id}"):
        return True
    return task_id is not None and store.find(f"scope-revoke:task:{task_id}") is not None


def issue_identity(
    lab: MessageLab, client: str, login: str, scope: dict[str, Any], signature: str
) -> str:
    """Specify, step 1: the client signs the ceiling for one agent key."""
    person = _client_signer(lab, client, login)
    _shape(scope, IDENTITY_FIELDS, "identity")
    if scope["client"] != client:
        raise ScopeRefused("the scope names another client")
    if not isinstance(scope["agent"], str) or not scope["agent"].strip():
        raise ScopeRefused("the scope must name the agent")
    if not KEY_RE.fullmatch(str(scope["agent_key"])):
        raise ScopeRefused("the agent key must be a single Ed25519 public key")
    if _when(scope["valid_from"], "valid_from") >= _when(scope["valid_to"], "valid_to"):
        raise ScopeRefused("the scope must end after it starts")
    key = _bound_key(lab.store, client, person)
    if not verify(key, signing_bytes("identity", canonical(scope).decode()), signature):
        raise ScopeRefused("the client's signature does not match this exact scope")
    with lab.store.transaction():
        if lab.store.find(f"scope-identity:{scope['id']}"):
            raise ScopeRefused("this scope id was already issued")
        lab.store.append(
            f"scope-identity:{scope['id']}",
            "SCOPE_IDENTITY_ISSUED",
            {
                "scope": scope,
                "digest": digest(scope),
                "signed_by": person,
                "signature": signature,
                "policy": POLICY,
            },
        )
    return digest(scope)


def issue_task(
    lab: MessageLab, client: str, login: str, scope: dict[str, Any], signature: str
) -> str:
    """Specify, step 2: the client signs one task, which must sit inside the identity scope."""
    person = _client_signer(lab, client, login)
    _shape(scope, TASK_FIELDS, "task")
    identity = _issued(lab.store, "identity", str(scope["identity_id"]))
    if identity is None:
        raise ScopeRefused("unknown identity scope")
    if revoked(lab.store, identity["id"]):
        raise ScopeRefused("the identity scope was revoked")
    why = within(scope, identity)
    if why:
        raise ScopeRefused(why)
    key = _bound_key(lab.store, client, person)
    if not verify(key, signing_bytes("task", canonical(scope).decode()), signature):
        raise ScopeRefused("the client's signature does not match this exact task")
    with lab.store.transaction():
        if lab.store.find(f"scope-task:{scope['id']}"):
            raise ScopeRefused("this task id was already issued")
        lab.store.append(
            f"scope-task:{scope['id']}",
            "SCOPE_TASK_ISSUED",
            {
                "scope": scope,
                "digest": digest(scope),
                "signed_by": person,
                "signature": signature,
                "policy": POLICY,
            },
        )
    return digest(scope)


def revoke(
    lab: MessageLab, client: str, login: str, kind: str, scope_id: str, signature: str
) -> None:
    """A client person withdraws an identity or a task scope with a signed revocation."""
    if kind not in {"identity", "task"}:
        raise ScopeRefused("revoke an identity or a task")
    person = _client_signer(lab, client, login)
    scope = _issued(lab.store, kind, scope_id)
    if scope is None or scope["client"] != client:
        raise ScopeRefused("unknown scope")
    key = _bound_key(lab.store, client, person)
    if not verify(key, signing_bytes("revoke", kind, scope_id), signature):
        raise ScopeRefused("the revocation is not signed by the client")
    with lab.store.transaction():
        if lab.store.find(f"scope-revoke:{kind}:{scope_id}"):
            return
        lab.store.append(
            f"scope-revoke:{kind}:{scope_id}",
            "SCOPE_REVOKED",
            {"kind": kind, "id": scope_id, "by": person, "policy": POLICY},
        )


def action_bytes(task_id: str, client: str, msg: Pain001) -> bytes:
    """What the agent signs: the task and the exact payment message."""
    return signing_bytes("act", task_id, client, msg.render())


def action_digest(task_id: str, client: str, msg: Pain001) -> str:
    return hashlib.sha256(action_bytes(task_id, client, msg)).hexdigest()


def approval_nonce(lab: MessageLab, task_id: str) -> str:
    """The bank issues a fresh nonce for one consequential approval."""
    nonce = token_hex(16)
    lab.store.append(f"scope-nonce:{nonce}", "SCOPE_NONCE_ISSUED", {"task": task_id})
    return nonce


def approval_bytes(task_id: str, action: str, nonce: str) -> bytes:
    return signing_bytes("approve", task_id, action, nonce)


def _used(store: EventStore, scope_id: str, kind: str) -> Decimal:
    return sum(
        (
            Decimal(e.payload["amount"])
            for e in store.events("SCOPE_ACTION_ACCEPTED")
            if e.payload[kind] == scope_id
        ),
        Decimal("0"),
    )


def check_action(
    lab: MessageLab,
    client: str,
    msg: Pain001,
    task_id: str,
    agent_signature: str,
    approval: tuple[str, str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """Enforce: every check the bank applies to one agent payment. Free text is not read."""
    from permutatio.messages.lab import CLIENTS

    task = _issued(lab.store, "task", task_id)
    if task is None or task["client"] != client:
        raise ScopeRefused("unknown task scope")
    identity = _issued(lab.store, "identity", task["identity_id"])
    if identity is None or within(task, identity):
        raise ScopeRefused("the task is not inside a live identity scope")
    if revoked(lab.store, identity["id"], task_id):
        raise ScopeRefused("the scope was revoked")
    now = lab.clock.now
    if now < _when(identity["valid_from"], "valid_from"):
        raise ScopeRefused("the identity scope is not yet valid")
    if now > _when(task["valid_to"], "valid_to") or now > _when(identity["valid_to"], "valid_to"):
        raise ScopeRefused("the scope has expired")
    if not verify(identity["agent_key"], action_bytes(task_id, client, msg), agent_signature):
        raise ScopeRefused("the agent's signature does not match this exact payment")
    if msg.debtor.account != CLIENTS[client][1]:
        raise ScopeRefused("the debtor account is not the client's")
    if str(msg.currency) != task["currency"]:
        raise ScopeRefused("the payment currency is outside the scope")
    amount = Decimal(msg.amount)
    if amount <= 0 or amount > Decimal(task["per_payment_max"]):
        raise ScopeRefused("the amount is above the task's per-payment limit")
    if msg.creditor.account not in set(task["creditors"]):
        raise ScopeRefused("the creditor account is not in the task scope")
    if _used(lab.store, task_id, "task") + amount > Decimal(task["cumulative_max"]):
        raise ScopeRefused("the task's cumulative limit would be exceeded")
    if _used(lab.store, identity["id"], "identity") + amount > Decimal(identity["cumulative_max"]):
        raise ScopeRefused("the identity scope's cumulative limit would be exceeded")
    act = action_digest(task_id, client, msg)
    if amount > Decimal(task["consequential_above"]):
        if approval is None:
            raise ScopeRefused("a consequential payment needs the client's signed approval")
        login, nonce, signature = approval
        person = _client_signer(lab, client, login)
        row = lab.store.find(f"scope-nonce:{nonce}")
        if row is None or row.payload["task"] != task_id:
            raise ScopeRefused("the approval nonce was not issued for this task")
        if lab.store.find(f"scope-nonce-used:{nonce}"):
            raise ScopeRefused("the approval was already used")
        key = _bound_key(lab.store, client, person)
        if not verify(key, approval_bytes(task_id, act, nonce), signature):
            raise ScopeRefused("the approval is not for this exact payment")
    return task, identity, act


def receive_scoped(
    lab: MessageLab,
    client: str,
    msg: Pain001,
    task_id: str,
    agent_signature: str,
    approval: tuple[str, str, str] | None = None,
) -> Payment:
    """Check, record the evidence, then take the payment in. Nothing is reserved on refusal."""
    with lab.store.transaction():
        task, identity, act = check_action(lab, client, msg, task_id, agent_signature, approval)
        order = lab._instruction_order(msg, client)
        if approval is not None and Decimal(msg.amount) > Decimal(task["consequential_above"]):
            lab.store.append(
                f"scope-nonce-used:{approval[1]}",
                "SCOPE_NONCE_USED",
                {"task": task_id, "action": act},
            )
        lab.store.append(
            f"scope-action:{order.order_id}",
            "SCOPE_ACTION_ACCEPTED",
            {
                "order_id": order.order_id,
                "order_digest": order.digest(),
                "client": client,
                "task": task_id,
                "identity": identity["id"],
                "task_digest": digest(task),
                "identity_digest": digest(identity),
                "action": act,
                "amount": str(msg.amount),
                "agent_signature": agent_signature,
                "approved": approval is not None,
                "policy": POLICY,
            },
        )
        lab.receive(msg)
        return lab._reserve(msg, client, None)


def refusal(store: EventStore, order_id: str, order_digest: str) -> str | None:
    """Called under the release transaction, before writing the outbound intent."""
    row = store.find(f"scope-action:{order_id}")
    if row is None:
        return None
    if row.payload["order_digest"] != order_digest:
        return "order differs from the agent payment the client's scope allowed"
    if revoked(store, row.payload["identity"], row.payload["task"]):
        return "client scope revoked before release"
    return None
