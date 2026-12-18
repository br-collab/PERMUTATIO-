"""ORDER PERMUTATIO-39: the sentences behind each computed reason are registered.

SIMULATOR, NO REAL MONEY, NOT A BANK.

ORDER 34 left five reasons "computed elsewhere": the order's own checks, the standing
instruction's cover check, the screening gate, the rail gate and the signed payment check.
Each is made of fixed sentences. They are now registered as parts of their computed parent
(``part_of`` in data/rules.json), and a test reads the source of each origin and ties the
sentences to the register in both directions, so one cannot be added, changed or dropped
unseen.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from permutatio.refdata import DEFAULT_DATA_DIR
from permutatio.release import RuleRegister

ROOT = Path(__file__).resolve().parents[2]
RAW = json.loads((DEFAULT_DATA_DIR / "rules.json").read_text(encoding="utf-8"))
PARTS = [r for r in RAW["reasons"] if "part_of" in r]
PARENTS = [r for r in RAW["reasons"] if "expression" in r]


def _skeleton(node: ast.expr) -> str | None:
    """Fixed text with ``{}`` for any filled-in value, also across a ``+`` join."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            v.value if isinstance(v, ast.Constant) else "{}"
            for v in node.values  # type: ignore[misc]
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _skeleton(node.left), _skeleton(node.right)
        if left is None and right is None:
            return None
        return (left if left is not None else "{}") + (right if right is not None else "{}")
    return None


def _sentences(file: str, symbol: str) -> set[str]:
    """Every sentence a function appends, returns or lists as a reason."""
    tree = ast.parse((ROOT / file).read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == symbol)
    out: set[str] = set()
    for node in ast.walk(fn):
        found: list[ast.expr] = []
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "append"
            and node.args
        ):
            found.append(node.args[0])
        elif isinstance(node, ast.Return) and node.value is not None:
            found.append(node.value.elts[-1] if isinstance(node.value, ast.Tuple) else node.value)
        elif isinstance(node, (ast.List, ast.Tuple)):
            found.extend(e for e in node.elts if not isinstance(e, ast.Starred))
        out |= {s for s in map(_skeleton, found) if s}
    return out


def _origins() -> set[tuple[str, str]]:
    return {(r["origin_file"], r["origin_symbol"]) for r in PARTS}


def test_there_are_parts_and_all_five_computed_reasons_have_some() -> None:
    assert PARTS
    owners = {r["part_of"] for r in PARTS}
    assert {r["id"] for r in PARENTS} <= owners
    assert len(PARENTS) == 5


def test_every_sentence_in_each_origin_is_registered() -> None:
    for file, symbol in sorted(_origins()):
        registered = {
            r["template"] for r in PARTS if (r["origin_file"], r["origin_symbol"]) == (file, symbol)
        }
        assert _sentences(file, symbol) == registered, (file, symbol)


def test_every_part_belongs_to_a_computed_parent_of_its_own_code() -> None:
    by_id = {r["id"]: r for r in RAW["reasons"]}
    for r in PARTS:
        parent = by_id[r["part_of"]]
        assert parent["code"] == r["code"], r["id"]
        assert "expression" in parent, r["id"]
        assert "template" in r and "expression" not in r, r["id"]


def test_a_part_is_never_the_answer_to_a_whole_reason() -> None:
    reg = RuleRegister.load()
    for r in PARTS:
        sample = r["template"].replace("{}", "X1")
        found = reg.reason_id(r["code"], sample)
        assert found is None or found not in {p["id"] for p in PARTS}, r["id"]


def test_each_part_resolves_to_itself_from_its_own_text() -> None:
    reg = RuleRegister.load()
    for r in PARTS:
        sample = r["template"].replace("{}", "X1")
        assert reg.part_ids(r["code"], sample) == (r["id"],), r["id"]


def test_joined_sentences_resolve_in_order() -> None:
    reg = RuleRegister.load()
    text = "amount 0 must be a finite positive number; principal is empty"
    got = reg.part_ids("SHAPE", text)
    assert got is not None and len(got) == 2
    by_id = {r.id: r for r in reg.reasons.values()}
    assert [by_id[i].template for i in got] == [
        "amount {} must be a finite positive number",
        "{} is empty",
    ]


def test_a_sentence_that_holds_the_joiner_is_one_part() -> None:
    reg = RuleRegister.load()
    got = reg.part_ids("RAIL", "beneficiary is on-us; no interbank rail is needed")
    assert got is not None and len(got) == 1


