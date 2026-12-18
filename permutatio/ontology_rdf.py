"""The ontology and the rule register as RDF (ORDER PERMUTATIO-33).

SIMULATOR, NO REAL MONEY, NOT A BANK.

``data/ontology_core.json`` (ORDER 16) and ``data/rules.json`` (ORDER 31) are the source of
truth. This module only restates them as RDF triples, so a standard tool can read them and
SPARQL can ask questions of them. It adds no fact and invents no ontology term.

Vocabulary, kept deliberately small:

- ``rdf:type``, ``rdfs:Class`` and ``rdfs:label`` from the W3C RDF and RDF Schema
  recommendations (RDF Schema 1.1, 25 February 2014), and the XML Schema integer datatype;
- our own names under ``https://permutatio.invalid/ontology#``. The ``.invalid`` top level
  domain never resolves, so these IRIs name things without claiming a web address.

Two PROV-O terms (``prov:SoftwareAgent`` and ``prov:actedOnBehalfOf``) are tier 1 terms with
their lookup record (ORDER 48b). Their IRIs appear only as the object of ``externalIri``, and a
repository term points to them through a mapping that says it is a builder claim. No other
outside ontology (FIBO and the rest) is imported. Importing one is a tier 1 act under ORDER 16
and needs its own lookup record first.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from permutatio.errors import PermutatioError
from permutatio.refdata import DEFAULT_DATA_DIR

MARKER = "SIMULATOR, NO REAL MONEY, NOT A BANK"
MAPPING_STATUS = "builder claim, open to challenge (rule B14)"
NS = "https://permutatio.invalid/ontology#"
RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
RDFS_NS = "http://www.w3.org/2000/01/rdf-schema#"
XSD_INTEGER = "http://www.w3.org/2001/XMLSchema#integer"

RDF_TYPE = RDF_NS + "type"
RDFS_CLASS = RDFS_NS + "Class"
RDFS_LABEL = RDFS_NS + "label"

# A node is ("iri", text), ("str", text) or ("int", number).
Node = tuple[str, str | int]
Triple = tuple[str, str, Node]

_SAFE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_PN_LOCAL = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")
_TIER1_FIELDS = (
    ("standard", "standard"),
    ("identifier", "identifier"),
    ("source_url", "sourceUrl"),
    ("retrieved_on", "retrievedOn"),
)


class ExportRefused(PermutatioError):
    """The data cannot be exported without guessing, so nothing is exported."""


def _p(local: str) -> str:
    return NS + local


def _safe(name: object, what: str) -> str:
    if not isinstance(name, str) or _SAFE_NAME.fullmatch(name) is None:
        raise ExportRefused(f"{what} {name!r} is not a plain name and cannot become an IRI")
    return name


def _read(name: str, data_dir: Path) -> dict[str, Any]:
    doc: dict[str, Any] = json.loads((data_dir / name).read_text(encoding="utf-8"))
    return doc


def build(
    core: dict[str, Any] | None = None,
    rules: dict[str, Any] | None = None,
    data_dir: Path = DEFAULT_DATA_DIR,
) -> list[Triple]:
    """Every triple, unique and in a fixed order."""
    core = core if core is not None else _read("ontology_core.json", data_dir)
    rules = rules if rules is not None else _read("rules.json", data_dir)
    out: set[Triple] = set()

    def add(s: str, p: str, o: Node) -> None:
        out.add((s, p, o))

    for cls, label in (
        ("Ontology", "Ontology release"),
        ("Term", "Ontology term"),
        ("Source", "Source of a term"),
        ("Rule", "Release engine rule"),
        ("Reason", "Reason the release engine gives under a rule"),
        ("Mapping", "Claim that a repository term corresponds to an external term"),
    ):
        add(_p(cls), RDF_TYPE, ("iri", RDFS_CLASS))
        add(_p(cls), RDFS_LABEL, ("str", label))

    root = _p("ontology")
    add(root, RDF_TYPE, ("iri", _p("Ontology")))
    add(root, _p("termsVersion"), ("str", str(core["version"])))
    add(root, _p("rulesVersion"), ("str", str(rules["version"])))
    add(root, _p("marker"), ("str", MARKER))

    for term in core["terms"]:
        tid = _safe(term["id"], "term id")
        node = _p(tid)
        add(node, RDF_TYPE, ("iri", _p("Term")))
        add(node, RDFS_LABEL, ("str", term["label"]))
        add(node, _p("tier"), ("int", int(term["tier"])))
        add(node, _p("kind"), ("str", term["kind"]))
        for key, pred in _TIER1_FIELDS:
            if key in term:
                add(node, _p(pred), ("str", str(term[key])))
        if term["tier"] == 1 and str(term["identifier"]).startswith("http"):
            add(node, _p("externalIri"), ("iri", str(term["identifier"])))
        for i, m in enumerate(term.get("maps_to", []), start=1):
            mnode = _p(f"{tid}-map-{i}")
            add(node, _p("mapping"), ("iri", mnode))
            add(mnode, RDF_TYPE, ("iri", _p("Mapping")))
            add(mnode, _p("mapsTo"), ("iri", _p(_safe(m["term"], "term id"))))
            add(mnode, _p("claim"), ("str", m["claim"]))
            add(mnode, _p("status"), ("str", MAPPING_STATUS))
        for h in term.get("homonyms", []):
            add(node, _p("homonym"), ("str", h))
        for i, src in enumerate(term.get("sources", []), start=1):
            snode = _p(f"{tid}-source-{i}")
            add(node, _p("source"), ("iri", snode))
            add(snode, RDF_TYPE, ("iri", _p("Source")))
            add(snode, _p("file"), ("str", src["file"]))
            for key in ("symbol", "anchor"):
                if key in src:
                    add(snode, _p(key), ("str", src[key]))

    for rule in rules["rules"]:
        code = _safe(rule["code"], "rule code")
        node = _p(f"rule-{code}")
        add(node, RDF_TYPE, ("iri", _p("Rule")))
        add(node, _p("code"), ("str", code))
        add(node, _p("statement"), ("str", rule["statement"]))
        add(node, _p("charterReference"), ("str", rule["charter"]))
        add(node, _p("family"), ("str", rule.get("family", "release")))
        for d in rule["dispositions"]:
            add(node, _p("disposition"), ("str", d))

    for reason in rules.get("reasons", []):
        rid = _safe(reason["id"], "reason id")
        code = _safe(reason["code"], "reason code")
        node = _p(f"reason-{rid}")
        add(node, RDF_TYPE, ("iri", _p("Reason")))
        add(node, _p("reasonId"), ("str", rid))
        add(node, _p("ofRule"), ("iri", _p(f"rule-{code}")))
        for key, pred in (
            ("disposition", "disposition"),
            ("template", "template"),
            ("expression", "expression"),
            ("origin", "origin"),
            ("origin_file", "originFile"),
            ("origin_symbol", "originSymbol"),
            ("joiner", "joiner"),
        ):
            if key in reason:
                add(node, _p(pred), ("str", str(reason[key])))
        if "part_of" in reason:
            add(node, _p("partOf"), ("iri", _p(f"reason-{_safe(reason['part_of'], 'reason id')}")))

    return sorted(out, key=_sort_key)


def _sort_key(t: Triple) -> tuple[str, str, str, str]:
    s, p, o = t
    return (s, p, o[0], str(o[1]).zfill(12) if o[0] == "int" else str(o[1]))


_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r", "\t": "\\t"}


def _escape(text: str) -> str:
    out = []
    for ch in text:
        if ch in _ESCAPES:
            out.append(_ESCAPES[ch])
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    return "".join(out)


def _literal(node: Node) -> str:
    kind, value = node
    if kind == "int":
        return f'"{value}"^^<{XSD_INTEGER}>'
    return f'"{_escape(str(value))}"'


def to_ntriples(triples: list[Triple]) -> str:
    """One triple per line. The simplest form, and the one to diff."""
    lines = []
    for s, p, o in triples:
        obj = f"<{o[1]}>" if o[0] == "iri" else _literal(o)
        lines.append(f"<{s}> <{p}> {obj} .")
    return "\n".join(lines) + "\n"


_PREFIXES = (
    ("perm", NS),
    ("rdf", RDF_NS),
    ("rdfs", RDFS_NS),
    ("xsd", "http://www.w3.org/2001/XMLSchema#"),
)


def _name(iri: str) -> str:
    for prefix, ns in _PREFIXES:
        if iri.startswith(ns) and _PN_LOCAL.fullmatch(iri[len(ns) :]):
            return f"{prefix}:{iri[len(ns) :]}"
    return f"<{iri}>"


def _turtle_object(node: Node) -> str:
    kind, value = node
    if kind == "iri":
        return _name(str(value))
    if kind == "int":
        return f'"{value}"^^xsd:integer'
    return f'"{_escape(str(value))}"'


def to_turtle(triples: list[Triple]) -> str:
    """Turtle, grouped by subject, for people to read."""
    lines = [f"# {MARKER}"]
    lines += [f"@prefix {p}: <{ns}> ." for p, ns in _PREFIXES]
    by_subject: dict[str, list[tuple[str, Node]]] = {}
    for s, p, o in triples:
        by_subject.setdefault(s, []).append((p, o))
    for s in sorted(by_subject):
        lines.append("")
        items = sorted(
            by_subject[s], key=lambda po: (po[0] != RDF_TYPE, po[0], _sort_key((s, *po))[2:])
        )
        parts = [f"    {'a' if p == RDF_TYPE else _name(p)} {_turtle_object(o)}" for p, o in items]
        lines.append(_name(s))
        lines.append(" ;\n".join(parts) + " .")
    return "\n".join(lines) + "\n"
