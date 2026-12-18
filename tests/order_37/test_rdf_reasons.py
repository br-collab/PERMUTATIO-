"""ORDER PERMUTATIO-37: the registered reasons (ORDER 34) are in the RDF graph (ORDER 33).

SIMULATOR, NO REAL MONEY, NOT A BANK.

The graph already held the ontology terms and the rules. The reasons under each rule were
registered in ORDER 34 but not exported. This adds them, linked to their rule, and asks the
same questions in SPARQL. Nothing is invented: every triple is read from data/rules.json, and
each test compares the graph with that file read a second way.
"""

from __future__ import annotations

import json
from pathlib import Path

from rdflib import RDF, Graph, Literal, URIRef

from permutatio import ontology_rdf as rdf
from permutatio import sparql

DATA = Path(__file__).resolve().parents[2] / "data"
RULES = json.loads((DATA / "rules.json").read_text(encoding="utf-8"))
REASONS = RULES["reasons"]


def _iri(local: str) -> URIRef:
    return URIRef(rdf.NS + local)


def _g() -> Graph:
    g = Graph()
    g.parse(data=rdf.to_turtle(rdf.build()), format="turtle")
    return g


def test_every_reason_is_in_the_graph_once_and_linked_to_its_rule() -> None:
    g = _g()
    nodes = list(g.subjects(RDF.type, _iri("Reason")))
    assert len(nodes) == len(REASONS) == len(set(nodes)) >= 30
    for r in REASONS:
        node = _iri(f"reason-{r['id']}")
        assert (node, _iri("reasonId"), Literal(r["id"])) in g
        assert (node, _iri("ofRule"), _iri(f"rule-{r['code']}")) in g


def test_fixed_text_and_computed_reasons_carry_their_own_fields() -> None:
    g = _g()
    for r in REASONS:
        node = _iri(f"reason-{r['id']}")
        for key, pred in (
            ("disposition", "disposition"),
            ("template", "template"),
            ("expression", "expression"),
            ("origin", "origin"),
            ("origin_file", "originFile"),
            ("origin_symbol", "originSymbol"),
        ):
            has = (node, _iri(pred), None) in g
            assert has == (key in r), (r["id"], key)
            if key in r:
                assert (node, _iri(pred), Literal(r[key])) in g


def test_every_reason_points_at_a_rule_the_graph_holds() -> None:
    g = _g()
    for _, _, rule in g.triples((None, _iri("ofRule"), None)):
        assert (rule, RDF.type, _iri("Rule")) in g


def test_the_graph_without_reasons_still_builds() -> None:
    triples = rdf.build(
        core={"version": "V", "terms": []},
        rules={"version": "R", "rules": []},
    )
    assert not any(t[1].endswith("reasonId") for t in triples)


def test_the_counts_per_rule_match_the_register() -> None:
    rows = dict(sparql.run(sparql.example("reasons-per-rule").sparql).rows)
    want: dict[str, int] = {}
    for r in REASONS:
        want[r["code"]] = want.get(r["code"], 0) + 1
    assert rows == want


def test_the_computed_reasons_question_lists_exactly_the_computed_ones() -> None:
    rows = sparql.run(sparql.example("computed-reasons").sparql).rows
    want = {r["id"] for r in REASONS if "expression" in r}
    assert {row[0] for row in rows} == want
    assert all(row[3] for row in rows)  # each names its origin symbol


def test_a_reason_can_be_looked_up_with_its_rule_in_the_rules_own_words() -> None:
    res = sparql.run(
        'SELECT ?statement WHERE { ?r perm:reasonId "AUTH-08" ; perm:ofRule ?rule . '
        "?rule perm:statement ?statement }"
    )
    want = next(r["statement"] for r in RULES["rules"] if r["code"] == "AUTH")
    assert res.rows == ((want,),)


def test_a_reason_with_no_rule_is_found_by_the_defect_finder() -> None:
    ex = sparql.example("reasons-without-rule")
    assert ex.expect_empty
    assert sparql.run(ex.sparql).rows == ()