def test_a_joined_rail_reason_with_a_clock_leg_resolves() -> None:
    reg = RuleRegister.load()
    text = "not an instant rail; FEDWIRE_CUTOFF: after the cutoff"
    got = reg.part_ids("RAIL", text)
    assert got is not None and len(got) == 2


def test_an_unknown_sentence_fails_closed() -> None:
    reg = RuleRegister.load()
    assert reg.part_ids("SHAPE", "the moon is made of cheese") is None
    assert reg.part_ids("SHAPE", "principal is empty; the moon is made of cheese") is None


def test_a_whole_fixed_reason_has_no_parts() -> None:
    reg = RuleRegister.load()
    assert reg.part_ids("AUTH", "maker and checker are one person (B7)") is None


def test_an_unregistered_code_has_no_parts() -> None:
    assert RuleRegister.load().part_ids("NOPE", "anything") is None


def test_a_part_that_names_no_computed_parent_is_refused(tmp_path: Path) -> None:
    from permutatio.errors import PermutatioError

    bad = json.loads(json.dumps(RAW))
    bad["reasons"].append({"id": "AUTH-99", "code": "AUTH", "template": "x", "part_of": "AUTH-01"})
    (tmp_path / "rules.json").write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(PermutatioError, match="not a computed reason"):
        RuleRegister.load(tmp_path)


def test_a_part_origin_function_exists() -> None:
    for r in PARTS:
        text = (ROOT / r["origin_file"]).read_text(encoding="utf-8")
        assert f"def {r['origin_symbol']}(" in text, r["id"]


# ---- the query layer and the graph ---------------------------------------------------------


def _store_with_decisions() -> object:
    from permutatio.ledger import EventStore

    store = EventStore()
    rows = [
        ("PAY-1", "SHAPE", "amount 0 must be a finite positive number; principal is empty"),
        ("PAY-2", "AUTH", "the standing instruction does not cover this principal"),
        ("PAY-3", "RAIL", "not an instant rail; FEDWIRE: after the cutoff"),
        ("PAY-4", "AUTH", "maker and checker are one person (B7)"),
    ]
    for i, (order, code, reason) in enumerate(rows):
        store.append(
            f"d{i}", "RELEASE_DECISION", {"order_id": order, "code": code, "reason": reason}
        )
    return store


def test_the_view_lists_each_sentence_in_order() -> None:
    from permutatio.ledger import EventStore
    from permutatio.query import QuerySession

    store = _store_with_decisions()
    assert isinstance(store, EventStore)
    rows = (
        QuerySession.snapshot(store)
        .run(
            "SELECT order_id, position, part_id, sentence FROM v_decision_reason_parts "
            "ORDER BY seq, position"
        )
        .rows
    )
    by_order: dict[str, list[tuple[int, str]]] = {}
    for order, pos, _part, sentence in rows:
        by_order.setdefault(order, []).append((pos, sentence))
    assert [s for _, s in by_order["PAY-1"]] == [
        "amount {} must be a finite positive number",
        "{} is empty",
    ]
    assert len(by_order["PAY-2"]) == 1 and len(by_order["PAY-3"]) == 2
    assert "PAY-4" not in by_order  # a whole fixed reason has no parts


def test_the_demo_day_has_no_computed_decision_so_the_example_is_empty() -> None:
    from permutatio.query import QuerySession, demo_day, example

    ex = example("decision-reason-parts")
    assert ex.expect_empty and ex.question.endswith("?")
    assert not QuerySession.snapshot(demo_day().store).run(ex.sql).rows


def test_the_graph_carries_the_parts() -> None:
    from permutatio import sparql

    res = sparql.run(sparql.example("reason-parts").sparql, max_rows=1000)
    assert len(res.rows) == len(PARTS)
    parents = {r[0] for r in res.rows}
    assert parents == {r["id"] for r in PARENTS}


def test_a_part_in_the_graph_points_at_its_parent_and_a_parent_has_a_joiner_or_none() -> None:
    from permutatio import sparql

    res = sparql.run("SELECT ?id ?j WHERE { ?r perm:reasonId ?id ; perm:joiner ?j }", max_rows=100)
    assert {r[0] for r in res.rows} == {r["id"] for r in PARENTS if "joiner" in r}
