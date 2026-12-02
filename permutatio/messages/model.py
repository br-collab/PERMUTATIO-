"""ISO 20022 messages as typed, immutable objects, rendered to and parsed from XML.

ORDER PERMUTATIO-1, WP1, WP2 and WP7. Each message is a frozen dataclass that
validates itself on creation and fails closed: unstructured addresses, amounts with
too many decimals, text that would be truncated and banks that are not test banks
are refused, never repaired.

Each class declares its XML layout once, as a list of fields (attribute, path,
codec). The same list drives rendering and parsing, so the two cannot drift.
Paths follow the ISO 20022 element names for the pinned versions in ``VERSIONS``.
Every message type validates against its official schema file in
``schemas/iso20022`` (decision M1, closed 2 Dec 2026). The pins are still to be
confirmed against the CBPR+ and Fedwire usage guidelines (decision M2).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET  # nosec B405
from dataclasses import dataclass, fields
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar

from permutatio import SIMULATOR_MARKER
from permutatio.errors import PermutatioError
from permutatio.money import MINOR_UNITS, Currency

VERSIONS: dict[str, str] = {
    "pain.001": "pain.001.001.13",
    "pain.002": "pain.002.001.10",
    "pacs.008": "pacs.008.001.14",
    "pacs.002": "pacs.002.001.16",
    "pacs.004": "pacs.004.001.15",
    "camt.056": "camt.056.001.12",
    "camt.029": "camt.029.001.14",
    "camt.054": "camt.054.001.14",
    "camt.053": "camt.053.001.14",
}
"""Pinned message versions, each matching an official schema file held in
``schemas/iso20022`` (decision M1). pain.002 is pinned but not yet built. Confirmation
against the CBPR+ and Fedwire usage guidelines remains open (decision M2)."""

HEAD_NS = "urn:iso:std:iso:20022:tech:xsd:head.001.001.04"

MAX_NAME = 140
MAX_REMITTANCE = 140
"""Unstructured remittance information is at most 140 characters in these versions."""

_TEXT = re.compile(r"^[A-Za-z0-9 /\-?:().,'+]*$")
"""A conservative Latin character set; anything else is refused, never transliterated."""

_UETR = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
_BIC = re.compile(r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$")


# ---- errors ---------------------------------------------------------------------
class MessageError(PermutatioError):
    """A message that must not be built, sent or applied."""


class UnstructuredAddress(MessageError):
    pass


class InvalidAmount(MessageError):
    pass


class WouldTruncate(MessageError):
    pass


class InvalidText(MessageError):
    pass


class NotATestBic(MessageError):
    pass


class NotASimIdentifier(MessageError):
    pass


# ---- value objects ---------------------------------------------------------------
@dataclass(frozen=True)
class Bic:
    """A Business Identifier Code. The simulator accepts test BICs only.

    In a BIC the second character of the location code (position 8) is ``0`` for a
    test BIC. Any other BIC could be a live bank, so it is refused.
    """

    code: str

    def __post_init__(self) -> None:
        if not _BIC.match(self.code):
            raise NotATestBic(f"{self.code!r} is not a well-formed BIC")
        if self.code[7] != "0":
            raise NotATestBic(f"{self.code} is not a test BIC (location code must end in 0)")

    @property
    def is_test(self) -> bool:
        return self.code[7] == "0"


@dataclass(frozen=True)
class PostalAddress:
    """Structured postal address only (decision M5). There is no free-text line."""

    street: str
    building: str
    post_code: str
    town: str
    country: str

    def __post_init__(self) -> None:
        for name in ("street", "town", "country"):
            if not getattr(self, name):
                raise UnstructuredAddress(f"structured address needs {name}")
        if not re.match(r"^[A-Z]{2}$", self.country):
            raise UnstructuredAddress(f"country {self.country!r} must be a two-letter code")
        for f in fields(self):
            _check_text(getattr(self, f.name), 70, f"address {f.name}")


@dataclass(frozen=True)
class Party:
    name: str
    address: PostalAddress
    account: str

    def __post_init__(self) -> None:
        _check_text(self.name, MAX_NAME, "party name")
        if not self.account.startswith("SIM-"):
            raise NotASimIdentifier(f"account {self.account!r} must be a SIM- identifier (M3)")


def _check_text(value: str, limit: int, what: str) -> None:
    if len(value) > limit:
        raise WouldTruncate(f"{what} is {len(value)} characters; the field holds {limit}")
    if not _TEXT.match(value):
        raise InvalidText(f"{what} has characters outside the permitted set")


def check_amount(amount: Decimal, currency: Currency) -> None:
    if not isinstance(amount, Decimal) or not amount.is_finite() or amount <= 0:
        raise InvalidAmount(f"{amount!r} is not a positive decimal amount")
    exponent = amount.as_tuple().exponent
    assert isinstance(exponent, int)
    if -exponent > MINOR_UNITS[currency]:
        raise InvalidAmount(
            f"{amount} has more decimals than {currency} allows; it is refused, not rounded"
        )


def _check_sim_id(value: str, what: str) -> None:
    if not value.startswith("SIM"):
        raise NotASimIdentifier(f"{what} {value!r} must start with SIM")
    _check_text(value, 35, what)


# ---- XML codecs ------------------------------------------------------------------
_ADDRESS_PARTS = (
    ("street", "StrtNm"),
    ("building", "BldgNb"),
    ("post_code", "PstCd"),
    ("town", "TwnNm"),
    ("country", "Ctry"),
)


def _child(parent: ET.Element, path: str) -> ET.Element:
    node = parent
    for tag in path.split("/"):
        found = node.find(tag)
        node = found if found is not None else ET.SubElement(node, tag)
    return node


def _text(parent: ET.Element, path: str) -> str | None:
    node = parent.find(path)
    return None if node is None else (node.text or "")


def _required(parent: ET.Element, path: str) -> str:
    value = _text(parent, path)
    if value is None:
        raise MessageError(f"missing element {path}")
    return value


@dataclass(frozen=True)
class Field:
    attr: str
    path: str
    codec: str = "str"
    """str, int, decimal, date, datetime, bic, party:<account path>, amount:<currency attr>.

    Header codecs read the message's own identity and are not parsed back from the body:
    ``msg_id``, ``created``, ``sender``, ``receiver`` and ``name`` (a party's name).
    ``balances`` renders a statement's opening and closing balances (camt.053)."""


_IDENTITY: dict[str, Any] = {
    "msg_id": lambda msg: msg.msg_id,
    "created": lambda msg: msg.created.isoformat(),
    "sender": lambda msg: msg.sender.code,
    "receiver": lambda msg: msg.receiver.code,
}


def _assignment(prefix: str = "Assgnmt") -> tuple[Field, ...]:
    """The case assignment block of an investigation message (camt.056, camt.029)."""
    return (
        Field("", f"{prefix}/Id", "msg_id"),
        Field("", f"{prefix}/Assgnr/Agt/FinInstnId/BICFI", "sender"),
        Field("", f"{prefix}/Assgne/Agt/FinInstnId/BICFI", "receiver"),
        Field("", f"{prefix}/CreDtTm", "created"),
    )


# ---- the messages ------------------------------------------------------------------
@dataclass(frozen=True)
class Message:
    """Base for every message: a SIM identifier, a timestamp, sender and receiver."""

    msg_id: str
    created: datetime
    sender: Bic
    receiver: Bic

    KIND: ClassVar[str] = ""
    ROOT: ClassVar[str] = ""
    BODY: ClassVar[tuple[Field, ...]] = ()
    GROUP_HEADER: ClassVar[str | None] = None
    """Settlement method for a group header (pacs messages), or None for no header."""

    def __post_init__(self) -> None:
        _check_sim_id(self.msg_id, "message identifier")
        if self.created.tzinfo is None:
            raise MessageError("created must carry a time zone")

    @property
    def namespace(self) -> str:
        return f"urn:iso:std:iso:20022:tech:xsd:{VERSIONS[self.KIND]}"

    def render(self) -> str:
        """The message as XML, with header, simulator marker and body."""
        root = ET.Element("Envelope")
        root.append(ET.Comment(f" {SIMULATOR_MARKER} "))
        hdr = ET.SubElement(root, "AppHdr", xmlns=HEAD_NS)
        _child(hdr, "Fr/FIId/FinInstnId/BICFI").text = self.sender.code
        _child(hdr, "To/FIId/FinInstnId/BICFI").text = self.receiver.code
        _child(hdr, "BizMsgIdr").text = self.msg_id
        _child(hdr, "MsgDefIdr").text = VERSIONS[self.KIND]
        _child(hdr, "CreDt").text = self.created.isoformat()
        doc = ET.SubElement(root, "Document", xmlns=self.namespace)
        body = ET.SubElement(doc, self.ROOT)
        if self.GROUP_HEADER is not None:
            _child(body, "GrpHdr/MsgId").text = self.msg_id
            _child(body, "GrpHdr/CreDtTm").text = self.created.isoformat()
            if self.GROUP_HEADER:
                _child(body, "GrpHdr/NbOfTxs").text = "1"
                _child(body, "GrpHdr/SttlmInf/SttlmMtd").text = self.GROUP_HEADER
        for f in self.BODY:
            self._render_field(body, f)
        supl = _child(body, "SplmtryData/Envlp")
        _child(supl, "SimulatorMarker").text = SIMULATOR_MARKER
        ET.indent(root)
        return ET.tostring(root, encoding="unicode")

    def _render_field(self, body: ET.Element, f: Field) -> None:
        kind, _, arg = f.codec.partition(":")
        if kind == "const":
            _child(body, f.path).text = arg
            return
        if kind in _IDENTITY:
            _child(body, f.path).text = _IDENTITY[kind](self)
            return
        value: Any = getattr(self, f.attr)
        if value is None:
            return
        if kind == "name":
            assert isinstance(value, Party)
            _child(body, f.path).text = value.name
            return
        if kind == "party":
            assert isinstance(value, Party)
            node = _child(body, f.path)
            _child(node, "Nm").text = value.name
            for attr, tag in _ADDRESS_PARTS:
                part = getattr(value.address, attr)
                if part:
                    _child(node, f"PstlAdr/{tag}").text = part
            acct = _child(body, f"{arg}/Id/Othr")
            _child(acct, "Id").text = value.account
            _child(acct, "SchmeNm/Prtry").text = "SIM"
        elif kind == "amount":
            node = _child(body, f.path)
            node.text = str(value)
            node.set("Ccy", getattr(self, arg).value)
        elif kind == "bic":
            _child(body, f.path).text = value.code
        elif kind in ("date", "datetime"):
            _child(body, f.path).text = value.isoformat()
        elif kind == "currency":
            _child(body, f.path).text = value.value
        elif kind == "entries":
            for entry in value:
                ntry = ET.SubElement(_child(body, "Stmt"), "Ntry")
                _child(ntry, "NtryRef").text = entry.ref
                amt = _child(ntry, "Amt")
                amt.text = str(entry.amount)
                amt.set("Ccy", self.currency.value)  # type: ignore[attr-defined]
                _child(ntry, "CdtDbtInd").text = entry.credit_debit
                _child(ntry, "Sts/Cd").text = "BOOK"
                _child(ntry, "ValDt/Dt").text = entry.value_date.isoformat()
                _child(ntry, "BkTxCd/Prtry/Cd").text = "SIM"
        else:
            _child(body, f.path).text = str(value)

    @classmethod
    def from_element(cls, root: ET.Element) -> Message:
        ns_hdr = "{" + HEAD_NS + "}"
        hdr = root.find(f"{ns_hdr}AppHdr")
        if hdr is None:
            raise MessageError("missing business application header")

        def h(path: str) -> str:
            return _required(hdr, "/".join(ns_hdr + p for p in path.split("/")))

        ns = f"{{urn:iso:std:iso:20022:tech:xsd:{VERSIONS[cls.KIND]}}}"
        body = root.find(f"{ns}Document/{ns}{cls.ROOT}")
        if body is None:
            raise MessageError(f"missing {cls.ROOT}")
        if _text(body, f"{ns}SplmtryData/{ns}Envlp/{ns}SimulatorMarker") != SIMULATOR_MARKER:
            raise MessageError("message does not carry the simulator marker")
        values: dict[str, Any] = {
            "msg_id": h("BizMsgIdr"),
            "created": datetime.fromisoformat(h("CreDt")),
            "sender": Bic(h("Fr/FIId/FinInstnId/BICFI")),
            "receiver": Bic(h("To/FIId/FinInstnId/BICFI")),
        }

        def q(path: str) -> str:
            return "/".join(ns + p for p in path.split("/"))

        for f in cls.BODY:
            kind, _, arg = f.codec.partition(":")
            if kind == "const" or kind in _IDENTITY or kind == "name":
                continue
            if kind == "balances":
                for bal in body.findall(q(f.path)):
                    signed = Decimal(_required(bal, q("Amt")))
                    if _required(bal, q("CdtDbtInd")) == "DBIT":
                        signed = -signed
                    which = (
                        "opening" if _required(bal, q("Tp/CdOrPrtry/Cd")) == "OPBD" else "closing"
                    )
                    values[which] = signed
                    values["statement_date"] = date.fromisoformat(_required(bal, q("Dt/Dt")))
                continue
            if kind == "party":
                node = body.find(q(f.path))
                if node is None:
                    values[f.attr] = None
                    continue
                addr = {a: _text(node, q(f"PstlAdr/{t}")) or "" for a, t in _ADDRESS_PARTS}
                values[f.attr] = Party(
                    name=_required(node, q("Nm")),
                    address=PostalAddress(**addr),
                    account=_required(body, q(f"{arg}/Id/Othr/Id")),
                )
                continue
            if kind == "entries":
                entries = []
                for ntry in body.findall(q("Stmt/Ntry")):
                    entries.append(
                        StatementEntry(
                            ref=_required(ntry, q("NtryRef")),
                            amount=Decimal(_required(ntry, q("Amt"))),
                            credit_debit=_required(ntry, q("CdtDbtInd")),
                            value_date=date.fromisoformat(_required(ntry, q("ValDt/Dt"))),
                        )
                    )
                values[f.attr] = tuple(entries)
                continue
            raw = _text(body, q(f.path))
            if raw is None:
                values[f.attr] = None
            elif kind == "amount" or kind == "decimal":
                try:
                    values[f.attr] = Decimal(raw)
                except InvalidOperation as exc:
                    raise MessageError(f"{f.path} is not a number") from exc
                if kind == "amount":
                    node = body.find(q(f.path))
                    assert node is not None
                    values[arg] = Currency(node.get("Ccy", ""))
            elif kind == "bic":
                values[f.attr] = Bic(raw)
            elif kind == "date":
                values[f.attr] = date.fromisoformat(raw)
            elif kind == "datetime":
                values[f.attr] = datetime.fromisoformat(raw)
            elif kind == "currency":
                values[f.attr] = Currency(raw)
            elif kind == "int":
                values[f.attr] = int(raw)
            else:
                values[f.attr] = raw
        return cls(**values)


@dataclass(frozen=True)
class Pain001(Message):
    """Customer credit transfer initiation: the client instructs its bank."""

    end_to_end_id: str
    amount: Decimal
    currency: Currency
    requested_date: date
    debtor: Party
    creditor: Party
    creditor_agent: Bic
    remittance: str

    KIND: ClassVar[str] = "pain.001"
    ROOT: ClassVar[str] = "CstmrCdtTrfInitn"
    BODY: ClassVar[tuple[Field, ...]] = (
        Field("", "GrpHdr/MsgId", "msg_id"),
        Field("", "GrpHdr/CreDtTm", "created"),
        Field("", "GrpHdr/NbOfTxs", "const:1"),
        Field("debtor", "GrpHdr/InitgPty/Nm", "name"),
        Field("", "PmtInf/PmtInfId", "msg_id"),
        Field("", "PmtInf/PmtMtd", "const:TRF"),
        Field("requested_date", "PmtInf/ReqdExctnDt/Dt", "date"),
        Field("debtor", "PmtInf/Dbtr", "party:PmtInf/DbtrAcct"),
        Field("", "PmtInf/DbtrAgt/FinInstnId/BICFI", "sender"),
        Field("end_to_end_id", "PmtInf/CdtTrfTxInf/PmtId/EndToEndId"),
        Field("amount", "PmtInf/CdtTrfTxInf/Amt/InstdAmt", "amount:currency"),
        Field("creditor_agent", "PmtInf/CdtTrfTxInf/CdtrAgt/FinInstnId/BICFI", "bic"),
        Field("creditor", "PmtInf/CdtTrfTxInf/Cdtr", "party:PmtInf/CdtTrfTxInf/CdtrAcct"),
        Field("remittance", "PmtInf/CdtTrfTxInf/RmtInf/Ustrd"),
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        _check_sim_id(self.end_to_end_id, "end-to-end identifier")
        check_amount(self.amount, self.currency)
        _check_text(self.remittance, MAX_REMITTANCE, "remittance information")


@dataclass(frozen=True)
class Pacs008(Message):
    """FI to FI customer credit transfer: the bank sends the payment."""

    uetr: str
    end_to_end_id: str
    instruction_id: str
    amount: Decimal
    currency: Currency
    settlement_date: date
    debtor: Party
    creditor: Party
    debtor_agent: Bic
    creditor_agent: Bic
    remittance: str

    KIND: ClassVar[str] = "pacs.008"
    ROOT: ClassVar[str] = "FIToFICstmrCdtTrf"
    GROUP_HEADER: ClassVar[str | None] = "CLRG"
    BODY: ClassVar[tuple[Field, ...]] = (
        Field("instruction_id", "CdtTrfTxInf/PmtId/InstrId"),
        Field("end_to_end_id", "CdtTrfTxInf/PmtId/EndToEndId"),
        Field("uetr", "CdtTrfTxInf/PmtId/UETR"),
        Field("amount", "CdtTrfTxInf/IntrBkSttlmAmt", "amount:currency"),
        Field("settlement_date", "CdtTrfTxInf/IntrBkSttlmDt", "date"),
        Field("", "CdtTrfTxInf/ChrgBr", "const:SHAR"),
        Field("debtor", "CdtTrfTxInf/Dbtr", "party:CdtTrfTxInf/DbtrAcct"),
        Field("debtor_agent", "CdtTrfTxInf/DbtrAgt/FinInstnId/BICFI", "bic"),
        Field("creditor_agent", "CdtTrfTxInf/CdtrAgt/FinInstnId/BICFI", "bic"),
        Field("creditor", "CdtTrfTxInf/Cdtr", "party:CdtTrfTxInf/CdtrAcct"),
        Field("remittance", "CdtTrfTxInf/RmtInf/Ustrd"),
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        _check_sim_id(self.end_to_end_id, "end-to-end identifier")
        _check_sim_id(self.instruction_id, "instruction identifier")
        check_amount(self.amount, self.currency)
        _check_text(self.remittance, MAX_REMITTANCE, "remittance information")
        if not _UETR.match(self.uetr):
            raise MessageError(f"{self.uetr!r} is not a version 4 UETR")


STATUS_CODES = ("ACCP", "ACSC", "PDNG", "RJCT")


@dataclass(frozen=True)
class Pacs002(Message):
    """Payment status report from the street."""

    original_msg_id: str
    uetr: str
    status: str
    reason: str | None
    settlement_date: date | None

    KIND: ClassVar[str] = "pacs.002"
    ROOT: ClassVar[str] = "FIToFIPmtStsRpt"
    GROUP_HEADER: ClassVar[str | None] = ""
    BODY: ClassVar[tuple[Field, ...]] = (
        Field("original_msg_id", "TxInfAndSts/OrgnlGrpInf/OrgnlMsgId"),
        Field("", "TxInfAndSts/OrgnlGrpInf/OrgnlMsgNmId", "const:pacs.008.001.14"),
        Field("uetr", "TxInfAndSts/OrgnlUETR"),
        Field("status", "TxInfAndSts/TxSts"),
        Field("reason", "TxInfAndSts/StsRsnInf/Rsn/Cd"),
        Field("settlement_date", "TxInfAndSts/FctvIntrBkSttlmDt/Dt", "date"),
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.status not in STATUS_CODES:
            raise MessageError(f"unknown status {self.status}")
        if self.status == "RJCT" and not self.reason:
            raise MessageError("a rejection carries a reason code")


@dataclass(frozen=True)
class Pacs004(Message):
    """Payment return: funds already settled come back."""

    return_id: str
    original_uetr: str
    amount: Decimal
    currency: Currency
    settlement_date: date
    reason: str

    KIND: ClassVar[str] = "pacs.004"
    ROOT: ClassVar[str] = "PmtRtr"
    GROUP_HEADER: ClassVar[str | None] = "CLRG"
    BODY: ClassVar[tuple[Field, ...]] = (
        Field("return_id", "TxInf/RtrId"),
        Field("original_uetr", "TxInf/OrgnlUETR"),
        Field("amount", "TxInf/RtrdIntrBkSttlmAmt", "amount:currency"),
        Field("settlement_date", "TxInf/IntrBkSttlmDt", "date"),
        Field("reason", "TxInf/RtrRsnInf/Rsn/Cd"),
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        _check_sim_id(self.return_id, "return identifier")
        check_amount(self.amount, self.currency)


@dataclass(frozen=True)
class Camt056(Message):
    """Request to cancel a payment."""

    case_id: str
    original_uetr: str
    reason: str

    KIND: ClassVar[str] = "camt.056"
    ROOT: ClassVar[str] = "FIToFIPmtCxlReq"
    BODY: ClassVar[tuple[Field, ...]] = (
        *_assignment(),
        Field("case_id", "Case/Id"),
        Field("", "Case/Cretr/Agt/FinInstnId/BICFI", "sender"),
        Field("original_uetr", "Undrlyg/TxInf/OrgnlUETR"),
        Field("reason", "Undrlyg/TxInf/CxlRsnInf/Rsn/Cd"),
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        _check_sim_id(self.case_id, "case identifier")


@dataclass(frozen=True)
class Camt029(Message):
    """Resolution of investigation: the answer to a cancellation request."""

    case_id: str
    original_uetr: str
    status: str

    KIND: ClassVar[str] = "camt.029"
    ROOT: ClassVar[str] = "RsltnOfInvstgtn"
    BODY: ClassVar[tuple[Field, ...]] = (
        *_assignment(),
        Field("case_id", "RslvdCase/Id"),
        Field("", "RslvdCase/Cretr/Agt/FinInstnId/BICFI", "receiver"),
        Field("status", "Sts/Conf"),
        Field("original_uetr", "CxlDtls/TxInfAndSts/OrgnlUETR"),
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.status not in ("CNCL", "RJCR"):
            raise MessageError("a cancellation answer is CNCL (cancelled) or RJCR (refused)")


@dataclass(frozen=True)
class StatementEntry:
    ref: str
    amount: Decimal
    credit_debit: str
    value_date: date

    def __post_init__(self) -> None:
        if self.credit_debit not in ("CRDT", "DBIT"):
            raise MessageError("an entry is CRDT or DBIT")

    @property
    def signed_amount(self) -> Decimal:
        return self.amount if self.credit_debit == "CRDT" else -self.amount


@dataclass(frozen=True)
class Camt054(Message):
    """Debit or credit notification for one posting on a client account."""

    account: str
    entry_ref: str
    amount: Decimal
    currency: Currency
    credit_debit: str
    value_date: date

    KIND: ClassVar[str] = "camt.054"
    ROOT: ClassVar[str] = "BkToCstmrDbtCdtNtfctn"
    BODY: ClassVar[tuple[Field, ...]] = (
        Field("", "GrpHdr/MsgId", "msg_id"),
        Field("", "GrpHdr/CreDtTm", "created"),
        Field("", "Ntfctn/Id", "msg_id"),
        Field("account", "Ntfctn/Acct/Id/Othr/Id"),
        Field("entry_ref", "Ntfctn/Ntry/NtryRef"),
        Field("amount", "Ntfctn/Ntry/Amt", "amount:currency"),
        Field("credit_debit", "Ntfctn/Ntry/CdtDbtInd"),
        Field("", "Ntfctn/Ntry/Sts/Cd", "const:BOOK"),
        Field("value_date", "Ntfctn/Ntry/ValDt/Dt", "date"),
        Field("", "Ntfctn/Ntry/BkTxCd/Prtry/Cd", "const:SIM"),
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        check_amount(self.amount, self.currency)
        if self.credit_debit not in ("CRDT", "DBIT"):
            raise MessageError("an entry is CRDT or DBIT")


@dataclass(frozen=True)
class Camt053(Message):
    """End-of-day statement: opening plus entries equals closing (WP6)."""

    account: str
    currency: Currency
    statement_date: date
    opening: Decimal
    closing: Decimal
    entries: tuple[StatementEntry, ...]

    KIND: ClassVar[str] = "camt.053"
    ROOT: ClassVar[str] = "BkToCstmrStmt"
    BODY: ClassVar[tuple[Field, ...]] = (
        Field("", "GrpHdr/MsgId", "msg_id"),
        Field("", "GrpHdr/CreDtTm", "created"),
        Field("", "Stmt/Id", "msg_id"),
        Field("account", "Stmt/Acct/Id/Othr/Id"),
        Field("currency", "Stmt/Acct/Ccy", "currency"),
        Field("opening", "Stmt/Bal", "balances"),
        Field("entries", "Stmt/Ntry", "entries"),
    )

    def _render_field(self, body: ET.Element, f: Field) -> None:
        if f.codec != "balances":
            super()._render_field(body, f)
            return
        for code, amount in (("OPBD", self.opening), ("CLBD", self.closing)):
            bal = ET.SubElement(_child(body, f.path.rsplit("/", 1)[0]), "Bal")
            _child(bal, "Tp/CdOrPrtry/Cd").text = code
            amt = _child(bal, "Amt")
            amt.text = str(abs(amount))
            amt.set("Ccy", self.currency.value)
            _child(bal, "CdtDbtInd").text = "CRDT" if amount >= 0 else "DBIT"
            _child(bal, "Dt/Dt").text = self.statement_date.isoformat()

    def with_entry_removed(self, index: int) -> Camt053:
        kept = tuple(e for i, e in enumerate(self.entries) if i != index)
        return Camt053(
            self.msg_id, self.created, self.sender, self.receiver, self.account, self.currency,
            self.statement_date, self.opening, self.closing, kept,
        )  # fmt: skip


MESSAGE_TYPES: tuple[type[Message], ...] = (
    Pain001, Pacs008, Pacs002, Pacs004, Camt056, Camt029, Camt054, Camt053,
)  # fmt: skip


MAX_MESSAGE_BYTES = 1_000_000
"""Largest inbound message accepted. Real payment messages are a few kilobytes. POLICY."""


def check_untrusted_xml(xml: str) -> None:
    """Refuse inbound XML that could expand, reference outside files or exhaust memory.

    ISO 20022 messages never need a document type declaration or entities, so any
    DOCTYPE or ENTITY is refused outright (OWASP XML External Entity guidance).
    """
    if len(xml.encode("utf-8")) > MAX_MESSAGE_BYTES:
        raise MessageError(f"message larger than {MAX_MESSAGE_BYTES} bytes")
    upper = xml.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise MessageError("message declares a DOCTYPE or ENTITY; refused")


def parse(xml: str) -> Message:
    """Parse any supported message back into its typed object."""
    check_untrusted_xml(xml)  # refuses DOCTYPE, ENTITY and oversized input first
    from permutatio.messages.schema import schema_errors

    problems = schema_errors(xml)  # the envelope and its schema before any object (CTRL-1, F10)
    if problems:
        raise MessageError(f"inbound message fails validation: {problems[0]}")
    root = ET.fromstring(xml)  # nosec B314
    ns_hdr = "{" + HEAD_NS + "}"
    kind = _required(root, f"{ns_hdr}AppHdr/{ns_hdr}MsgDefIdr")
    for cls in MESSAGE_TYPES:
        if VERSIONS[cls.KIND] == kind:
            return cls.from_element(root)
    raise MessageError(f"unsupported message {kind}")


def now_utc() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)
