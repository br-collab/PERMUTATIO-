"""Ask the ontology and the rule register questions in SPARQL (ORDER PERMUTATIO-33).

SIMULATOR, NO REAL MONEY, NOT A BANK.

The graph is built in memory from ``data/ontology_core.json`` and ``data/rules.json`` (see
``ontology_rdf``) and read back through a Turtle parse, so what is queried is what the export
writes. Five guards keep a question a question:

- only SELECT and ASK run; an update, CONSTRUCT or DESCRIBE is refused;
- a SERVICE clause (a call to another server) is refused, and so is FROM or FROM NAMED
  (which makes the engine fetch a web address), so no query can reach the network;
- every call gets its own fresh graph, so nothing a query does can outlive it;
- rows are read one at a time and the read stops at the cap;
- time is capped (ORDER 38): the question runs in a child process that is killed at
  ``MAX_SECONDS``, because the engine has no clock of its own to interrupt.
"""

from __future__ import annotations

import itertools
import multiprocessing
from dataclasses import dataclass
from typing import Any

from rdflib import Graph, Literal, URIRef
from rdflib.plugins.sparql import prepareQuery
from rdflib.plugins.sparql.parserutils import CompValue

from permutatio import ontology_rdf as rdf
from permutatio.query import MAX_ROWS, QueryResult

_NAMESPACES = {
    "perm": rdf.NS,
    "rdf": rdf.RDF_NS,
    "rdfs": rdf.RDFS_NS,
    "xsd": "http://www.w3.org/2001/XMLSchema#",
}


class SparqlRefused(Exception):
    """The query was not run: it is not a plain local read."""


@dataclass(frozen=True)
class SparqlExample:
    name: str
    question: str
    sparql: str
    expect_empty: bool = False  # a defect finder: no rows is the healthy answer


EXAMPLES: tuple[SparqlExample, ...] = (
    SparqlExample(
        "tier-counts",
        "How many terms are there at each tier?",
        "SELECT ?tier (COUNT(?t) AS ?terms)\n"
        "WHERE { ?t a perm:Term ; perm:tier ?tier }\n"
        "GROUP BY ?tier ORDER BY ?tier",
    ),
    SparqlExample(
        "terms-by-kind",
        "How many terms are there of each kind?",
        "SELECT ?kind (COUNT(?t) AS ?terms)\n"
        "WHERE { ?t a perm:Term ; perm:kind ?kind }\n"
        "GROUP BY ?kind ORDER BY DESC(?terms) ?kind",
    ),
    SparqlExample(
        "term-sources",
        "Where in the code or the charter is each term defined?",
        "SELECT ?label ?file ?symbol ?anchor\n"
        "WHERE { ?t a perm:Term ; rdfs:label ?label ; perm:source ?s .\n"
        "        ?s perm:file ?file .\n"
        "        OPTIONAL { ?s perm:symbol ?symbol }\n"
        "        OPTIONAL { ?s perm:anchor ?anchor } }\n"
        "ORDER BY ?label ?file",
    ),
    SparqlExample(
        "homonyms",
        "Which class names are defined in more than one module?",
        "SELECT ?term ?homonym WHERE { ?term perm:homonym ?homonym }\nORDER BY ?term ?homonym",
    ),
    SparqlExample(
        "rules-that-block",
        "Which release rules can block a payment, in their own words?",
        "SELECT ?code ?statement\n"
        'WHERE { ?r a perm:Rule ; perm:code ?code ; perm:disposition "BLOCK" ;\n'
        "        perm:statement ?statement }\n"
        "ORDER BY ?code",
    ),
    SparqlExample(
        "rules-citing-no-section",
        "Which rules cite no charter section of their own?",
        "SELECT ?code ?charter\n"
        "WHERE { ?r a perm:Rule ; perm:code ?code ; perm:charterReference ?charter .\n"
        '        FILTER(CONTAINS(?charter, "none cited")\n'
        '               || CONTAINS(?charter, "no other section")) }\n'
        "ORDER BY ?code",
    ),
    SparqlExample(
        "reasons-per-rule",
        "How many reasons does each release rule give?",
        "SELECT ?code (COUNT(?reason) AS ?reasons)\n"
        "WHERE { ?reason a perm:Reason ; perm:ofRule ?rule . ?rule perm:code ?code }\n"
        "GROUP BY ?code ORDER BY ?code",
    ),
    SparqlExample(
        "computed-reasons",
        "Which reasons are computed elsewhere, and from which function?",
        "SELECT ?id ?code ?expression ?symbol\n"
        "WHERE { ?r a perm:Reason ; perm:reasonId ?id ; perm:expression ?expression ;\n"
        "        perm:originSymbol ?symbol ; perm:ofRule ?rule . ?rule perm:code ?code }\n"
        "ORDER BY ?id",
    ),
    SparqlExample(
        "kya-rules",
        "Which rules govern agents, and where does the charter state them?",
        "SELECT ?code ?charter ?statement\n"
        "WHERE { ?r a perm:Rule ; perm:code ?code ; perm:family 'kya' ;\n"
        "        perm:charterReference ?charter ; perm:statement ?statement }\n"
        "ORDER BY ?code",
    ),
    SparqlExample(
        "reason-parts",
        "Which registered sentences is each computed reason made of?",
        "SELECT ?parent ?part ?template\n"
        "WHERE { ?p a perm:Reason ; perm:reasonId ?part ; perm:template ?template ;\n"
        "        perm:partOf ?r . ?r perm:reasonId ?parent }\n"
        "ORDER BY ?parent ?part",
    ),
    SparqlExample(
        "reasons-without-rule",
        "Is any reason attached to a rule the register lacks? (None is the healthy answer.)",
        "SELECT ?id\n"
        "WHERE { ?r a perm:Reason ; perm:reasonId ?id .\n"
        "        FILTER NOT EXISTS { ?r perm:ofRule ?rule . ?rule a perm:Rule } }\n"
        "ORDER BY ?id",
        expect_empty=True,
    ),
    SparqlExample(
        "terms-without-source",
        "Is any term made up: no source and no lookup record? (None is the healthy answer.)",
        "SELECT ?term ?label\n"
        "WHERE { ?term a perm:Term ; rdfs:label ?label .\n"
        "        FILTER NOT EXISTS { ?term perm:source ?s }\n"
        "        FILTER NOT EXISTS { ?term perm:retrievedOn ?d } }\n"
        "ORDER BY ?term",
        expect_empty=True,
    ),
)


