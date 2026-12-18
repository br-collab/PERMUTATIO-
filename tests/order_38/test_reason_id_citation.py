"""ORDER PERMUTATIO-38, item 1: a model statement may quote a registered reason by id.

SIMULATOR, NO REAL MONEY, NOT A BANK.

Charter 8.5, item 3: the model quotes a rule's own text and never explains it. ORDER 30 let a
statement name a rule code. ORDER 34 registered the reasons under each code. A statement may
now name a reason id: its text must equal the engine's own reason text on every record it
cites, and each cited record must be a decision whose reason resolves to that same id.
"""

from __future__ import annotations

import json

from permutatio.ledger import EventStore
from permutatio.model_record import ModelLog, Statement, _parse
from permutatio.release import RuleRegister

_MAKER_TEXT = "maker and checker are one person (B7)"
_BENE_TEXT = (
    "a new beneficiary, or changed bank details: a different human must verify it after a "
    "call-back on a number already on file (8.7, 8.8 rule 3)"
)


def _store() -> tuple[EventStore, int, int, int]:
    s = EventStore()
    a = s.append(
        "a", "RELEASE_DECISION", {"order_id": "PAY-1", "code": "AUTH", "reason": _MAKER_TEXT}
    )
    b = s.append(
        "b", "RELEASE_DECISION", {"order_id": "PAY-2", "code": "BENE", "reason": _BENE_TEXT}
    )
    c = s.append(
        "c", "RELEASE_DECISION", {"order_id": "PAY-3", "code": "AUTH", "reason": "not on file"}
    )
    return s, a.seq, b.seq, c.seq


def _raw(*statements: dict[str, object]) -> str:
    return json.dumps({"statements": list(statements)})


def _call(log: ModelLog, raw: str, inputs: list[int]) -> str:
    return log.record(
        case="CASE-1", model="stand-in", model_version="0", prompt_version="p1",
        prompt="Why were these held?", inputs=inputs, raw_output=raw,
    )  # fmt: skip


def _reason(reason_id: str, text: str, seq: int, quote: str) -> dict[str, object]:
    return {"text": text, "reason_id": reason_id, "citations": [{"seq": seq, "quote": quote}]}


def test_a_statement_equal_to_the_engines_reason_is_kept() -> None:
    s, a, _, _ = _store()
    log = ModelLog(s)
    out = log.review(_call(log, _raw(_reason("AUTH-08", _MAKER_TEXT, a, "B7")), [a]))
    assert [x.text for x in out.shown] == [_MAKER_TEXT]
    assert not out.removed


def test_the_reason_id_is_parsed_into_the_statement() -> None:
    parsed = _parse(_raw(_reason("AUTH-08", _MAKER_TEXT, 1, "B7")))
    assert parsed is not None
    assert parsed[0] == Statement(parsed[0].text, parsed[0].citations, None, "AUTH-08")


def test_an_explained_reason_is_removed() -> None:
    s, a, _, _ = _store()
    log = ModelLog(s)
    loose = _reason("AUTH-08", "The same person made and checked it, which is risky.", a, "B7")
    out = log.review(_call(log, _raw(loose), [a]))
    assert not out.shown
    assert "own words" in out.removed[0].reason


def test_an_unknown_reason_id_is_removed() -> None:
    s, a, _, _ = _store()
    log = ModelLog(s)
    out = log.review(_call(log, _raw(_reason("AUTH-99", _MAKER_TEXT, a, "B7")), [a]))
    assert "not in the rule register" in out.removed[0].reason


def test_a_record_where_another_reason_applied_is_removed() -> None:
    s, a, b, _ = _store()
    log = ModelLog(s)
    out = log.review(_call(log, _raw(_reason("AUTH-08", _MAKER_TEXT, b, "BENE")), [a, b]))
    assert "did not apply" in out.removed[0].reason


def test_a_record_with_the_right_code_but_another_reason_is_removed() -> None:
    s, _, _, c = _store()
    log = ModelLog(s)
    out = log.review(_call(log, _raw(_reason("AUTH-08", _MAKER_TEXT, c, "AUTH")), [c]))
    assert "did not apply" in out.removed[0].reason


def test_a_computed_reason_cannot_be_quoted() -> None:
    reg = RuleRegister.load()
    computed = next(r for r in reg.reasons.values() if r.is_computed)
    s, a, _, _ = _store()
    log = ModelLog(s)
    out = log.review(_call(log, _raw(_reason(computed.id, "any text", a, "B7")), [a]))
    assert not out.shown
    assert "computed" in out.removed[0].reason


def test_a_reason_id_and_a_rule_code_together_are_removed() -> None:
    s, a, _, _ = _store()
    log = ModelLog(s)
    both = _reason("AUTH-08", _MAKER_TEXT, a, "B7") | {"rule_code": "AUTH"}
    out = log.review(_call(log, _raw(both), [a]))
    assert "one or the other" in out.removed[0].reason


def test_a_reason_statement_with_no_citation_is_removed() -> None:
    s, a, _, _ = _store()
    log = ModelLog(s)
    bare = {"text": _MAKER_TEXT, "reason_id": "AUTH-08", "citations": []}
    out = log.review(_call(log, _raw(bare), [a]))
    assert "no citation" in out.removed[0].reason


def test_the_rule_code_path_still_works() -> None:
    s, a, _, _ = _store()
    log = ModelLog(s)
    rule = RuleRegister.load().statement("AUTH")
    stmt = {"text": rule, "rule_code": "AUTH", "citations": [{"seq": a, "quote": "AUTH"}]}
    out = log.review(_call(log, _raw(stmt), [a]))
    assert [x.text for x in out.shown] == [rule]
