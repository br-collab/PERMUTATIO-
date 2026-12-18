# ORDER PERMUTATIO-33: the ontology and the rule register as RDF, with SPARQL questions, v0.1

**Status:** ISSUED and built. Bill's direction, 18 Dec 2026: "approved next step" (04:25 US Eastern), the second of the two steps approved at 22:15 on 17 Dec.
**Source:** ORDER PERMUTATIO-16 (the ontology and its three tiers), ORDER PERMUTATIO-31 (the rule register), charter PERMUTATIO-POL-001 v0.12 Section 8.5 (explainability).
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## Acronyms

| Short form | Meaning |
|---|---|
| RDF | Resource Description Framework, the World Wide Web Consortium (W3C) graph data model |
| RDFS | RDF Schema, the W3C vocabulary for describing RDF classes and labels |
| SPARQL | The W3C query language for RDF |
| XSD | XML Schema datatypes |
| IRI | Internationalized Resource Identifier |

## 1. What it is

`permutatio/ontology_rdf.py` restates `data/ontology_core.json` (44 terms) and `data/rules.json` (9 rules) as RDF triples, in Turtle (for reading) or N-Triples (for diffing). `permutatio/sparql.py` builds the same graph in memory and answers SELECT and ASK questions over it. The JSON files stay the source of truth. The export adds no fact.

| Command | What it does |
|---|---|
| `permutatio ontology [--format turtle\|ntriples]` | Prints the graph |
| `permutatio sparql --list` | Lists seven worked questions |
| `permutatio sparql --example NAME` | Runs one |
| `permutatio sparql --query "SELECT ..."` | Runs your own (prefixes `perm:`, `rdf:`, `rdfs:`, `xsd:` are predeclared) |

SPARQL needs the optional library rdflib (`pip install "permutatio[rdf]"`). The export itself needs nothing beyond the standard library.

## 2. Vocabulary: three outside terms and nothing invented

| Used | Source | Lookup |
|---|---|---|
| `rdf:type` (namespace `http://www.w3.org/1999/02/22-rdf-syntax-ns#`) | W3C RDF | Namespace confirmed in the RDF Schema 1.1 text |
| `rdfs:Class`, `rdfs:label` (namespace `http://www.w3.org/2000/01/rdf-schema#`) | RDF Schema 1.1, W3C Recommendation, 25 February 2014 | Looked up 18 Dec 2026 at w3.org/tr/rdf-schema (sections 2.2 and 3.6) |
| `xsd:integer` | XML Schema datatypes | Checked against the rdflib constant in a test, not looked up in the W3C text |

Everything else is our own, under `https://permutatio.invalid/ontology#`. The `.invalid` top level domain is reserved so it never resolves: the names identify, they do not claim a web address. Our names: classes `Ontology`, `Term`, `Source`, `Rule`; properties `tier`, `kind`, `source`, `file`, `symbol`, `anchor`, `homonym`, `code`, `statement`, `charterReference`, `disposition`, `termsVersion`, `rulesVersion`, `marker`, and for a future tier 1 term `standard`, `identifier`, `sourceUrl`, `retrievedOn`.

No outside ontology (FIBO, PROV-O, OWL-Time, SHACL, ODRL) is imported. Each is a tier 1 act under ORDER 16 and needs its own lookup record first. That is still not done.

## 3. The guards on a question

| Guard | How |
|---|---|
| Only SELECT and ASK | The parsed query form is checked. INSERT, DELETE, CLEAR, LOAD, CONSTRUCT and DESCRIBE are refused |
| No network | SERVICE (anywhere in the query, including inside UNION) and FROM or FROM NAMED are refused, because each makes the engine contact another address |
| No lasting change | Every call builds its own graph from the export |
| Row cap | Rows are read one at a time and the read stops at 1,000 (the SQL layer's cap), so a runaway join returns early |

Not guarded: elapsed time. The graph is a few hundred triples. A question that joins it with itself many times over would be slow, not harmful. The SQL layer (ORDER 29) does cap steps.

## 4. Tests

`tests/order_33/` (38 cases): every term, source, homonym and rule in the JSON files appears in the graph with its own words; Turtle and N-Triples parse to the same graph; output is deterministic; awkward text (quotes, backslashes, newlines, accents) survives a round trip; a tier 1 term carries its lookup record; an id that is not a plain name is refused; only the three outside vocabularies appear; the seven examples run and the defect finder (`terms-without-source`) returns nothing; counts match the data files; updates, SERVICE, FROM and CONSTRUCT are refused; the row cap stops a cross join early; neither module imports a network library.

## 5. Not done

- The graph describes the ontology and rules. It does not yet hold events, payments or KYA records, so a person cannot ask SPARQL what happened on a day (the SQL layer does that).
- No SHACL validation of the graph, and no mapping to an external ontology. Both are tier 1 work that needs lookups first.
- No time cap on SPARQL (section 3).
