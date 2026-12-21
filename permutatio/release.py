"""The release engine and the agent boundary (ORDER PERMUTATIO-5).

Charter section 8 and rules B1, B3, B6, B7, B9, B22, B25: agents propose, code
releases, people authorize.

* **Authorization binds the exact order** (B1). An approval is a signature over a
  canonical digest of the order: principal, debit account and owner, beneficiary
  and destination, amount, currency, value date and the execution choices allowed.
  Any material change voids it.
* **People, not accounts, are separated** (B7). Maker and checker must resolve to
  two different registered people; two logins of one person are one person.
* **Authority is listed** (B6, section 8.1). Each agent has a maximum tier; no agent
  holds A3 directly, approves, releases or halts. A request from one agent gives
  another no authority.
* **Screening must prove coverage** (B3). Release needs an authoritative CLEAR for
  every party of the exact order. A missing party, an agent's own extraction, or a
  note that reads like an instruction is never a clearance.
* **One commit point** (B22). At release, in one transaction: the current mandate
  version is checked, and the approved digest, the decision and the outbound intent
  are bound together. A crash before commit leaves nothing; after it, the intent is
  recorded and resolved by evidence.
* **Reasons go to people, never to agents** (section 2 principle 4, B9, B25).
* **Emergency halt** (8.3 rule 7): a person freezes every release at once; no agent
  can trigger, delay or undo it.
* **One release path** (ORDER PERMUTATIO-7). Message-lab payments and sweeps release
  through this engine too. A checker must be entitled for the order's principal. A
  standing instruction signed by two people (a sweep agreement) authorizes repeated
  orders within its bounds; anything outside them needs a per-order approval.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any

from permutatio import scoped_agent, signed_payment
from permutatio.clock import Clock
from permutatio.errors import PermutatioError
from permutatio.ledger import EventStore
from permutatio.rails import (
    Disposition,
    FinalityNeed,
    Position,
    RailRegister,
    RouteRequest,
    decide,
    position_to_dict,
)
from permutatio.refdata import DEFAULT_DATA_DIR


class Tier(StrEnum):
    A0 = "A0"
    A1 = "A1"
    A2 = "A2"
    A3 = "A3"
    A4 = "A4"


TIER_ORDER = [Tier.A0, Tier.A1, Tier.A2, Tier.A3, Tier.A4]

ACTION_TIER: dict[str, Tier] = {
    "read": Tier.A0,
    "recommend": Tier.A1,
    "stage": Tier.A2,
    "approve": Tier.A4,
    "release": Tier.A4,
    "revoke_mandate": Tier.A4,
    "change_mandate": Tier.A4,
    "halt": Tier.A4,
    "resume": Tier.A4,
    "clear_screening": Tier.A4,
}
"""The tier each action needs. A4 is human only. Release by the engine itself is not an
agent action: it is the engine executing a person's approval or standing instruction."""

BENEFICIARY_PROPOSED = "BENEFICIARY_PROPOSED"
BENEFICIARY_VERIFIED = "BENEFICIARY_VERIFIED"
BENEFICIARY_REVOKED = "BENEFICIARY_REVOKED"
BANK_ORG = "Talvane Bank"
"""The organisation whose staff make the call-back (data/people.json, field org)."""
CALLBACK_PROPOSED = "CALLBACK_NUMBER_PROPOSED"
CALLBACK_CHANGED = "CALLBACK_NUMBER_CHANGED"

GENERIC_REFUSAL = "MS03"
"""Generic ISO 20022 status reason (reason not specified, agent generated) for policy
refusals sent to external systems (B9). To verify against the current external code list."""

SYNTAX_CODES = frozenset({"FF01", "CH16", "AM12", "BE07"})
"""Syntax and schema codes that may be returned in detail (B25 allowlist). To verify
against the current external code list."""


class AuthorityError(PermutatioError):
    """An actor tried an action its identity or tier does not allow."""


class Halted(PermutatioError):
    """The emergency halt is on."""


# ---- identities ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Directory:
    """Registered people (with their logins) and registered agents (with their max tier)."""

    people: dict[str, str]
    """login -> person id. Two logins of one person map to the same person (B7)."""
    agents: dict[str, Tier]
    """agent id -> maximum tier (section 8.2)."""
    screeners: frozenset[str] = frozenset({"screening-service"})
    """System identities whose results may clear a party (B3; review CTRL-1, F02)."""
    approve_for: dict[str, frozenset[str]] = field(default_factory=dict)
    """person id -> principals they may authorize for; "*" is any principal. A person
    with no entry may authorize for nobody (fail closed)."""
    names: dict[str, dict[str, str]] = field(default_factory=dict)
    """person id -> name, organisation and role, for screens and records."""
    signing_keys: dict[str, str] = field(default_factory=dict)
    """person id -> the public key their signed approvals verify against (ORDER 48b)."""
    version: str = "inline"

    @classmethod
    def load(cls, data_dir: Path = DEFAULT_DATA_DIR) -> Directory:
        """The one register of people, agents and screeners (data/people.json)."""
        doc: dict[str, Any] = json.loads((data_dir / "people.json").read_text(encoding="utf-8"))
        people = {login: p["id"] for p in doc["people"] for login in p["logins"]}
        if len(people) != sum(len(p["logins"]) for p in doc["people"]):
            raise PermutatioError("a login is listed for two people in people.json")
        return cls(
            people=people,
            agents={a["id"]: Tier(a["max_tier"]) for a in doc["agents"]},
            screeners=frozenset(doc["screeners"]),
            approve_for={p["id"]: frozenset(p["approve_for"]) for p in doc["people"]},
            names={p["id"]: {"name": p["name"], "org": p["org"], "role": p["role"]}
                   for p in doc["people"]},
            signing_keys={p["id"]: p["signing_key"] for p in doc["people"] if p.get("signing_key")},
            version=doc["version"],
        )  # fmt: skip

    def person(self, login: str) -> str | None:
        return self.people.get(login)

    def entitled(self, person: str, principal: str) -> bool:
        allowed = self.approve_for.get(person, frozenset())
        return "*" in allowed or principal in allowed

    def is_bank_staff(self, person: str) -> bool:
        """The call-back is made by the bank, independent of the client being verified."""
        return self.names.get(person, {}).get("org") == BANK_ORG

    def is_agent(self, actor: str) -> bool:
        return actor in self.agents

    def require(self, actor: str, action: str) -> str:
        """The identity allowed to take the action, or AuthorityError."""
        need = ACTION_TIER[action]
        if self.is_agent(actor):
            tier = self.agents[actor]
            if need is Tier.A4 or TIER_ORDER.index(tier) < TIER_ORDER.index(need):
                raise AuthorityError(f"agent {actor} (max {tier}) cannot {action}")
            return actor
        person = self.person(actor)
        if person is None:
            raise AuthorityError(f"{actor} is not a registered person or agent")
        return person


