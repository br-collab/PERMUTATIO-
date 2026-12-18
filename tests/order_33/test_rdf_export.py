"""ORDER PERMUTATIO-33: the ontology and the rule register as RDF, with SPARQL questions.

SIMULATOR, NO REAL MONEY, NOT A BANK.

The export adds no facts. Every triple comes from data/ontology_core.json or data/rules.json,
and a test reads those files independently and compares. Only three outside vocabularies are
used: RDF, RDFS and the XML Schema integer datatype. No ontology term is invented or imported.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest
import rdflib
from rdflib import RDF, RDFS, Graph, Literal, URIRef
from rdflib.compare import isomorphic

from permutatio import ontology_rdf as rdf
from permutatio import sparql
from permutatio.query import to_csv, to_json, to_table

DATA = Path(__file__).resolve().parents[2] / "data"
CORE = json.loads((DATA / "ontology_core.json").read_text(encoding="utf-8"))
RULES = json.loads((DATA / "rules.json").read_text(encoding="utf-8"))
PERM = rdf.NS


def _g(fmt: str = "turtle") -> Graph:
    g = Graph()
    text = rdf.to_turtle(rdf.build()) if fmt == "turtle" else rdf.to_ntriples(rdf.build())
    g.parse(data=text, format=fmt)
    return g


def _iri(local: str) -> URIRef:
    return URIRef(PERM + local)


# ---- the export reproduces the source data ------------------------------------------------


def test_the_vocabulary_iris_are_the_published_ones() -> None:
    assert str(RDF) == rdf.RDF_NS
    assert str(RDFS) == rdf.RDFS_NS
    assert str(rdflib.XSD.integer) == rdf.XSD_INTEGER
    assert rdf.NS.startswith("https://permutatio.invalid/")  # .invalid never resolves


def test_every_term_appears_once_with_label_tier_and_kind() -> None:
    g = _g()
    terms = list(g.subjects(RDF.type, _iri("Term")))
    assert len(terms) == len(CORE["terms"]) == len(set(terms))
    for t in CORE["terms"]:
        node = _iri(t["id"])
        assert (node, RDFS.label, Literal(t["label"])) in g
        assert (node, _iri("tier"), Literal(t["tier"], datatype=rdflib.XSD.integer)) in g
        assert (node, _iri("kind"), Literal(t["kind"])) in g


def test_every_source_is_a_symbol_or_a_heading_and_nothing_else() -> None:
    g = _g()
    for t in CORE["terms"]:
        found = {str(o) for o in g.objects(_iri(t["id"]), _iri("source"))}
        assert len(found) == len(t["sources"])
        for i, src in enumerate(t["sources"], start=1):
            node = _iri(f"{t['id']}-source-{i}")
            assert str(node) in found
            assert (node, RDF.type, _iri("Source")) in g
            assert (node, _iri("file"), Literal(src["file"])) in g
            for key in ("symbol", "anchor"):
                has = (node, _iri(key), None) in g
                assert has == (key in src)
                if key in src:
                    assert (node, _iri(key), Literal(src[key])) in g


def test_homonyms_are_carried_never_merged() -> None:
    g = _g()
    for t in CORE["terms"]:
        got = {str(o) for o in g.objects(_iri(t["id"]), _iri("homonym"))}
        assert got == set(t["homonyms"])


def test_every_rule_appears_with_its_own_words() -> None:
    g = _g()
    assert len(list(g.subjects(RDF.type, _iri("Rule")))) == len(RULES["rules"])
    for r in RULES["rules"]:
        node = _iri(f"rule-{r['code']}")
        assert (node, _iri("code"), Literal(r["code"])) in g
        assert (node, _iri("statement"), Literal(r["statement"])) in g
        assert (node, _iri("charterReference"), Literal(r["charter"])) in g
        assert {str(o) for o in g.objects(node, _iri("disposition"))} == set(r["dispositions"])


def test_the_versions_and_the_marker_travel_with_the_graph() -> None:
    g = _g()
    node = _iri("ontology")
    assert (node, _iri("termsVersion"), Literal(CORE["version"])) in g
    assert (node, _iri("rulesVersion"), Literal(RULES["version"])) in g
    assert (node, _iri("marker"), Literal("SIMULATOR, NO REAL MONEY, NOT A BANK")) in g


def test_no_vocabulary_outside_the_three_published_and_our_own() -> None:
    g = _g()
    allowed = (PERM, rdf.RDF_NS, rdf.RDFS_NS, rdf.XSD_INTEGER)
    looked_up = {str(t["identifier"]) for t in CORE["terms"] if t["tier"] == 1}
    for s, p, o in g:
        for node in (s, p, o):
            if isinstance(node, URIRef):
                assert str(node).startswith(allowed) or str(node) in looked_up, node


# ---- the two serializations ---------------------------------------------------------------


def test_turtle_and_ntriples_are_the_same_graph() -> None:
    assert isomorphic(_g("turtle"), _g("nt"))
    assert len(_g()) == len(rdf.build())


def test_output_is_deterministic() -> None:
    assert rdf.to_turtle(rdf.build()) == rdf.to_turtle(rdf.build())
    assert rdf.to_ntriples(rdf.build()) == rdf.to_ntriples(rdf.build())


def test_the_marker_is_in_the_turtle_header() -> None:
    assert "SIMULATOR, NO REAL MONEY, NOT A BANK" in rdf.to_turtle(rdf.build()).splitlines()[0]


def test_awkward_text_survives_a_round_trip() -> None:
    awkward = 'say "hi"\\ and\nbreak\ttab \u00e9 \u2192 end'
    doc = {
        "version": "V",
        "terms": [
            {
                "id": "ONT-900",
                "tier": 2,
                "kind": "class",
                "label": awkward,
                "sources": [{"file": "a.py", "symbol": "A"}],
                "homonyms": [],
            }
        ],
    }
    triples = rdf.build(core=doc, rules={"version": "R", "rules": []})
    for fmt, text in (("turtle", rdf.to_turtle(triples)), ("nt", rdf.to_ntriples(triples))):
        g = Graph()
        g.parse(data=text, format=fmt)
        assert (_iri("ONT-900"), RDFS.label, Literal(awkward)) in g


def test_a_tier_one_term_carries_its_lookup_record() -> None:
    doc = {
        "version": "V",
        "terms": [
            {
                "id": "ONT-901",
                "tier": 1,
                "kind": "class",
                "label": "Ext",
                "standard": "Some standard",
                "identifier": "SS-1",
                "source_url": "https://example.invalid/ss",
                "retrieved_on": "2026-12-18",
                "sources": [],
                "homonyms": [],
            }
        ],
    }
    g = Graph()
    g.parse(
        data=rdf.to_turtle(rdf.build(core=doc, rules={"version": "R", "rules": []})),
        format="turtle",
    )
    node = _iri("ONT-901")
    assert (node, _iri("standard"), Literal("Some standard")) in g
    assert (node, _iri("identifier"), Literal("SS-1")) in g
    assert (node, _iri("sourceUrl"), Literal("https://example.invalid/ss")) in g
    assert (node, _iri("retrievedOn"), Literal("2026-12-18")) in g


def test_an_id_that_is_not_a_safe_name_is_refused() -> None:
    doc = {
        "version": "V",
        "terms": [
            {
                "id": "bad id>",
                "tier": 2,
                "kind": "class",
                "label": "x",
                "sources": [],
                "homonyms": [],
            }
        ],
    }
    with pytest.raises(rdf.ExportRefused):
        rdf.build(core=doc, rules={"version": "R", "rules": []})


# ---- SPARQL: read only, offline, bounded --------------------------------------------------


def test_every_worked_example_runs_and_the_defect_finders_find_nothing() -> None:
    assert len(sparql.EXAMPLES) >= 6
    for ex in sparql.EXAMPLES:
        result = sparql.run(ex.sparql)
        if ex.expect_empty:
            assert result.rows == (), ex.name
        else:
            assert result.rows, ex.name
        assert not result.truncated


def test_the_counts_match_the_data_files() -> None:
    by_tier = dict(sparql.run(sparql.example("tier-counts").sparql).rows)
    expected: dict[int, int] = {}
    for t in CORE["terms"]:
        expected[t["tier"]] = expected.get(t["tier"], 0) + 1
    assert by_tier == expected
    kinds: dict[str, int] = {}
    for t in CORE["terms"]:
        kinds[t["kind"]] = kinds.get(t["kind"], 0) + 1
    assert dict(sparql.run(sparql.example("terms-by-kind").sparql).rows) == kinds


def test_the_homonym_question_lists_exactly_the_declared_homonyms() -> None:
    rows = sparql.run(sparql.example("homonyms").sparql).rows
    declared = {(t["id"], h) for t in CORE["terms"] for h in t["homonyms"]}
    assert {(r[0].removeprefix("perm:"), r[1]) for r in rows} == declared


def test_rules_that_can_block_match_the_register() -> None:
    rows = sparql.run(sparql.example("rules-that-block").sparql).rows
    want = {r["code"] for r in RULES["rules"] if "BLOCK" in r["dispositions"]}
    assert {r[0] for r in rows} == want


def test_ask_and_a_user_query_work() -> None:
    assert sparql.run("ASK { perm:ONT-001 a perm:Term }").rows == ((True,),)
    res = sparql.run("SELECT ?l WHERE { perm:ONT-001 rdfs:label ?l }")
    assert res.columns == ("l",)
    assert res.rows == ((CORE["terms"][0]["label"],),)


@pytest.mark.parametrize(
    "text",
    [
        "INSERT DATA { perm:x perm:y perm:z }",
        "DELETE WHERE { ?s ?p ?o }",
        "CLEAR ALL",
        "LOAD <https://example.invalid/g>",
        "SELECT * WHERE { SERVICE <https://example.invalid/s> { ?s ?p ?o } }",
        "SELECT * WHERE { { ?a ?b ?c } UNION "
        "{ SERVICE SILENT <https://example.invalid/s> { ?s ?p ?o } } }",
        "SELECT * FROM <https://example.invalid/g> WHERE { ?s ?p ?o }",
        "SELECT * FROM NAMED <https://example.invalid/g> WHERE { ?s ?p ?o }",
        "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }",
        "DESCRIBE perm:ONT-001",
        "",
        "not sparql at all",
    ],
)
def test_anything_but_a_local_select_or_ask_is_refused(text: str) -> None:
    with pytest.raises(sparql.SparqlRefused):
        sparql.run(text)


def test_a_refused_query_changes_nothing() -> None:
    before = len(sparql.graph())
    with pytest.raises(sparql.SparqlRefused):
        sparql.run("INSERT DATA { perm:x perm:y perm:z }")
    assert len(sparql.graph()) == before == len(rdf.build())


def test_each_call_gets_its_own_copy_of_the_graph() -> None:
    a, b = sparql.graph(), sparql.graph()
    assert a is not b
    a.add((_iri("x"), _iri("y"), Literal("z")))
    assert (_iri("x"), _iri("y"), Literal("z")) not in sparql.graph()


def test_the_row_cap_stops_a_runaway_join_early() -> None:
    start = time.monotonic()
    res = sparql.run("SELECT ?a ?b WHERE { ?a ?p ?o . ?b ?q ?r }", max_rows=5)
    assert len(res.rows) == 5
    assert res.truncated
    assert time.monotonic() - start < 5


def test_results_format_like_the_sql_layer() -> None:
    res = sparql.run(sparql.example("tier-counts").sparql)
    assert "tier" in to_table(res)
    assert to_csv(res).splitlines()[0] == ",".join(res.columns)
    assert json.loads(to_json(res))["columns"] == list(res.columns)


def test_an_unknown_example_is_refused() -> None:
    with pytest.raises(sparql.SparqlRefused):
        sparql.example("nope")


def test_the_modules_make_no_network_call() -> None:
    for name in ("ontology_rdf.py", "sparql.py"):
        src = (Path(__file__).resolve().parents[2] / "permutatio" / name).read_text()
        assert not re.search(r"\b(urllib|requests|http\.client|socket)\b", src), name


# ---- the command line ---------------------------------------------------------------------


def test_cli_prints_the_ontology_and_answers_a_question(capsys: pytest.CaptureFixture[str]) -> None:
    from permutatio.cli import run_ontology, run_sparql

    assert run_ontology("turtle") == 0
    out = capsys.readouterr().out
    assert out.startswith("# SIMULATOR, NO REAL MONEY, NOT A BANK")
    g = Graph()
    g.parse(data=out, format="turtle")
    assert len(g) == len(rdf.build())

    assert run_sparql("tier-counts", None, "table", False) == 0
    assert "terms" in capsys.readouterr().out
    assert run_sparql(None, None, "table", True) == 0
    assert "homonyms" in capsys.readouterr().out


def test_cli_refuses_an_update_with_a_nonzero_code(capsys: pytest.CaptureFixture[str]) -> None:
    from permutatio.cli import run_sparql

    assert run_sparql(None, "DELETE WHERE { ?s ?p ?o }", "table", False) == 2
    assert capsys.readouterr().out.startswith("Refused:")
    assert run_sparql(None, None, "table", False) == 2
