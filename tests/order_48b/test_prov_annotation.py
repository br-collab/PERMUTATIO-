"""ORDER PERMUTATIO-48b part 1: PROV-O as annotation only (tier 1 under ORDER 16).

SIMULATOR, NO REAL MONEY, NOT A BANK.

Two PROV-O terms enter tier 1 with their lookup record. A repository term maps to them as a
labelled builder claim. Nothing else is imported, and the authority interval stays our own.
"""

from __future__ import annotations

import json

from rdflib import Graph, Literal, URIRef

from permutatio import ontology_rdf as rdf
from permutatio.refdata import DEFAULT_DATA_DIR

CORE = json.loads((DEFAULT_DATA_DIR / "ontology_core.json").read_text("utf-8"))
PERM = rdf.NS
PROV = "http://www.w3.org/ns/prov#"
TIER1 = [t for t in CORE["terms"] if t["tier"] == 1]


def _graph() -> Graph:
    g = Graph()
    g.parse(data=rdf.to_turtle(rdf.build()), format="turtle")
    return g


def test_exactly_two_prov_terms_are_tier_one_each_with_a_full_lookup_record() -> None:
    assert sorted(t["identifier"] for t in TIER1) == [
        PROV + "SoftwareAgent",
        PROV + "actedOnBehalfOf",
    ]
    for t in TIER1:
        assert t["source_url"].startswith("https://www.w3.org/ns/prov")
        assert t["retrieved_on"] == "2026-12-18"
        assert "PROV" in t["standard"]


def test_the_lookup_record_states_only_what_the_page_stated() -> None:
    by_id = {t["identifier"].rsplit("#", 1)[1]: t for t in TIER1}
    note = by_id["actedOnBehalfOf"]["lookup_note"]
    assert "domain and range were not stated" in note
    assert "authority" in by_id["actedOnBehalfOf"]["definition_paraphrase"]


def test_a_repository_term_maps_to_them_as_a_labelled_claim_never_as_a_merge() -> None:
    identity = next(t for t in CORE["terms"] if t["id"] == "ONT-007")
    targets = {m["term"] for m in identity["maps_to"]}
    assert targets == {t["id"] for t in TIER1}
    assert all(next(t for t in CORE["terms"] if t["id"] == x)["tier"] == 1 for x in targets)
    g = _graph()
    claims = list(g.subjects(URIRef(PERM + "status"), Literal(rdf.MAPPING_STATUS)))
    assert len(claims) == 2


def test_the_only_outside_iris_are_the_two_prov_identifiers_and_only_as_a_pointer() -> None:
    g = _graph()
    allowed = (PERM, rdf.RDF_NS, rdf.RDFS_NS, rdf.XSD_INTEGER)
    outside = set()
    for s, p, o in g:
        for node in (s, p, o):
            if isinstance(node, URIRef) and not str(node).startswith(allowed):
                outside.add((str(node), str(p)))
    assert {iri for iri, _ in outside} == {t["identifier"] for t in TIER1}
    assert {pred for _, pred in outside} == {PERM + "externalIri"}


def test_the_authority_interval_is_our_own_term_not_a_prov_one() -> None:
    labels = " ".join(t["label"].lower() for t in CORE["terms"] if t["tier"] == 2)
    assert "approval" in labels and "valid" in labels
    assert not any("valid" in t["label"].lower() for t in TIER1)
