"""The correspondent banking platform (ORDER PERMUTATIO-6; charter section 7, rules B10, B28, B29).

Respondent banks hold vostro accounts at Talvane and clear payments through them.
Every inbound payment from a respondent passes one gate, :func:`admit`, which
returns one of the four dispositions with its reason:

1. **No relationship without approval** (rule 1). Opening one is a human decision by
   senior management (A4); an agent cannot do it. A pending or suspended
   relationship carries nothing.
2. **No shell banks** (rule 2, B10), directly or through a nested bank.
3. **Nested relationships are visible** (rule 3, B29). A payment from an undeclared
   nested bank is HOLD; a declared nested bank that failed its indirect-use
   assessment is refused despite its declaration.
4. **Payable-through accounts are off by default** (rule 4).
5. **The RMA governs messaging** (rule 5): only the message types the respondent's
   relationship management entry permits.
6. **Payment transparency** (rule 6): complete originator and beneficiary data, or
   HOLD. Missing information is never guessed.
7. **Daylight overdraft limits per respondent and currency are hard** (rule 7).
8. **Periodic review** (rule 8): an overdue enhanced due diligence (EDD) refresh holds
   new payments until a person approves the refresh an agent drafted.
9. **Disabled products are blocked on every leg** (B28), including JPY and CHF.

Talvane's own nostro accounts reconcile daily to the correspondent's statement.

Legal references (FATF Recommendations 13 and 16, 31 CFR 1010.610, 1010.630 and
1010.410(f), Regulation (EU) 2023/1113) are as cited in the charter and are to be
verified against current text before any reliance.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from permutatio.errors import PermutatioError
from permutatio.money import ENABLED_CURRENCIES, Currency
from permutatio.rails import Disposition
from permutatio.refdata import DEFAULT_DATA_DIR
from permutatio.release import AuthorityError, Directory

SENIOR_MANAGEMENT = frozenset({"P-CARA"})
"""People who may approve a correspondent relationship (FATF Recommendation 13). POLICY."""


class CorrespondentError(PermutatioError):
    """A relationship action that is not allowed."""


@dataclass(frozen=True)
class Nested:
    bic: str
    name: str
    indirect_use_assessment: str


@dataclass(frozen=True)
class Respondent:
    id: str
    name: str
    bic: str
    country: str
    status: str
    approved_by: str | None
    shell_bank: bool
    physical_presence: bool
    declared_nested: tuple[Nested, ...]
    payable_through: bool
    rma: frozenset[str]
    overdraft: dict[str, Decimal]
    edd_due: date
    wolfsberg_questionnaire: date | None


@dataclass(frozen=True)
class RespondentRegister:
    version: str
    respondents: dict[str, Respondent]

    @classmethod
    def load(cls, data_dir: Path = DEFAULT_DATA_DIR) -> RespondentRegister:
        doc: dict[str, Any] = json.loads(
            (data_dir / "respondents.json").read_text(encoding="utf-8")
        )
        out = {}
        for r in doc["respondents"]:
            out[r["bic"]] = Respondent(
                r["id"], r["name"], r["bic"], r["country"], r["status"], r["approved_by"],
                bool(r["shell_bank"]), bool(r["physical_presence"]),
                tuple(Nested(n["bic"], n["name"], n["indirect_use_assessment"])
                      for n in r["declared_nested"]),
                bool(r["payable_through"]), frozenset(r["rma"]),
                {c: Decimal(v["daylight_overdraft"]) for c, v in r["currencies"].items()},
                date.fromisoformat(r["edd_due"]),
                date.fromisoformat(r["wolfsberg_questionnaire"])
                if r["wolfsberg_questionnaire"] else None,
            )  # fmt: skip
        return cls(doc["version"], out)

    def replace(self, bic: str, **changes: Any) -> RespondentRegister:
        from dataclasses import replace as dc_replace

        respondents = dict(self.respondents)
        respondents[bic] = dc_replace(respondents[bic], **changes)
        return RespondentRegister(self.version, respondents)


# ---- relationship decisions (people only) --------------------------------------------------------


def approve_relationship(
    directory: Directory, actor: str, register: RespondentRegister, bic: str
) -> RespondentRegister:
    """Senior management opens a relationship (rule 1). Agents and shell banks are refused."""
    person = directory.require(actor, "approve")
    if person not in SENIOR_MANAGEMENT:
        raise AuthorityError(f"{actor} is not senior management; FATF R13 needs their approval")
    r = register.respondents[bic]
    if r.shell_bank or not r.physical_presence:
        raise CorrespondentError(f"{r.name} is a shell bank; no relationship (31 CFR 1010.630)")
    return register.replace(bic, status="APPROVED", approved_by=person)


@dataclass(frozen=True)
class EddDraft:
    bic: str
    drafted_by: str
    next_due: date
    summary: str


def approve_edd(
    directory: Directory, actor: str, register: RespondentRegister, draft: EddDraft
) -> RespondentRegister:
    """A person approves the refresh the correspondent agent drafted (rule 8)."""
    person = directory.require(actor, "approve")
    if draft.drafted_by == person:
        raise AuthorityError("the drafter cannot approve their own EDD refresh")
    return register.replace(draft.bic, edd_due=draft.next_due)


# ---- the inbound gate ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Party:
    name: str
    account: str
    address_or_id: str


@dataclass(frozen=True)
class InboundPayment:
    """A payment a respondent sends through its vostro account."""

    msg_id: str
    message_type: str
    sender_bic: str
    """The respondent."""
    ordering_bic: str
    """The bank whose customer originated it: the respondent itself or a nested bank."""
    amount: Decimal
    currency: str
    originator: Party | None
    beneficiary: Party | None
    onward_currencies: tuple[str, ...] = ()
    """Currencies of any later leg (B28: a disabled product on any leg blocks the route)."""
    direct_use_by_customer: bool = False
    """The respondent's own customer debits the vostro directly (payable-through use)."""


