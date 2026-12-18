"""ORDER PERMUTATIO-34: every reason the release engine gives is in the register.

SIMULATOR, NO REAL MONEY, NOT A BANK.

ORDER 31 registered the nine decision codes. Under each code the engine gives a reason, and a
reason is the sentence a person reads. The reasons were inline strings that nothing tied to
anything. This order registers each one (``reasons`` in data/rules.json) and ties the register
to the code in both directions, so a reason cannot be added, changed or dropped unseen, and a
recorded decision can be traced to the reason that produced it.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from permutatio.query import QuerySession, demo_day, example
from permutatio.refdata import DEFAULT_DATA_DIR
from permutatio.release import RuleRegister

RELEASE = Path(__file__).resolve().parents[2] / "permutatio" / "release.py"
RAW = json.loads((DEFAULT_DATA_DIR / "rules.json").read_text(encoding="utf-8"))
REASONS = RAW.get("reasons", [])
# A part is one sentence a computed reason is made of (ORDER 39). It is not a done(...) call.
# The control plane's reasons (ORDER 40) are tied to kya.py in tests/order_40, not to the engine.
_KYA_CODES = {r["code"] for r in RAW["rules"] if r.get("family") == "kya"}
WHOLE = [r for r in REASONS if "part_of" not in r and r["code"] not in _KYA_CODES]


def _skeleton(node: ast.expr) -> str | None:
    """The fixed text of a reason, with ``{}`` where a value is filled in."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            v.value if isinstance(v, ast.Constant) else "{}"
            for v in node.values  # type: ignore[misc]
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _skeleton(node.left), _skeleton(node.right)
        return None if left is None or right is None else left + right
    return None


def _sites() -> set[tuple[str, str | None, str | None, str | None]]:
    """(code, disposition, template, expression) of every done(...) call in the engine.

    Exactly one of template and expression is set: the template when the reason is fixed text,
    the expression when the reason is computed somewhere else.
    """
    out = set()
    for node in ast.walk(ast.parse(RELEASE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "done":
            disp, code, reason = node.args[0], node.args[1], node.args[2]
            assert isinstance(code, ast.Constant)
            d = (
                disp.attr
                if isinstance(disp, ast.Attribute)
                and getattr(disp.value, "id", "") == "Disposition"
                else None
            )
            template = _skeleton(reason)
            out.add((str(code.value), d, template, None if template else ast.unparse(reason)))
    return out


def _entries() -> set[tuple[str, str | None, str | None, str | None]]:
    return {
        (r["code"], r.get("disposition"), r.get("template"), r.get("expression")) for r in WHOLE
    }


def test_the_register_has_reasons() -> None:
    assert len(REASONS) >= 30


def test_every_reason_the_engine_gives_is_registered() -> None:
    missing = _sites() - _entries()
    assert not missing, f"the engine gives reasons the register does not hold: {sorted(missing)}"


def test_every_registered_reason_is_given_by_the_engine() -> None:
    stale = _entries() - _sites()
    assert not stale, f"the register holds reasons the engine never gives: {sorted(stale)}"


def test_ids_are_unique_and_belong_to_their_code() -> None:
    ids = [r["id"] for r in REASONS]
    assert len(ids) == len(set(ids))
    codes = {r.code for r in RuleRegister.load().rules.values()}
    for r in REASONS:
        assert r["code"] in codes
        assert re.fullmatch(rf"{r['code']}-\d\d", r["id"]), r["id"]


def test_a_static_disposition_is_one_the_code_may_carry() -> None:
    rules = RuleRegister.load().rules
    for r in REASONS:
        if r.get("disposition"):
            assert r["disposition"] in rules[r["code"]].dispositions, r["id"]


def test_each_entry_is_fixed_text_or_computed_never_both_or_neither() -> None:
    for r in REASONS:
        assert ("template" in r) != ("expression" in r), r["id"]


def test_no_fixed_text_is_claimed_by_two_entries() -> None:
    reg = RuleRegister.load()
    for r in WHOLE:
        if "template" not in r:
            continue
        sample = r["template"].replace("{}", "X1")
        hits = [
            e.id
            for e in reg.reasons.values()
            if e.code == r["code"] and not e.is_computed and e.part_of is None and e.matches(sample)
        ]
        assert hits == [r["id"]], (r["id"], hits)


def test_a_reason_text_resolves_to_its_entry() -> None:
    reg = RuleRegister.load()
    want = next(
        r.id for r in reg.reasons.values() if r.template == "maker and checker are one person (B7)"
    )
    assert reg.reason_id("AUTH", "maker and checker are one person (B7)") == want
    assert reg.reason_id("MAND", "mandate M-9 is SUSPENDED") is not None
    assert reg.reason_id("MAND", "mandate M-9 is SUSPENDED") != reg.reason_id(
        "MAND", "no mandate M-9; nothing releases"
    )


def test_the_same_text_under_another_code_does_not_resolve_to_it() -> None:
    reg = RuleRegister.load()
    assert reg.reason_id("HALT", "maker and checker are one person (B7)") is None


def test_computed_reasons_resolve_only_when_no_fixed_text_matches() -> None:
    reg = RuleRegister.load()
    shape = reg.reason_id("SHAPE", "amount must be positive; currency is not ISO")
    assert shape is not None
    assert reg.reasons[shape].is_computed
    fixed = reg.reason_id("AUTH", "maker and checker are one person (B7)")
    assert fixed is not None
    assert not reg.reasons[fixed].is_computed


def test_an_unregistered_code_resolves_to_nothing() -> None:
    assert RuleRegister.load().reason_id("NOPE", "anything") is None


def test_every_decision_on_the_demo_day_resolves_to_a_registered_reason() -> None:
    day = demo_day()
    reg = RuleRegister.load()
    decisions = day.store.events("RELEASE_DECISION")
    assert decisions
    for d in decisions:
        assert reg.reason_id(d.payload["code"], d.payload["reason"]) is not None, d.payload


def test_the_query_layer_shows_the_reason_id_with_each_decision() -> None:
    sess = QuerySession.snapshot(demo_day().store)
    res = sess.run("SELECT code, reason_id, reason FROM v_decisions_with_reasons ORDER BY seq")
    assert res.rows
    assert all(row[1] for row in res.rows)
    assert all(row[1].startswith(row[0] + "-") for row in res.rows)


def test_the_worked_example_runs() -> None:
    res = QuerySession.snapshot(demo_day().store).run(example("decision-reasons").sql)
    assert res.columns[:3] == ("order_id", "disposition", "reason_id")
    assert res.rows


def test_a_computed_reason_names_a_real_origin() -> None:
    root = RELEASE.parents[1]
    computed = [r for r in WHOLE if "expression" in r]
    assert computed
    for r in computed:
        text = (root / r["origin_file"]).read_text(encoding="utf-8")
        assert f"def {r['origin_symbol']}(" in text, r["id"]
        assert r["origin"], r["id"]
