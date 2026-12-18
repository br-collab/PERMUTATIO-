"""ORDER PERMUTATIO-38, item 2: a SPARQL question that runs too long is stopped.

SIMULATOR, NO REAL MONEY, NOT A BANK.

ORDER 33 left elapsed time unguarded. A question that joins the graph with itself many times
over is slow, and the engine has no clock of its own, so the query runs in a child process
that is killed at the cap. Nothing it did can outlive it.
"""

from __future__ import annotations

import time

import pytest

from permutatio import sparql

# Three unconstrained patterns joined, then sorted: the whole product must be built first.
_SLOW = "SELECT ?a WHERE { ?a ?b ?c . ?d ?e ?f . ?g ?h ?i } ORDER BY ?a"


def test_a_question_that_runs_too_long_is_refused() -> None:
    started = time.monotonic()
    with pytest.raises(sparql.SparqlRefused, match="longer than"):
        sparql.run(_SLOW, max_seconds=0.5)
    assert time.monotonic() - started < 10


def test_a_normal_question_still_answers_within_the_cap() -> None:
    result = sparql.run(sparql.example("tier-counts").sparql, max_seconds=30)
    assert result.rows and not result.truncated


def test_an_ask_still_answers() -> None:
    assert sparql.run("ASK { perm:ONT-001 a perm:Term }").rows == ((True,),)


def test_the_default_cap_is_ten_seconds() -> None:
    assert sparql.MAX_SECONDS == 10.0


def test_a_cap_that_is_not_positive_is_refused() -> None:
    with pytest.raises(sparql.SparqlRefused, match="positive"):
        sparql.run("ASK { ?s ?p ?o }", max_seconds=0)


def test_a_bad_question_is_still_refused_before_any_child_starts() -> None:
    with pytest.raises(sparql.SparqlRefused):
        sparql.run("DELETE WHERE { ?s ?p ?o }")


def test_the_row_cap_still_marks_truncation() -> None:
    result = sparql.run("SELECT ?s WHERE { ?s ?p ?o }", max_rows=3)
    assert len(result.rows) == 3 and result.truncated


def test_a_failure_inside_the_child_is_refused_not_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> object:
        raise RuntimeError("graph broke")

    monkeypatch.setattr(sparql, "graph", boom)
    with pytest.raises(sparql.SparqlRefused, match="graph broke"):
        sparql.run("ASK { ?s ?p ?o }")