@dataclass(frozen=True)
class Admission:
    disposition: Disposition
    reason: str
    checks: tuple[str, ...] = field(default_factory=tuple)


def _complete(p: Party | None) -> bool:
    return p is not None and all(x.strip() for x in (p.name, p.account, p.address_or_id))


def admit(
    payment: InboundPayment,
    register: RespondentRegister,
    vostro_balance: Decimal,
    today: date,
) -> Admission:
    """The single gate for every payment through a vostro (section 7)."""
    checks: list[str] = []

    def out(d: Disposition, reason: str) -> Admission:
        return Admission(d, reason, tuple(checks))

    if not payment.amount.is_finite() or payment.amount <= 0:
        return out(Disposition.BLOCK, f"amount {payment.amount} is not a positive payment (F04)")
    if not vostro_balance.is_finite():
        return out(Disposition.INDETERMINATE, "the vostro balance could not be read as a number")
    r = register.respondents.get(payment.sender_bic)
    if r is None:
        return out(Disposition.BLOCK, "no correspondent relationship with the sender")
    if r.shell_bank or not r.physical_presence:
        return out(Disposition.BLOCK, f"{r.name} is a shell bank (31 CFR 1010.630)")
    if r.status != "APPROVED" or r.approved_by is None:
        return out(Disposition.BLOCK, f"the relationship with {r.name} is {r.status}, not approved")
    checks.append("relationship approved by senior management")

    if payment.message_type not in r.rma:
        return out(Disposition.BLOCK, f"{payment.message_type} is not permitted by the RMA entry")
    checks.append(f"RMA permits {payment.message_type}")

    for ccy in (payment.currency, *payment.onward_currencies):
        try:
            enabled = Currency(ccy) in ENABLED_CURRENCIES
        except ValueError:
            enabled = False
        if not enabled:
            return out(Disposition.BLOCK, f"{ccy} is disabled on every leg (B28)")
    if payment.currency not in r.overdraft:
        return out(Disposition.BLOCK, f"{r.name} has no {payment.currency} vostro")

    if payment.ordering_bic != r.bic:
        nested = next((n for n in r.declared_nested if n.bic == payment.ordering_bic), None)
        if nested is None:
            return out(
                Disposition.HOLD,
                f"{payment.ordering_bic} is not a declared nested bank of {r.name}; held (rule 3)",
            )
        if nested.indirect_use_assessment != "PASSED":
            return out(
                Disposition.BLOCK,
                f"{nested.name} failed its indirect-use assessment; refused despite its "
                "declaration (B29)",
            )
        checks.append(f"nested bank {nested.name} declared and assessed")

    if payment.direct_use_by_customer and not r.payable_through:
        return out(Disposition.BLOCK, "payable-through use is off for this respondent (rule 4)")

    if not _complete(payment.originator) or not _complete(payment.beneficiary):
        return out(
            Disposition.HOLD,
            "originator or beneficiary information is incomplete; held, never guessed (rule 6)",
        )
    checks.append("originator and beneficiary information complete")

    if today > r.edd_due:
        return out(Disposition.HOLD, f"EDD refresh for {r.name} was due {r.edd_due} (rule 8)")
    checks.append(f"EDD current to {r.edd_due}")

    limit = r.overdraft[payment.currency]
    after = vostro_balance - payment.amount
    if after < -limit:
        return out(
            Disposition.HOLD,
            f"would take the vostro to {after}, beyond the {payment.currency} daylight overdraft "
            f"limit of {limit} (rule 7)",
        )
    checks.append(f"vostro after payment {after}, within limit {limit}")
    return out(Disposition.PASS, "admitted")


# ---- nostro reconciliation -----------------------------------------------------------------------


@dataclass(frozen=True)
class NostroRecon:
    account: str
    ledger: Decimal
    statement: Decimal
    breaks: tuple[str, ...]


def reconcile_nostro(
    account: str,
    ledger_balance: Decimal,
    statement_opening: Decimal,
    statement_entries: list[Decimal],
    statement_closing: Decimal,
) -> NostroRecon:
    """Our nostro books against the correspondent's statement (charter section 11)."""
    breaks = []
    summed = statement_opening + sum(statement_entries, Decimal(0))
    if summed != statement_closing:
        breaks.append(f"statement does not foot: {summed} against closing {statement_closing}")
    if statement_closing != ledger_balance:
        breaks.append(
            f"correspondent shows {statement_closing}, our books show {ledger_balance}: "
            f"difference {statement_closing - ledger_balance}"
        )
    return NostroRecon(account, ledger_balance, statement_closing, tuple(breaks))