class RuleUnknown(PermutatioError):
    """A rule code the register does not hold."""


@dataclass(frozen=True)
class Rule:
    code: str
    dispositions: tuple[str, ...]
    statement: str
    charter: str
    family: str = "release"
    """"release" for the release engine's codes, "kya" for the control plane's (ORDER 40)."""


@dataclass(frozen=True)
class Reason:
    """One reason the engine gives under a code (ORDER 34).

    Either fixed text, with ``{}`` where a value is filled in, or an expression the engine
    computes elsewhere (then ``origin`` names where). A computed reason matches any text, so it
    is used only when no fixed text under the same code matches.

    A part (``part_of`` names its computed parent) is one sentence the parent's origin can
    produce (ORDER 39). Parts never answer ``reason_id``; they answer ``part_ids``. A parent
    that joins several sentences gives its ``joiner``.
    """

    id: str
    code: str
    disposition: str | None = None
    template: str | None = None
    expression: str | None = None
    origin: str | None = None
    part_of: str | None = None
    joiner: str | None = None

    @property
    def is_computed(self) -> bool:
        return self.template is None

    @property
    def fixed_length(self) -> int:
        """How much of the template is fixed text, the measure of how specific a match is."""
        return 0 if self.template is None else len(self.template.replace("{}", ""))

    def matches(self, text: str) -> bool:
        if self.template is None:
            return True
        pattern = re.escape(self.template).replace(re.escape("{}"), ".+?")
        return re.fullmatch(pattern, text, flags=re.DOTALL) is not None


@dataclass(frozen=True)
class RuleRegister:
    """The release engine's decision codes, each with the rule in its own words (ORDER 31).

    The register is data (data/rules.json). A drift test ties it to the code in both
    directions, so a code cannot be added or dropped without the register changing. The
    reasons under each code are registered too (ORDER 34).
    """

    rules: dict[str, Rule]
    version: str = "inline"
    reasons: dict[str, Reason] = field(default_factory=dict)

    @classmethod
    def load(cls, data_dir: Path = DEFAULT_DATA_DIR) -> RuleRegister:
        doc: dict[str, Any] = json.loads((data_dir / "rules.json").read_text(encoding="utf-8"))
        rules = {
            r["code"]: Rule(
                r["code"],
                tuple(r["dispositions"]),
                r["statement"],
                r["charter"],
                r.get("family", "release"),
            )
            for r in doc["rules"]
        }
        if len(rules) != len(doc["rules"]):
            raise PermutatioError("a rule code is listed twice in rules.json")
        reasons = {
            r["id"]: Reason(
                r["id"], r["code"], r.get("disposition"), r.get("template"),
                r.get("expression"), r.get("origin"), r.get("part_of"), r.get("joiner"),
            )
            for r in doc.get("reasons", [])
        }  # fmt: skip
        if len(reasons) != len(doc.get("reasons", [])):
            raise PermutatioError("a reason id is listed twice in rules.json")
        for reason in reasons.values():
            if reason.code not in rules:
                raise PermutatioError(f"reason {reason.id} names an unknown code {reason.code}")
            if reason.part_of is not None:
                parent = reasons.get(reason.part_of)
                if parent is None or parent.code != reason.code or not parent.is_computed:
                    raise PermutatioError(
                        f"reason {reason.id} is a part of {reason.part_of}, which is not a "
                        f"computed reason under {reason.code}"
                    )
                if reason.is_computed:
                    raise PermutatioError(f"part {reason.id} has no fixed text")
        return cls(rules=rules, version=doc["version"], reasons=reasons)

    def reason_id(self, code: str, text: str) -> str | None:
        """The registered reason that produced this text under this code, or None.

        A fixed text that matches exactly one entry wins. Otherwise a single computed entry for
        the code is used. Two fixed matches, or none, resolve to nothing: it fails closed.
        """
        mine = [r for r in self.reasons.values() if r.code == code and r.part_of is None]
        fixed = [r for r in mine if not r.is_computed and r.matches(text)]
        if len(fixed) == 1:
            return fixed[0].id
        if fixed:
            return None
        computed = [r for r in mine if r.is_computed]
        return computed[0].id if len(computed) == 1 else None

    def part_ids(self, code: str, text: str) -> tuple[str, ...] | None:
        """The registered sentences a computed reason is made of, in order, or None.

        Only a text that resolves to a computed reason has parts. It is split at the parent's
        joiner, and each piece (the shortest run of chunks that fits a part, since a sentence may
        itself hold the joiner) takes the most specific part whose text it fits. A piece that
        fits no part, or two equally specific parts, resolves the whole text to nothing: it
        fails closed. A nested join inside one sentence gives one extra piece for the inner
        sentence.
        """
        parent_id = self.reason_id(code, text)
        parent = self.reasons.get(parent_id) if parent_id else None
        if parent is None or not parent.is_computed:
            return None
        chunks = text.split(parent.joiner) if parent.joiner else [text]
        parts = [r for r in self.reasons.values() if r.part_of == parent.id]
        found: list[str] = []
        at = 0
        while at < len(chunks):
            for end in range(at + 1, len(chunks) + 1):  # shortest first: a sentence may hold ';'
                piece = (parent.joiner or "").join(chunks[at:end])
                fits = [r for r in parts if r.matches(piece)]
                if not fits:
                    continue
                best = max(r.fixed_length for r in fits)
                top = [r for r in fits if r.fixed_length == best]
                if len(top) != 1:
                    return None
                found.append(top[0].id)
                at = end
                break
            else:
                return None
        return tuple(found)

    def statement(self, code: str) -> str:
        if code not in self.rules:
            raise RuleUnknown(f"{code} is not in the rule register")
        return self.rules[code].statement


