"""ORDER PERMUTATIO-31: a register of the release engine's rules, in the rules' own words.

SIMULATOR, NO REAL MONEY, NOT A BANK.

Every decision carries a code. The register says, in one place, what each code means and
which charter section it applies. A drift test ties the register to the code in both
directions. The model-call check can then hold a model to charter 8.5: it quotes a rule's own
text and does not explain it.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from permutatio.model_record import ModelLog
from permutatio.query import QuerySession, demo_day
from permutatio.refdata import DEFAULT_DATA_DIR
from permutatio.release import RuleRegister, RuleUnknown

RELEASE = Path(__file__).resolve().parents[2] / "permutatio" / "release.py"


def _emitted() -> dict[str, set[str]]:
    """The code and disposition of every static done(...) call in the release engine."""
    found: dict[str, set[str]] = {}
    for node in ast.walk(ast.parse(RELEASE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "done":
            args = node.args
            if len(args) >= 2 and isinstance(args[1], ast.Constant):
                code = str(args[1].value)
                disp = args[0]
                kinds = found.setdefault(code, set())
                if (
                    isinstance(disp, ast.Attribute)
                    and getattr(disp.value, "id", "") == "Disposition"
                ):
                    kinds.add(disp.attr)
    return found


def test_the_register_is_synthetic_and_each_rule_has_a_source() -> None:
    doc = json.loads((DEFAULT_DATA_DIR / "rules.json").read_text(encoding="utf-8"))
    assert doc["source_type"] == "synthetic"
    for rule in doc["rules"]:
        assert rule["statement"].strip() and rule["charter"].strip() and rule["dispositions"]
        assert "\u2013" not in rule["statement"] and "\u2014" not in rule["statement"]


def test_every_code_the_engine_emits_is_in_the_register() -> None:
    register = RuleRegister.load()
    assert set(_emitted()) <= set(register.rules)


def test_every_code_in_the_register_is_emitted_by_the_engine() -> None:
    # The control plane's own family (ORDER 40) is tied to kya.py in tests/order_40.
    release = {c for c, r in RuleRegister.load().rules.items() if r.family == "release"}
    assert release <= set(_emitted()) | {"SCRN", "RAIL"}


def test_the_dispositions_the_engine_uses_are_in_the_register() -> None:
    register = RuleRegister.load()
    for code, used in _emitted().items():
        assert used <= set(register.rules[code].dispositions), code


def test_the_registered_dispositions_are_the_four_the_charter_names() -> None:
    allowed = {"PASS", "HOLD", "BLOCK", "INDETERMINATE"}
    for rule in RuleRegister.load().rules.values():
        assert set(rule.dispositions) <= allowed


def test_a_code_looked_up_gives_its_own_text() -> None:
    register = RuleRegister.load()
    assert "call-back" in register.statement("BENE")
    with pytest.raises(RuleUnknown):
        register.statement("NOPE")


def _log() -> tuple[ModelLog, int]:
    s = demo_day().store
    seq = s.events("RELEASE_DECISION")[-1].seq
    return ModelLog(s), seq


def _record(log: ModelLog, seq: int, statement: dict[str, object]) -> str:
    return log.record(
        case="C", model="stand-in", model_version="0", prompt_version="p", prompt="q",
        inputs=[seq], raw_output=json.dumps({"statements": [statement]}),
    )  # fmt: skip


def test_a_statement_that_quotes_the_rule_exactly_is_kept() -> None:
    log, seq = _log()
    decision = log.store.events("RELEASE_DECISION")[-1].payload
    code = str(decision["code"])
    text = RuleRegister.load().statement(code)
    call = _record(log, seq, {"text": text, "rule_code": code, "citations": [
        {"seq": seq, "quote": code}]})  # fmt: skip
    out = log.review(call)
    assert [s.text for s in out.shown] == [text] and not out.removed


def test_a_rule_statement_must_cite_a_decision_that_applied_that_rule() -> None:
    log, seq = _log()
    other = "AUTH" if log.store.events("RELEASE_DECISION")[-1].payload["code"] != "AUTH" else "MAND"
    text = RuleRegister.load().statement(other)
    call = _record(log, seq, {"text": text, "rule_code": other, "citations": [
        {"seq": seq, "quote": "BENE"}]})  # fmt: skip
    out = log.review(call)
    assert not out.shown and "did not apply" in out.removed[0].reason


def test_a_statement_that_explains_the_rule_in_its_own_words_is_removed() -> None:
    log, seq = _log()
    call = _record(
        log, seq,
        {"text": "BENE means the supplier looked suspicious.", "rule_code": "BENE",
         "citations": [{"seq": seq, "quote": "BENE"}]},
    )  # fmt: skip
    out = log.review(call)
    assert not out.shown and "own text" in out.removed[0].reason


def test_a_rule_code_the_register_does_not_hold_is_removed() -> None:
    log, seq = _log()
    call = _record(
        log,
        seq,
        {"text": "NOPE", "rule_code": "NOPE", "citations": [{"seq": seq, "quote": "BENE"}]},
    )
    out = log.review(call)
    assert not out.shown and "not in the rule register" in out.removed[0].reason


def test_the_query_layer_joins_a_decision_to_its_rule() -> None:
    result = QuerySession.snapshot(demo_day().store).run(
        "SELECT order_id, code, statement FROM v_decisions_with_rules WHERE code = 'BENE'"
    )
    assert result.rows and "call-back" in result.rows[0][2]


def test_every_decision_on_the_demo_day_has_a_rule() -> None:
    result = QuerySession.snapshot(demo_day().store).run(
        "SELECT COUNT(*) FROM v_release_decisions d "
        "WHERE NOT EXISTS (SELECT 1 FROM rules r WHERE r.code = d.code)"
    )
    assert result.rows[0][0] == 0
