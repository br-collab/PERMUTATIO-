"""ORDER PERMUTATIO-16: every core ontology term names a real source, homonyms are declared.

SIMULATOR, NO REAL MONEY, NOT A BANK.

The curated terms live in `data/ontology_core.json`. A term is tier 2 (defined by this
repository) and must cite a code symbol or a document heading that exists, or tier 1
(defined by an external standard) and must carry the record of its lookup. The checker
is itself tested to refuse each way a term can be made up.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
import importlib.util
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "ontology_core.json"
TIER1_FIELDS = ("standard", "identifier", "source_url", "retrieved_on")

Term = dict[str, Any]


def _load() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(DATA.read_text(encoding="utf-8"))
    return data


def _class_homes() -> dict[str, set[str]]:
    homes: dict[str, set[str]] = defaultdict(set)
    for path in sorted((ROOT / "permutatio").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.ClassDef):
                homes[node.name].add(rel)
    return homes


def _symbol_exists(file: Path, symbol: str) -> bool:
    tree = ast.parse(file.read_text(encoding="utf-8"))
    top, _, member = symbol.partition(".")
    for node in tree.body:
        names: list[str] = []
        if isinstance(node, ast.ClassDef | ast.FunctionDef):
            names = [node.name]
        elif isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names = [node.target.id]
        if top not in names:
            continue
        if not member:
            return True
        if isinstance(node, ast.ClassDef):
            return any(_defines(item, member) for item in node.body)
    return False


def _defines(item: ast.stmt, name: str) -> bool:
    if isinstance(item, ast.Assign):
        return any(isinstance(t, ast.Name) and t.id == name for t in item.targets)
    return (
        isinstance(item, ast.AnnAssign)
        and isinstance(item.target, ast.Name)
        and item.target.id == name
    )


def _anchor_exists(file: Path, anchor: str) -> bool:
    return any(line.strip().startswith(anchor) for line in file.read_text("utf-8").splitlines())


def check_term(term: Term) -> list[str]:
    """Every way this term breaks the source rule. Empty means it passes."""
    problems: list[str] = []
    tier = term.get("tier")
    if tier not in (1, 2):
        return [f"tier must be 1 or 2, got {tier!r}"]
    if tier == 1:
        problems += [f"tier 1 term lacks {f}" for f in TIER1_FIELDS if not term.get(f)]
        return problems
    sources = term.get("sources") or []
    if not sources:
        return ["tier 2 term has no source"]
    expected: set[str] = set()
    for source in sources:
        file = ROOT / source.get("file", "")
        if not source.get("file") or not file.is_file():
            problems.append(f"source file missing: {source.get('file')!r}")
            continue
        symbol, anchor = source.get("symbol"), source.get("anchor")
        if bool(symbol) == bool(anchor):
            problems.append(f"source needs exactly one of symbol or anchor: {source}")
        elif symbol and not _symbol_exists(file, symbol):
            problems.append(f"symbol not found: {source['file']}:{symbol}")
        elif anchor and not _anchor_exists(file, anchor):
            problems.append(f"heading not found: {source['file']}: {anchor}")
        if symbol and "." not in symbol:
            homes = _class_homes().get(symbol, set())
            expected |= {f"{f}:{symbol}" for f in homes if f != source["file"]}
    declared = set(term.get("homonyms") or [])
    if declared != expected:
        problems.append(f"homonyms declared {sorted(declared)} but the code has {sorted(expected)}")
    return problems


def test_every_core_term_has_a_real_source() -> None:
    terms = _load()["terms"]
    assert len(terms) >= 40
    failures = {t["id"]: check_term(t) for t in terms if check_term(t)}
    assert failures == {}


def test_ids_and_labels_are_unique() -> None:
    terms = _load()["terms"]
    assert len({t["id"] for t in terms}) == len(terms)
    assert len({t["label"] for t in terms}) == len(terms)


def test_the_data_file_is_marked_and_typed() -> None:
    data = _load()
    assert "SIMULATOR, NO REAL MONEY, NOT A BANK" in data["note"]
    assert data["source_type"] == "internal_policy"
    assert set(data["tier_definitions"]) == {"1", "2"}


def _good_tier2() -> Term:
    return {
        "id": "ONT-X",
        "tier": 2,
        "label": "Tier",
        "sources": [{"file": "permutatio/release.py", "symbol": "Tier"}],
        "homonyms": [],
    }


def test_the_checker_accepts_a_sourced_term_and_a_looked_up_external_term() -> None:
    assert check_term(_good_tier2()) == []
    external = {
        "tier": 1,
        "label": "x",
        "standard": "a published standard",
        "identifier": "its published identifier",
        "source_url": "https://example.org/standard",
        "retrieved_on": "2026-12-17",
    }
    assert check_term(external) == []


def _mutations() -> dict[str, Term]:
    out: dict[str, Term] = {}
    t = _good_tier2()
    t["sources"] = []
    out["no source"] = t
    t = _good_tier2()
    t["sources"] = [{"file": "permutatio/nothing_here.py", "symbol": "Tier"}]
    out["file does not exist"] = t
    t = _good_tier2()
    t["sources"] = [{"file": "permutatio/release.py", "symbol": "NoSuchThing"}]
    out["symbol does not exist"] = t
    t = _good_tier2()
    t["sources"] = [{"file": "README.md", "anchor": "## A heading nobody wrote"}]
    out["heading does not exist"] = t
    t = _good_tier2()
    t["tier"] = 3
    out["unknown tier"] = t
    t = _good_tier2()
    t["sources"] = [{"file": "permutatio/release.py", "symbol": "Tier", "anchor": "# x"}]
    out["both symbol and anchor"] = t
    out["external term with no lookup record"] = {"tier": 1, "label": "x"}
    t = _good_tier2()
    t["sources"] = [{"file": "permutatio/messages/model.py", "symbol": "Party"}]
    out["undeclared homonym"] = t
    return out


@pytest.mark.parametrize("name", list(_mutations()))
def test_the_checker_refuses_a_made_up_term(name: str) -> None:
    assert check_term(copy.deepcopy(_mutations()[name])) != []


def test_the_inventory_script_cites_only_files_that_exist() -> None:
    spec = importlib.util.spec_from_file_location(
        "ontology_inventory", ROOT / "scripts" / "ontology_inventory.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rows = module.inventory(ROOT)
    assert len(rows) > 1000
    for row in rows:
        file, _, line = row["source"].rpartition(":")
        assert (ROOT / file).is_file(), row
        assert int(line) >= 1, row
    homes = module.homonyms(ROOT)
    assert {"Party", "Kind", "Funding"} <= set(homes)


@pytest.mark.xfail(
    strict=True,
    reason="Charter 8.8 lists Operator in the register (who runs the agent, and where). "
    "kya.Identity has no such field yet. Proposed name, owner decision D21.",
)
def test_kya_identity_records_the_operator() -> None:
    from permutatio.kya import Identity

    assert "operator" in {f.name for f in dataclasses.fields(Identity)}