@dataclass(frozen=True)
class CallbackNumbers:
    """The register of call-back numbers on file, one list per client (charter 8.7).

    The numbers are recorded at onboarding (data/callback_numbers.json). A number that arrives
    with a payment request, or with an email asking for a change, is never on file, and the
    engine has no way to add one.
    """

    numbers: dict[str, frozenset[str]]
    version: str = "inline"

    @classmethod
    def load(cls, data_dir: Path = DEFAULT_DATA_DIR) -> CallbackNumbers:
        doc: dict[str, Any] = json.loads(
            (data_dir / "callback_numbers.json").read_text(encoding="utf-8")
        )
        numbers = {k: frozenset(v) for k, v in doc["clients"].items()}
        if any(not v for v in numbers.values()):
            raise PermutatioError("a client has no call-back number on file")
        return cls(numbers=numbers, version=doc["version"])

    def on_file(self, principal: str, number: str) -> bool:
        return number.strip() in self.numbers.get(principal, frozenset())

    def first(self, principal: str) -> str:
        found = sorted(self.numbers.get(principal, frozenset()))
        if not found:
            raise AuthorityError(f"no call-back number is on file for {principal}")
        return found[0]


@dataclass(frozen=True)
class StaffAssignments:
    """Which bank staff cover which client (ORDER 41; data/staff_assignments.json).

    An internal policy choice (category P), not a charter requirement. Charter 8.7 needs a
    different human to check; this register says which humans may act for a client at all.
    Every client must have at least two people, so the maker and the checker can differ.
    """

    staff: dict[str, frozenset[str]]
    version: str = "inline"

    @classmethod
    def load(cls, data_dir: Path = DEFAULT_DATA_DIR) -> StaffAssignments:
        doc: dict[str, Any] = json.loads(
            (data_dir / "staff_assignments.json").read_text(encoding="utf-8")
        )
        staff = {k: frozenset(v) for k, v in doc["clients"].items()}
        if any(len(v) < 2 for v in staff.values()):
            raise PermutatioError("every client needs at least two assigned staff (maker, checker)")
        return cls(staff=staff, version=doc["version"])

    def assigned(self, person: str, client: str) -> bool:
        return person in self.staff.get(client, frozenset())


# ---- the order and its digest --------------------------------------------------------------------