def example(name: str) -> SparqlExample:
    for ex in EXAMPLES:
        if ex.name == name:
            return ex
    raise SparqlRefused(f"no worked example named {name!r}")


def graph() -> Graph:
    """A fresh graph of the export. Each call builds its own."""
    g = Graph()
    g.parse(data=rdf.to_turtle(rdf.build()), format="turtle")
    return g


def _reaches_another_server(node: object) -> bool:
    if isinstance(node, CompValue):
        if node.name == "ServiceGraphPattern":
            return True
        return any(_reaches_another_server(v) for v in node.values())
    if isinstance(node, (list, tuple, set, frozenset)):
        return any(_reaches_another_server(v) for v in node)
    return False


def _py(term: Any) -> Any:
    if term is None:
        return None
    if isinstance(term, URIRef):
        text = str(term)
        return "perm:" + text[len(rdf.NS) :] if text.startswith(rdf.NS) else text
    if isinstance(term, Literal):
        value = term.toPython()
        return value if isinstance(value, (int, bool)) else str(term)
    return str(term)


MAX_SECONDS = 10.0


def _check(text: str) -> tuple[Any, str]:
    """Parse and vet one question. Returns the prepared query and its kind, or refuses."""
    if not text.strip():
        raise SparqlRefused("an empty query")
    try:
        prepared = prepareQuery(text, initNs=_NAMESPACES)
    except Exception as exc:  # the parser raises several kinds; all mean "not a query"
        raise SparqlRefused(f"not a SPARQL query (updates are not accepted): {exc}") from exc
    algebra = prepared.algebra
    if algebra.name not in ("SelectQuery", "AskQuery"):
        raise SparqlRefused(f"only SELECT and ASK are accepted, not {algebra.name}")
    if algebra.get("datasetClause"):
        raise SparqlRefused("FROM and FROM NAMED are refused: they would fetch a web address")
    if _reaches_another_server(algebra):
        raise SparqlRefused("SERVICE is refused: a query never leaves this machine")
    return prepared, str(algebra.name)


def _answer(text: str, max_rows: int) -> QueryResult:
    """Run an already vetted question against a fresh graph (in the child process)."""
    prepared, kind = _check(text)
    result = graph().query(prepared)
    if kind == "AskQuery":
        return QueryResult(("ask",), ((bool(result.askAnswer),),), False)
    columns = tuple(str(v) for v in (result.vars or ()))
    rows: list[tuple[Any, ...]] = []
    for row in itertools.islice(iter(result), max_rows + 1):
        rows.append(tuple(_py(v) for v in row))  # type: ignore[union-attr]
    return QueryResult(columns, tuple(rows[:max_rows]), len(rows) > max_rows)


def _child(conn: Any, text: str, max_rows: int) -> None:
    try:
        conn.send(("ok", _answer(text, max_rows)))
    except SparqlRefused as exc:
        conn.send(("refused", str(exc)))
    except Exception as exc:  # anything else is reported, never swallowed
        conn.send(("refused", f"the question failed: {exc}"))
    finally:
        conn.close()


def run(text: str, *, max_rows: int = MAX_ROWS, max_seconds: float = MAX_SECONDS) -> QueryResult:
    """Run one local SELECT or ASK. Anything else raises ``SparqlRefused``.

    The question is vetted here first, then runs in a child process that is killed after
    ``max_seconds`` (ORDER 38).
    """
    if max_seconds <= 0:
        raise SparqlRefused("the time cap must be positive")
    _check(text)
    method = "fork" if "fork" in multiprocessing.get_all_start_methods() else "spawn"
    ctx: Any = multiprocessing.get_context(method)
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_child, args=(child, text, max_rows), daemon=True)
    proc.start()
    child.close()
    try:
        if not parent.poll(max_seconds):
            raise SparqlRefused(
                f"the question ran longer than {max_seconds:g} seconds and was stopped"
            )
        try:
            status, value = parent.recv()
        except EOFError as exc:
            raise SparqlRefused("the question ended without an answer") from exc
    finally:
        if proc.is_alive():
            proc.kill()
        proc.join()
        parent.close()
    if status != "ok":
        raise SparqlRefused(str(value))
    if not isinstance(value, QueryResult):
        raise SparqlRefused("the question returned something other than an answer")
    return value
