"""The model-call record and citation checking (ORDER PERMUTATIO-30; charter 8.5, item 3).

SIMULATOR, NO REAL MONEY, NOT A BANK.

Charter 8.5: every statement a language model makes cites the record it came from; a claim
with no citation is removed before anyone sees it; model output is retained as recorded and
never regenerated. This module is the record and the checker. It calls no model: whatever
produced the text, the text is recorded and then judged by rules, so the check does not rest
on the model's word.

A model's output is JSON: ``{"statements": [{"text": ..., "citations": [{"seq": n,
"quote": ...}]}]}``. A statement is shown only if every citation passes four checks:

1. the cited record was one of the inputs the model was given;
2. it exists in the event store;
3. it is not itself a model output (a model is not evidence);
4. the quote is in the record, and the statement says what it quotes.

A statement with no citation is removed. Output that cannot be read shows nothing.

A statement may carry a ``rule_code``. Charter 8.5 says the model never explains a rule, it
quotes the rule's own text, so such a statement must equal the rule register's text for that
code, and every record it cites must be a decision where that rule applied.

A statement may instead carry a ``reason_id`` (ORDER 38), one of the reasons registered under
a rule (ORDER 34). Its text must be the engine's own reason text: it must fit that reason's
fixed template, and it must equal the reason text on every decision it cites, and each cited
decision must resolve to that same reason id. A computed reason has no fixed text to quote,
so it cannot be quoted. A statement gives a rule code or a reason id, never both.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from permutatio.errors import PermutatioError
from permutatio.ledger import EventStore
from permutatio.release import RuleRegister, RuleUnknown

MODEL_CALL = "MODEL_CALL"


class RecordTampered(PermutatioError):
    """A recorded model output no longer matches the digest taken when it was recorded."""


@dataclass(frozen=True)
class Citation:
    seq: int
    quote: str


@dataclass(frozen=True)
class Statement:
    text: str
    citations: tuple[Citation, ...]
    rule_code: str | None = None
    reason_id: str | None = None


@dataclass(frozen=True)
class Removed:
    statement: Statement | None
    reason: str


@dataclass(frozen=True)
class Reviewed:
    call_id: str
    shown: tuple[Statement, ...]
    removed: tuple[Removed, ...]

    @property
    def text(self) -> str:
        return "\n".join(s.text for s in self.shown)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _parse(raw: str) -> list[Statement] | None:
    try:
        doc = json.loads(raw)
        return [
            Statement(
                str(s["text"]),
                tuple(Citation(int(c["seq"]), str(c["quote"])) for c in s.get("citations", [])),
                None if s.get("rule_code") is None else str(s["rule_code"]),
                None if s.get("reason_id") is None else str(s["reason_id"]),
            )
            for s in doc["statements"]
        ]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


class ModelLog:
    """Records model calls in the event store and reviews them against it."""

    def __init__(self, store: EventStore) -> None:
        self.store = store

    def record(
        self, *, case: str, model: str, model_version: str, prompt_version: str, prompt: str,
        inputs: Sequence[int], raw_output: str,
    ) -> str:  # fmt: skip
        """Retain one model call exactly as it happened. Returns its call id."""
        for name, value in (("case", case), ("model", model), ("model_version", model_version),
                            ("prompt_version", prompt_version), ("prompt", prompt)):  # fmt: skip
            if not value.strip():
                raise ValueError(f"a model call needs a {name}")
        call_id = f"MC-{len(self.store.events(MODEL_CALL)) + 1:05d}"
        self.store.append(
            f"model-call:{call_id}", MODEL_CALL,
            {"call_id": call_id, "case": case, "model": model, "model_version": model_version,
             "prompt_version": prompt_version, "prompt_digest": _digest(prompt),
             "inputs": sorted(set(inputs)), "raw_output": raw_output,
             "output_digest": _digest(raw_output)},
        )  # fmt: skip
        return call_id

    def _call(self, call_id: str) -> dict[str, Any]:
        for e in self.store.events(MODEL_CALL):
            if e.payload["call_id"] == call_id:
                return e.payload
        raise PermutatioError(f"no model call {call_id}")

    def retained(self, call_id: str) -> str:
        """The output exactly as recorded. A changed record is refused, never repaired."""
        row = self._call(call_id)
        if _digest(str(row["raw_output"])) != row["output_digest"]:
            raise RecordTampered(f"{call_id}: the retained output no longer matches its digest")
        return str(row["raw_output"])

    def review(self, call_id: str) -> Reviewed:
        """Judge the recorded output by rules. Pure: the same record gives the same result."""
        row = self._call(call_id)
        statements = _parse(self.retained(call_id))
        if statements is None:
            return Reviewed(call_id, (), (Removed(None, "the output cannot be read"),))
        given = set(row["inputs"])
        shown: list[Statement] = []
        removed: list[Removed] = []
        for s in statements:
            reason = self._problem(s, given)
            if reason:
                removed.append(Removed(s, reason))
            else:
                shown.append(s)
        return Reviewed(call_id, tuple(shown), tuple(removed))

    def _reason_problem(self, s: Statement) -> str | None:
        """Checks on the statement itself when it quotes a registered reason."""
        reason = RuleRegister.load().reasons.get(str(s.reason_id))
        if reason is None:
            return f"the reason id {s.reason_id} is not in the rule register"
        if reason.is_computed:
            return (
                f"reason {reason.id} is computed elsewhere and has no fixed text to quote "
                f"(charter 8.5)"
            )
        if not reason.matches(s.text):
            return (
                f"a reason is quoted in its own words, not explained: the statement does "
                f"not fit the register's text for {reason.id} (charter 8.5)"
            )
        return None

    def _problem(self, s: Statement, given: set[int]) -> str | None:
        if s.reason_id is not None:
            if s.rule_code is not None:
                return "a statement gives a rule code or a reason id, one or the other"
            reason_problem = self._reason_problem(s)
            if reason_problem:
                return reason_problem
        if s.rule_code is not None:
            try:
                rule_text = RuleRegister.load().statement(s.rule_code)
            except RuleUnknown:
                return f"the rule code {s.rule_code} is not in the rule register"
            if s.text != rule_text:
                return (
                    f"a rule is quoted in its own text, not explained: the statement is not "
                    f"the register's text for {s.rule_code} (charter 8.5)"
                )
        if not s.citations:
            return "no citation (charter 8.5)"
        for c in s.citations:
            if c.seq not in given:
                return f"cites record {c.seq}, which the model was not given"
            record = next((e for e in self.store.events() if e.seq == c.seq), None)
            if record is None:
                return f"cites record {c.seq}, which does not exist"
            if record.kind == MODEL_CALL:
                return f"cites record {c.seq}, a model output, which is not evidence"
            if not c.quote.strip() or c.quote not in json.dumps(record.payload, sort_keys=True):
                return f"the quote {c.quote!r} is not in record {c.seq}"
            if s.reason_id is not None:
                code = str(record.payload.get("code"))
                said = str(record.payload.get("reason"))
                if said != s.text or RuleRegister.load().reason_id(code, said) != s.reason_id:
                    return (
                        f"cites record {c.seq}, a decision where reason {s.reason_id} did not apply"
                    )
            elif s.rule_code is not None:
                if record.payload.get("code") != s.rule_code:
                    return (
                        f"cites record {c.seq}, a decision where rule {s.rule_code} did not apply"
                    )
            elif c.quote not in s.text:
                return f"the statement does not contain its quote {c.quote!r}"
        return None

    def source_check(self, call_id: str) -> Callable[[str], bool]:
        """A host-side check for a worker's result (ORDER 20): true only for the text this
        call's review kept, and false if nothing survived the review."""
        reviewed = self.review(call_id)
        return lambda text: bool(reviewed.shown) and text == reviewed.text