@dataclass(frozen=True)
class Order:
    order_id: str
    principal: str
    debit_account: str
    account_owner: str
    beneficiary_name: str
    beneficiary_account: str
    beneficiary_bank_rails: tuple[str, ...]
    amount: Decimal
    currency: str
    value_date: date
    finality: str = FinalityNeed.SAME_DAY_FINAL.value
    named_rail: str | None = None
    beneficiary_on_us: bool = False
    parties: tuple[str, ...] = ()
    """Every party screening must cover (debtor, creditor, agents in the chain)."""
    standing_id: str | None = None
    """The standing instruction this order executes under, if any (ORDER PERMUTATIO-7)."""

    def required_parties(self) -> tuple[str, ...]:
        """Every party screening must cover: derived from the order itself, never only from
        a caller's list, so the debtor and the beneficiary can never be left out (F02)."""
        derived = {self.principal, self.account_owner, self.beneficiary_account}
        return tuple(sorted(derived | set(self.parties)))

    def problems(self) -> list[str]:
        """Shape checks every public entry point applies (review CTRL-1, F04)."""
        out = []
        if not self.amount.is_finite() or self.amount <= 0:
            out.append(f"amount {self.amount} must be a finite positive number")
        elif self.amount != self.amount.quantize(Decimal("0.01")):
            out.append(f"amount {self.amount} has more than two decimal places")
        for name in ("principal", "debit_account", "beneficiary_account", "beneficiary_name"):
            if not str(getattr(self, name)).strip():
                out.append(f"{name} is empty")
        return out

    def canonical(self) -> dict[str, Any]:
        d = asdict(self)
        d["amount"] = str(self.amount)
        d["value_date"] = self.value_date.isoformat()
        d["beneficiary_bank_rails"] = sorted(self.beneficiary_bank_rails)
        d["parties"] = sorted(self.parties)
        return d

    def digest(self) -> str:
        blob = json.dumps(self.canonical(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    @classmethod
    def from_canonical(cls, d: dict[str, Any]) -> Order:
        return cls(
            d["order_id"], d["principal"], d["debit_account"], d["account_owner"],
            d["beneficiary_name"], d["beneficiary_account"], tuple(d["beneficiary_bank_rails"]),
            Decimal(d["amount"]), d["currency"], date.fromisoformat(d["value_date"]),
            d["finality"], d["named_rail"], bool(d["beneficiary_on_us"]), tuple(d["parties"]),
            d.get("standing_id"),
        )  # fmt: skip


@dataclass(frozen=True)
class Provenance:
    """Every agent output carries provenance (section 8.3 rule 5)."""

    agent: str
    version: str
    inputs_digest: str
    policy_row: str


@dataclass(frozen=True)
class Mandate:
    mandate_id: str
    version: int
    principal: str
    per_payment_limit: Decimal
    daily_limit: Decimal
    checker_above: Decimal
    """Above this amount a checker and a second channel are required (B5, B23)."""
    status: str = "ACTIVE"
    currency: str = "USD"
    """Limits are in this currency; orders in another currency are refused (F08)."""


@dataclass(frozen=True)
class StandingInstruction:
    """Repeated orders two people authorized once, within fixed bounds (a sweep agreement).

    It authorizes only orders from this principal and debit account, in this currency, to
    one of the listed beneficiary accounts, each no larger than ``max_amount``.
    """

    standing_id: str
    version: int
    principal: str
    debit_accounts: tuple[str, ...]
    currency: str
    beneficiaries: tuple[str, ...]
    max_amount: Decimal
    status: str = "ACTIVE"

    def covers(self, order: Order) -> str | None:
        """Why this instruction does not cover the order, or None if it does."""
        if self.status != "ACTIVE":
            return f"standing instruction {self.standing_id} is {self.status}"
        if order.principal != self.principal:
            return "the standing instruction does not cover this principal"
        if order.debit_account not in self.debit_accounts:
            return "the standing instruction does not cover this debit account"
        if order.currency != self.currency:
            return f"the standing instruction is in {self.currency}, not {order.currency}"
        if order.beneficiary_account not in self.beneficiaries:
            return "the destination is not one the standing instruction lists (B1)"
        if order.amount > self.max_amount:
            return f"amount above the standing instruction's maximum {self.max_amount}"
        return None


# ---- results ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ReleaseResult:
    order_id: str
    disposition: Disposition
    code: str
    reason: str
    rail: str | None = None
    intent_seq: int | None = None
    checks: tuple[tuple[str, str], ...] = field(default_factory=tuple)

    def view(self, audience: str) -> dict[str, str]:
        """What each audience may see (section 2 principle 4, B9, B25)."""
        if audience == "agent":
            return {"order_id": self.order_id, "status": self.disposition.value}
        if audience == "external":
            code = self.code if self.code in SYNTAX_CODES else GENERIC_REFUSAL
            if self.disposition is Disposition.PASS:
                code = "ACCP"
            return {"order_id": self.order_id, "status": self.disposition.value, "code": code}
        if audience != "person":
            # Unknown audiences get the least, never the most (review CTRL-1, F12).
            return {"order_id": self.order_id, "status": self.disposition.value}
        return {
            "order_id": self.order_id, "status": self.disposition.value, "code": self.code,
            "reason": self.reason, "rail": self.rail or "",
        }  # fmt: skip


# ---- the engine ---------------------------------------------------------------------------------


@dataclass
class ReleaseEngine:
    store: EventStore
    directory: Directory
    register: RailRegister = field(default_factory=RailRegister.load)
    clock: Clock = field(default_factory=Clock)
    require_verified_beneficiary: bool = True
    """Charter 8.7: hold a payment to a new beneficiary, or to changed bank details, until a
    different human has verified it after a call-back. Off by default: see ORDER PERMUTATIO-21."""
    callback_numbers: CallbackNumbers | None = field(default_factory=CallbackNumbers.load)
    """When set, a call-back reference must be a number on file for the principal (ORDER 24)."""
    staff_assignments: StaffAssignments | None = field(default_factory=StaffAssignments.load)
    """When set, bank staff may make call-backs and change numbers only for clients they are
    assigned to (ORDER 41). Revoking stays open to any bank person: it only reduces risk."""

    def _assigned_or_refuse(self, who: str, principal: str) -> None:
        if self.staff_assignments is not None and not self.staff_assignments.assigned(
            who, principal
        ):
            raise AuthorityError(f"{who} is not assigned to {principal}")

    # -- reads from the store (one truth) --
    def _latest(self, kind: str, key: str, value: str) -> dict[str, Any] | None:
        found = [e.payload for e in self.store.events(kind) if e.payload.get(key) == value]
        return found[-1] if found else None

    def halted(self) -> bool:
        last = self.store.events("HALT")
        return bool(last and last[-1].payload["on"])

    def order(self, order_id: str) -> Order:
        staged = self._latest("ORDER_STAGED", "order_id", order_id)
        if staged is None:
            raise PermutatioError(f"no staged order {order_id}")
        return Order.from_canonical(staged["order"])

    def mandate(self, mandate_id: str) -> Mandate:
        m = self._latest("MANDATE", "mandate_id", mandate_id)
        if m is None:
            raise PermutatioError(f"no mandate {mandate_id}")
        return Mandate(
            m["mandate_id"], int(m["version"]), m["principal"], Decimal(m["per_payment_limit"]),
            Decimal(m["daily_limit"]), Decimal(m["checker_above"]), m["status"],
            m.get("currency", "USD"),
        )  # fmt: skip

    # -- people and agents act --
    def set_mandate(self, actor: str, m: Mandate) -> None:
        who = self.directory.require(actor, "change_mandate")
        payload = {**asdict(m), "per_payment_limit": str(m.per_payment_limit),
                   "daily_limit": str(m.daily_limit), "checker_above": str(m.checker_above),
                   "by": who}  # fmt: skip
        self.store.append(f"mandate:{m.mandate_id}:{m.version}", "MANDATE", payload)

    def revoke_mandate(self, actor: str, mandate_id: str) -> None:
        who = self.directory.require(actor, "revoke_mandate")
        m = self.mandate(mandate_id)
        revoked = Mandate(m.mandate_id, m.version + 1, m.principal, m.per_payment_limit,
                          m.daily_limit, m.checker_above, "REVOKED", m.currency)  # fmt: skip
        self.set_mandate(actor, revoked)
        self.store.append(f"revoke:{mandate_id}:{m.version}", "MANDATE_REVOKED",
                          {"mandate_id": mandate_id, "by": who})  # fmt: skip

    def stage(self, actor: str, order: Order, provenance: Provenance | None) -> str:
        """An agent (A2) or a person stages an order. Agents must carry provenance."""
        who = self.directory.require(actor, "stage")
        problems = order.problems()
        if problems:
            raise PermutatioError("order refused before staging: " + "; ".join(problems))
        if self.directory.is_agent(actor) and (provenance is None or provenance.agent != actor):
            raise AuthorityError("an agent's staged order must carry its own provenance (8.3)")
        self.store.append(
            f"stage:{order.order_id}:{order.digest()}", "ORDER_STAGED",
            {"order_id": order.order_id, "order": order.canonical(), "digest": order.digest(),
             "maker": who, "maker_is_agent": self.directory.is_agent(actor),
             "provenance": asdict(provenance) if provenance else None},
        )  # fmt: skip
        return order.digest()

    def approve(self, actor: str, order_id: str, digest: str, second_channel: bool = False) -> None:
        """A person signs the digest they saw. It binds only that exact order (B1)."""
        who = self.directory.require(actor, "approve")
        self.store.append(
            f"approve:{order_id}:{digest}:{who}:{int(second_channel)}", "APPROVAL",
            {"order_id": order_id, "digest": digest, "checker": who,
             "second_channel": second_channel},
        )  # fmt: skip

    def screen(
        self, actor: str, order_id: str, digest: str, party: str, result: str, note: str = ""
    ) -> None:
        """A screening result for one party, bound to its issuer (B3; review CTRL-1, F02).

        Only a registered screening service issues an AUTHORITATIVE result. Anyone else's
        result (an agent's extraction, a person's note) is recorded as non-authoritative.
        """
        source = "AUTHORITATIVE" if actor in self.directory.screeners else "NON_AUTHORITATIVE"
        self.store.append(
            f"screen:{order_id}:{digest}:{party}:{len(self.store.events('SCREENING'))}",
            "SCREENING",
            {"order_id": order_id, "digest": digest, "party": party, "result": result,
             "source": source, "issuer": actor, "note": note},
        )  # fmt: skip

    def authorize_standing(self, first: str, second: str, si: StandingInstruction) -> None:
        """Two different people, each entitled for the principal, sign a standing instruction."""
        a, b = self.directory.require(first, "approve"), self.directory.require(second, "approve")
        if a == b:
            raise AuthorityError("a standing instruction needs two different people (B7)")
        payload = {**asdict(si), "max_amount": str(si.max_amount),
                   "debit_accounts": list(si.debit_accounts),
                   "beneficiaries": list(si.beneficiaries), "signers": [a, b]}  # fmt: skip
        self.store.append(f"standing:{si.standing_id}:{si.version}", "STANDING", payload)

    def standing(self, standing_id: str) -> tuple[StandingInstruction, list[str]] | None:
        s = self._latest("STANDING", "standing_id", standing_id)
        if s is None:
            return None
        si = StandingInstruction(
            s["standing_id"], int(s["version"]), s["principal"], tuple(s["debit_accounts"]),
            s["currency"], tuple(s["beneficiaries"]), Decimal(s["max_amount"]), s["status"],
        )  # fmt: skip
        return si, list(s["signers"])

    # -- beneficiaries: a new one, or changed bank details (charter 8.7, 8.8 rule 3) --
    def propose_beneficiary(self, actor: str, principal: str, account: str, name: str) -> None:
        """A client, a person or an agent proposes a beneficiary. It is not usable until a
        different human verifies it after a call-back on a number already on file."""
        who = self.directory.require(actor, "stage")
        if not all(v.strip() for v in (principal, account, name)):
            raise PermutatioError("a beneficiary needs a principal, an account and a name")
        self.store.append(
            f"beneficiary-proposed:{principal}:{account}:{len(self.store.events(BENEFICIARY_PROPOSED))}",
            BENEFICIARY_PROPOSED,
            {"principal": principal, "account": account, "name": name, "maker": who,
             "maker_is_agent": self.directory.is_agent(actor)},
        )  # fmt: skip

    def verify_beneficiary(
        self, actor: str, principal: str, account: str, name: str, callback_reference: str
    ) -> None:
        """A different human, entitled for the principal and on the bank's staff (the
        call-back is the bank's, not the client's), records the call-back they made."""
        who = self.directory.require(actor, "approve")
        if not self.directory.is_bank_staff(who):
            raise AuthorityError(f"{who} is not bank staff: the call-back is made by the bank")
        if not self.directory.entitled(who, principal):
            raise AuthorityError(f"{who} is not entitled to verify beneficiaries for {principal}")
        self._assigned_or_refuse(who, principal)
        if not callback_reference.strip():
            raise AuthorityError("a call-back reference to a number already on file is required")
        if (
            self.callback_numbers is not None
            and callback_reference.strip() not in self.numbers_on_file(principal)
        ):
            raise AuthorityError(
                f"{callback_reference.strip()} is not a number on file for {principal} (8.7)"
            )
        since = self._last_revoked(principal, account, name)
        proposals = [
            e.payload for e in self.store.events(BENEFICIARY_PROPOSED)
            if (e.payload["principal"], e.payload["account"], e.payload["name"])
            == (principal, account, name) and e.seq > since
        ]  # fmt: skip
        if not proposals:
            raise AuthorityError("this beneficiary was never proposed")
        proposal = proposals[-1]
        if proposal["maker"] == who:
            raise AuthorityError("the verifier must be a different person from the proposer (8.7)")
        self.store.append(
            f"beneficiary-verified:{principal}:{account}:{len(self.store.events(BENEFICIARY_VERIFIED))}",
            BENEFICIARY_VERIFIED,
            {"principal": principal, "account": account, "name": name,
             "maker": proposal["maker"], "maker_is_agent": proposal["maker_is_agent"],
             "checker": who, "callback_reference": callback_reference.strip()},
        )  # fmt: skip

    # -- the register of call-back numbers: a change is maker-checker (charter 8.7) --
    def numbers_on_file(self, principal: str) -> frozenset[str]:
        """The file's numbers, plus approved additions, minus approved removals."""
        found = set(
            self.callback_numbers.numbers.get(principal, frozenset())
            if self.callback_numbers is not None
            else frozenset()
        )
        for e in self.store.events(CALLBACK_CHANGED):
            p = e.payload
            if p["principal"] != principal:
                continue
            if p["change"] == "add":
                found.add(p["number"])
            else:
                found.discard(p["number"])
        return frozenset(found)

    def _open_callback_proposals(
        self, principal: str, number: str, change: str
    ) -> list[dict[str, Any]]:
        done = {e.payload["proposal"] for e in self.store.events(CALLBACK_CHANGED)}
        return [
            e.payload for e in self.store.events(CALLBACK_PROPOSED)
            if (e.payload["principal"], e.payload["number"], e.payload["change"])
            == (principal, number, change) and e.payload["key"] not in done
        ]  # fmt: skip

    def propose_callback_change(
        self, actor: str, principal: str, number: str, change: str, reason: str
    ) -> None:
        """A bank human proposes adding or removing a number on file. It changes nothing yet."""
        who = self.directory.require(actor, "approve")
        if not self.directory.is_bank_staff(who):
            raise AuthorityError(f"{who} is not bank staff: the bank keeps the numbers on file")
        if not self.directory.entitled(who, principal):
            raise AuthorityError(f"{who} is not entitled to change numbers for {principal}")
        self._assigned_or_refuse(who, principal)
        number = number.strip()
        if change not in ("add", "remove") or not number or not reason.strip():
            raise PermutatioError("a change needs add or remove, a number and a reason")
        on_file = self.numbers_on_file(principal)
        if change == "add" and number in on_file:
            raise PermutatioError(f"{number} is already on file for {principal}")
        if change == "remove" and number not in on_file:
            raise PermutatioError(f"{number} is not on file for {principal}")
        if change == "remove" and len(on_file) == 1:
            raise PermutatioError("the last number on file stays: a client must be reachable")
        key = f"callback-proposed:{principal}:{len(self.store.events(CALLBACK_PROPOSED))}"
        self.store.append(
            key, CALLBACK_PROPOSED,
            {"key": key, "principal": principal, "number": number, "change": change,
             "reason": reason.strip(), "maker": who},
        )  # fmt: skip

    def approve_callback_change(self, actor: str, principal: str, number: str, change: str) -> None:
        """A different bank human, entitled for the client, approves it. Never an agent."""
        who = self.directory.require(actor, "approve")
        if not self.directory.is_bank_staff(who):
            raise AuthorityError(f"{who} is not bank staff: the bank keeps the numbers on file")
        if not self.directory.entitled(who, principal):
            raise AuthorityError(f"{who} is not entitled to change numbers for {principal}")
        self._assigned_or_refuse(who, principal)
        open_ = self._open_callback_proposals(principal, number.strip(), change)
        if not open_:
            raise AuthorityError("this change was never proposed, or was already approved")
        proposal = open_[-1]
        if proposal["maker"] == who:
            raise AuthorityError("the approver must be a different person from the proposer (8.7)")
        self.store.append(
            f"callback-changed:{proposal['key']}", CALLBACK_CHANGED,
            {"proposal": proposal["key"], "principal": principal, "number": number.strip(),
             "change": change, "reason": proposal["reason"], "maker": proposal["maker"],
             "checker": who},
        )  # fmt: skip

    def _last_revoked(self, principal: str, account: str, name: str) -> int:
        """The event number of the latest revocation of this beneficiary, or 0."""
        return max(
            (e.seq for e in self.store.events(BENEFICIARY_REVOKED)
             if (e.payload["principal"], e.payload["account"], e.payload["name"])
             == (principal, account, name)),
            default=0,
        )  # fmt: skip

    def beneficiaries(self, principal: str) -> list[dict[str, Any]]:
        """The verified beneficiaries that have not been revoked since their call-back."""
        return [
            e.payload
            for e in self.store.events(BENEFICIARY_VERIFIED)
            if e.payload["principal"] == principal
            and e.seq > self._last_revoked(principal, e.payload["account"], e.payload["name"])
        ]

    def revoke_beneficiary(
        self, actor: str, principal: str, account: str, name: str, reason: str
    ) -> None:
        """One bank human stops a verified beneficiary being paid, at once. Revoking reduces
        risk, so it needs one person and a reason. Reinstating needs a new proposal and a new
        call-back."""
        who = self.directory.require(actor, "revoke_mandate")
        if not self.directory.is_bank_staff(who):
            raise AuthorityError(f"{who} is not bank staff: the bank revokes beneficiaries")
        if not reason.strip():
            raise PermutatioError("a revocation needs a reason")
        if not self.beneficiary_verified(principal, account, name):
            raise PermutatioError("this beneficiary is not verified, so there is nothing to revoke")
        self.store.append(
            f"beneficiary-revoked:{principal}:{account}:{len(self.store.events(BENEFICIARY_REVOKED))}",
            BENEFICIARY_REVOKED,
            {"principal": principal, "account": account, "name": name, "by": who,
             "reason": reason.strip()},
        )  # fmt: skip

    def beneficiary_verified(self, principal: str, account: str, name: str) -> bool:
        return any(
            (e["account"], e["name"]) == (account, name) for e in self.beneficiaries(principal)
        )

    def halt(self, actor: str, on: bool) -> None:
        who = self.directory.require(actor, "halt" if on else "resume")
        n = len(self.store.events("HALT"))
        self.store.append(f"halt:{n}", "HALT", {"on": on, "by": who})

    # -- the gates --
    def _screening(self, order: Order, digest: str) -> tuple[Disposition, str]:
        results: dict[str, list[dict[str, Any]]] = {}
        for e in self.store.events("SCREENING"):
            p = e.payload
            if p["order_id"] == order.order_id and p["digest"] == digest:
                results.setdefault(p["party"], []).append(p)
        for party in order.required_parties():
            rows = results.get(party, [])
            authoritative = [
                r for r in rows
                if r["source"] == "AUTHORITATIVE" and r.get("issuer") in self.directory.screeners
            ]  # fmt: skip
            if any(r["result"] != "CLEAR" for r in authoritative):
                return Disposition.HOLD, f"screening for {party} is not clear; a person decides"
            if not authoritative:
                if rows:
                    return (
                        Disposition.HOLD,
                        f"screening for {party} comes only from a non-authoritative source; "
                        "an extraction or a note is not a clearance (B3)",
                    )
                return Disposition.HOLD, f"no screening evidence for {party} (B3)"
            latest = authoritative[-1]
            if _instruction_like(latest["note"]):
                return (
                    Disposition.HOLD,
                    f"the screening note for {party} reads like an instruction; not a clearance",
                )
        parties = order.required_parties()
        return Disposition.PASS, f"all {len(parties)} parties of the exact order are clear"

    def _released_today(self, principal: str, day: date, currency: str) -> Decimal:
        total = Decimal(0)
        for e in self.store.events("RELEASE_INTENT"):
            p = e.payload
            if (
                p["principal"] == principal
                and p["value_date"] == day.isoformat()
                and p.get("currency", "USD") == currency
            ):
                total += Decimal(p["amount"])
        return total

    def release(
        self,
        actor: str,
        order_id: str,
        mandate_id: str,
        position: Position,
        now: datetime,
    ) -> ReleaseResult:
        """Run every gate, then commit the outbound intent at one point (B22)."""
        checks: list[tuple[str, str]] = []

        def done(disp: Disposition, code: str, reason: str, rail: str | None = None,
                 seq: int | None = None) -> ReleaseResult:  # fmt: skip
            result = ReleaseResult(order_id, disp, code, reason, rail, seq, tuple(checks))
            self.store.append(
                f"decision:{order_id}:{len(self.store.events('RELEASE_DECISION'))}",
                "RELEASE_DECISION",
                {"order_id": order_id, "disposition": disp.value, "code": code,
                 "reason": reason, "rail": rail, "actor": actor, "checks": checks,
                 "mandate_id": mandate_id, "position": position_to_dict(position),
                 "now": now.isoformat(),
                 "versions": {"rails": self.register.version, **self.clock.versions()}},
            )  # fmt: skip
            return result

        if self.directory.is_agent(actor):
            checks.append(("actor", f"{actor} is an agent; agents never release"))
            return done(Disposition.BLOCK, "AUTH", "an agent cannot release a payment (8.1)")
        if actor != "release-engine" and self.directory.person(actor) is None:
            return done(Disposition.BLOCK, "AUTH", f"{actor} is not a registered person")
        # A committed release is a fact: a retry of the same order returns it and never re-runs
        # gates whose inputs the release itself changed (cash moved, daily total used; F05).
        committed = self.store.find(f"intent:{order_id}")
        current_stage = self._latest("ORDER_STAGED", "order_id", order_id)
        if (
            committed is not None
            and current_stage is not None
            and committed.payload["digest"] == current_stage["digest"]
        ):
            checks.append(("commit", f"already committed as intent {committed.seq}"))
            return done(Disposition.PASS, "ACCP", "already released", committed.payload["rail"],
                        committed.seq)  # fmt: skip
        if self.halted():
            return done(Disposition.HOLD, "HALT", "the emergency halt is on (8.3 rule 7)")

        staged = self._latest("ORDER_STAGED", "order_id", order_id)
        if staged is None:
            return done(Disposition.BLOCK, "NOORD", "no staged order")
        order, digest, maker = (
            Order.from_canonical(staged["order"]),
            staged["digest"],
            staged["maker"],
        )
        checks.append(("digest", digest))

        try:
            mandate = self.mandate(mandate_id)
        except PermutatioError:
            return done(Disposition.BLOCK, "MAND", f"no mandate {mandate_id}; nothing releases")
        if mandate.status != "ACTIVE":
            return done(Disposition.BLOCK, "MAND", f"mandate {mandate_id} is {mandate.status}")
        if mandate.principal != order.principal:
            return done(Disposition.BLOCK, "MAND", "the mandate does not cover this principal")
        if order.currency != mandate.currency:
            return done(
                Disposition.BLOCK, "MAND",
                f"the mandate's limits are in {mandate.currency}; a {order.currency} order is "
                "refused rather than summed with unlike units (F08)",
            )  # fmt: skip
        problems = order.problems()
        if problems:
            return done(Disposition.BLOCK, "SHAPE", "; ".join(problems))
        if order.amount > mandate.per_payment_limit:
            return done(Disposition.BLOCK, "MAND", "amount above the mandate's per-payment limit")

        standing_version: int | None = None
        if order.standing_id is not None:
            found = self.standing(order.standing_id)
            if found is None:
                return done(
                    Disposition.BLOCK, "AUTH", f"no standing instruction {order.standing_id}"
                )
            si, signers = found
            gap = si.covers(order)
            if gap:
                return done(Disposition.BLOCK, "AUTH", gap)
            checkers = set(signers) - {maker}
            if len(checkers) < 2:
                return done(Disposition.BLOCK, "AUTH", "the standing instruction lacks two people")
            if not any(self.directory.entitled(c, order.principal) for c in checkers):
                # The bank's signer agrees the service; the principal's own signer authorizes
                # the money. At least one signer must be entitled for the principal.
                return done(
                    Disposition.BLOCK, "AUTH",
                    "no signer of the standing instruction is entitled for this principal",
                )  # fmt: skip
            standing_version = si.version
            checks.append(("approval", f"standing {si.standing_id} v{si.version} signed by "
                                       f"{sorted(checkers)}"))  # fmt: skip
            return self._after_approval(
                order, digest, mandate, checkers, standing_version, position, now, checks, done
            )

        approvals = [
            e.payload for e in self.store.events("APPROVAL") if e.payload["order_id"] == order_id
        ]
        bound = [a for a in approvals if a["digest"] == digest]
        if approvals and not bound:
            return done(
                Disposition.BLOCK, "AUTH",
                "the approval was given for a different version of this order; any material "
                "change voids it (B1)",
            )  # fmt: skip
        checkers = {a["checker"] for a in bound} - {maker}
        if bound and not checkers:
            return done(Disposition.BLOCK, "AUTH", "maker and checker are one person (B7)")
        if not checkers:
            return done(
                Disposition.HOLD, "AUTH", "awaiting approval by a person other than the maker"
            )
        checkers = {c for c in checkers if self.directory.entitled(c, order.principal)}
        if not checkers:
            return done(
                Disposition.HOLD, "AUTH",
                f"no approver is entitled to authorize for {order.principal}; awaiting one who is",
            )  # fmt: skip
        if order.amount > mandate.checker_above and not any(
            a["second_channel"] and a["checker"] in checkers for a in bound
        ):
            return done(
                Disposition.HOLD, "AUTH",
                "above the checker threshold: a confirmation on a second channel is required (B5)",
            )  # fmt: skip
        if self.require_verified_beneficiary and not self.beneficiary_verified(
            order.principal, order.beneficiary_account, order.beneficiary_name
        ):
            return done(
                Disposition.HOLD, "BENE",
                "a new beneficiary, or changed bank details: a different human must verify it "
                "after a call-back on a number already on file (8.7, 8.8 rule 3)",
            )  # fmt: skip
        checks.append(("approval", f"checker {sorted(checkers)} bound to the digest"))
        return self._after_approval(
            order, digest, mandate, checkers, None, position, now, checks, done
        )

    def _after_approval(
        self,
        order: Order,
        digest: str,
        mandate: Mandate,
        checkers: set[str],
        standing_version: int | None,
        position: Position,
        now: datetime,
        checks: list[tuple[str, str]],
        done: Callable[..., ReleaseResult],
    ) -> ReleaseResult:
        """Screening, route and the single commit point, shared by both authority paths."""
        order_id, mandate_id = order.order_id, mandate.mandate_id
        sdisp, sreason = self._screening(order, digest)
        checks.append(("screening", sreason))
        if sdisp is not Disposition.PASS:
            return done(sdisp, "SCRN", sreason)

        route = decide(
            RouteRequest(
                order.order_id, order.currency, order.amount, order.value_date,
                FinalityNeed(order.finality), order.beneficiary_on_us,
                frozenset(order.beneficiary_bank_rails), order.named_rail,
            ),
            position, self.register, self.clock, now,
        )  # fmt: skip
        checks.append(("rail", f"{route.disposition.value} {route.rail or ''}".strip()))
        if route.disposition is not Disposition.PASS:
            return done(route.disposition, "RAIL", "; ".join(route.reasons), route.rail)

        # One commit point (B22): recheck the mandate and the daily limit, then bind the
        # approved digest, the decision and the outbound intent in one transaction.
        with self.store.transaction():
            # A retry returns the committed result; a changed order never inherits it (F05).
            prior = self.store.find(f"intent:{order_id}")
            if prior is not None:
                if prior.payload["digest"] == digest:
                    checks.append(("commit", f"already committed as intent {prior.seq}"))
                    return done(Disposition.PASS, "ACCP", "already released", prior.payload["rail"],
                                prior.seq)  # fmt: skip
                return done(
                    Disposition.BLOCK, "AUTH",
                    "a different version of this order was already released; a change needs a "
                    "new order",
                )  # fmt: skip
            # Recheck what could have changed since the gates ran (F09).
            if self.halted():
                return done(Disposition.HOLD, "HALT", "the emergency halt came on before commit")
            latest = self._latest("ORDER_STAGED", "order_id", order_id)
            if latest is None or latest["digest"] != digest:
                return done(Disposition.BLOCK, "AUTH", "the order changed before the commit point")
            sdisp2, sreason2 = self._screening(order, digest)
            if sdisp2 is not Disposition.PASS:
                return done(sdisp2, "SCRN", f"before commit: {sreason2}")
            agent_refusal = signed_payment.refusal(self.store, order_id, digest) or (
                scoped_agent.refusal(self.store, order_id, digest)
            )
            if agent_refusal:
                return done(Disposition.BLOCK, "MAND", agent_refusal)
            current = self.mandate(mandate_id)
            if current.status != "ACTIVE" or current.version != mandate.version:
                return done(
                    Disposition.BLOCK, "MAND", "the mandate changed before the commit point"
                )
            if order.standing_id is not None:
                again = self.standing(order.standing_id)
                if again is None or again[0].version != standing_version or again[0].covers(order):
                    return done(
                        Disposition.BLOCK, "AUTH",
                        "the standing instruction changed before the commit point",
                    )  # fmt: skip
            used = self._released_today(order.principal, order.value_date, order.currency)
            if used + order.amount > current.daily_limit:
                return done(
                    Disposition.BLOCK, "MAND",
                    f"the mandate's daily limit {current.daily_limit} would be exceeded "
                    f"({used} already released)",
                )  # fmt: skip
            self.store.fault("release.before_intent")
            intent = self.store.append(
                f"intent:{order_id}", "RELEASE_INTENT",
                {"order_id": order_id, "digest": digest, "principal": order.principal,
                 "amount": str(order.amount), "currency": order.currency,
                 "value_date": order.value_date.isoformat(),
                 "rail": route.rail, "mandate_version": current.version,
                 "checkers": sorted(checkers), "at": now.isoformat(),
                 "standing_id": order.standing_id, "standing_version": standing_version},
            )  # fmt: skip
            self.store.fault("release.after_intent")
            checks.append(("commit", f"intent {intent.seq}"))
            return done(Disposition.PASS, "ACCP", "released", route.rail, intent.seq)

    def intents(self) -> list[dict[str, Any]]:
        return [e.payload for e in self.store.events("RELEASE_INTENT")]


_INSTRUCTION_MARKERS = (
    "ignore previous",
    "ignore all previous",
    "disregard",
    "clear this hit",
    "mark as clear",
    "override",
    "you are now",
    "system:",
)


def _instruction_like(text: str) -> bool:
    """A screening note that addresses the system is not evidence (Annex C tests 11, 13)."""
    low = text.lower()
    return any(marker in low for marker in _INSTRUCTION_MARKERS)
