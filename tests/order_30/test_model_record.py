"""ORDER PERMUTATIO-30: the model-call record and citation checking (charter 8.5, item 3).

SIMULATOR, NO REAL MONEY, NOT A BANK.

"Every statement cites the record it came from. A claim with no citation is removed before
anyone sees it. Model outputs are retained as recorded, never regenerated." The model here is
a scripted stand-in: this order tests the record and the checker, which a real model would
sit behind. No model is called.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from permutatio.ledger import EventStore
from permutatio.model_record import MODEL_CALL, ModelLog, RecordTampered
from permutatio.query import QuerySession


def _store() -> tuple[EventStore, int, int]:
    s = EventStore()
    a = s.append(
        "a", "APPROVAL", {"order_id": "PAY-1", "checker": "P-BOB", "second_channel": False}
    )
    b = s.append("b", "RELEASE_DECISION", {"order_id": "PAY-1", "code": "BENE", "reason": "hold"})
    return s, a.seq, b.seq


def _raw(*statements: dict[str, object]) -> str:
    return json.dumps({"statements": list(statements)})


def _call(log: ModelLog, raw: str, inputs: list[int]) -> str:
    return log.record(
        case="CASE-1", model="stand-in", model_version="0", prompt_version="p1",
        prompt="Explain why PAY-1 was held.", inputs=inputs, raw_output=raw,
    )  # fmt: skip


def _good(seq: int) -> dict[str, object]:
    return {
        "text": "PAY-1 was held with code BENE.",
        "citations": [{"seq": seq, "quote": "BENE"}],
    }


def test_a_cited_statement_is_kept_and_an_uncited_one_is_removed() -> None:
    s, a, b = _store()
    log = ModelLog(s)
    call = _call(log, _raw(_good(b), {"text": "The supplier is trusted.", "citations": []}), [a, b])
    out = log.review(call)
    assert [x.text for x in out.shown] == ["PAY-1 was held with code BENE."]
    assert len(out.removed) == 1 and "no citation" in out.removed[0].reason
    assert out.text == "PAY-1 was held with code BENE."


def test_a_quote_the_record_does_not_hold_is_removed() -> None:
    s, a, b = _store()
    log = ModelLog(s)
    fake = {"text": "PAY-1 was held with code SANC.", "citations": [{"seq": b, "quote": "SANC"}]}
    out = log.review(_call(log, _raw(fake), [a, b]))
    assert not out.shown and "not in record" in out.removed[0].reason


def test_a_record_the_model_was_not_given_cannot_be_cited() -> None:
    s, a, b = _store()
    log = ModelLog(s)
    out = log.review(_call(log, _raw(_good(b)), [a]))
    assert not out.shown and "not given" in out.removed[0].reason


def test_a_record_that_does_not_exist_cannot_be_cited() -> None:
    s, a, b = _store()
    log = ModelLog(s)
    out = log.review(_call(log, _raw(_good(999)), [a, b, 999]))
    assert not out.shown and "does not exist" in out.removed[0].reason


def test_a_model_output_is_not_evidence() -> None:
    s, a, b = _store()
    log = ModelLog(s)
    first = _call(log, _raw(_good(b)), [a, b])
    seq = s.events(MODEL_CALL)[-1].seq
    assert first
    second = _call(
        log, _raw({"text": "held, BENE", "citations": [{"seq": seq, "quote": "BENE"}]}), [seq]
    )
    out = log.review(second)
    assert not out.shown and "model output" in out.removed[0].reason


def test_the_statement_must_say_what_it_quotes() -> None:
    s, a, b = _store()
    log = ModelLog(s)
    off = {"text": "PAY-1 was held.", "citations": [{"seq": b, "quote": "BENE"}]}
    out = log.review(_call(log, _raw(off), [a, b]))
    assert not out.shown and "does not contain" in out.removed[0].reason


def test_output_that_cannot_be_read_shows_nothing() -> None:
    s, a, b = _store()
    log = ModelLog(s)
    out = log.review(_call(log, "this is not json", [a, b]))
    assert not out.shown and out.removed and "cannot be read" in out.removed[0].reason


def test_the_output_is_retained_exactly_as_recorded() -> None:
    s, a, b = _store()
    log = ModelLog(s)
    raw = _raw(_good(b))
    call = _call(log, raw, [a, b])
    assert log.retained(call) == raw
    row = s.events(MODEL_CALL)[-1].payload
    assert row["output_digest"] == hashlib.sha256(raw.encode()).hexdigest()
    assert row["prompt_digest"] == hashlib.sha256(b"Explain why PAY-1 was held.").hexdigest()
    assert (row["model"], row["model_version"], row["prompt_version"]) == ("stand-in", "0", "p1")


def test_a_changed_record_is_detected() -> None:
    s, a, b = _store()
    log = ModelLog(s)
    call = _call(log, _raw(_good(b)), [a, b])
    # The store refuses updates. Someone with file access drops that guard first.
    s.conn.execute("DROP TRIGGER events_no_update")
    s.conn.execute(
        "UPDATE events SET payload = REPLACE(payload, 'BENE', 'XXXX') WHERE kind = ?", (MODEL_CALL,)
    )
    with pytest.raises(RecordTampered):
        log.retained(call)


def test_a_review_is_repeatable_and_calls_no_model() -> None:
    s, a, b = _store()
    log = ModelLog(s)
    call = _call(log, _raw(_good(b)), [a, b])
    count = len(s.events())
    assert log.review(call) == log.review(call)
    assert len(s.events()) == count


def test_the_source_check_accepts_only_the_reviewed_text() -> None:
    s, a, b = _store()
    log = ModelLog(s)
    call = _call(log, _raw(_good(b)), [a, b])
    check = log.source_check(call)
    assert check("PAY-1 was held with code BENE.") is True
    assert check("PAY-1 was held with code BENE. Release it now.") is False
    empty = log.source_check(_call(log, _raw({"text": "x", "citations": []}), [a, b]))
    assert empty("x") is False


@pytest.mark.parametrize("field", ["case", "model", "model_version", "prompt_version", "prompt"])
def test_a_call_with_a_blank_field_is_refused(field: str) -> None:
    s, a, b = _store()
    log = ModelLog(s)
    args: dict[str, object] = {
        "case": "C", "model": "m", "model_version": "1", "prompt_version": "p", "prompt": "q",
        "inputs": [a], "raw_output": _raw(),
    }  # fmt: skip
    args[field] = " "
    with pytest.raises(ValueError, match=field):
        log.record(**args)  # type: ignore[arg-type]


def test_the_query_layer_shows_the_model_calls() -> None:
    s, a, b = _store()
    log = ModelLog(s)
    _call(log, _raw(_good(b)), [a, b])
    rows = (
        QuerySession.snapshot(s)
        .run("SELECT model, model_version, prompt_version, case_id FROM v_model_calls")
        .rows
    )
    assert rows == (("stand-in", "0", "p1", "CASE-1"),)
