# ORDER PERMUTATIO-37: the registered reasons are in the RDF graph, v0.1

**Status:** ISSUED and built. Bill's direction, 18 Dec 2026: "N4xt" (05:07 US Eastern). I read it as "Next", a typing slip, and took the smallest open item that closes a gap I had listed: ORDER 34 not reaching the graph from ORDER 33.
**Source:** ORDER PERMUTATIO-33 (RDF export), ORDER PERMUTATIO-34 (the reason register).
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. What changed

`data/rules.json` holds 32 reasons under the nine rules (ORDER 34). The RDF export now carries them:

| Added | Where |
|---|---|
| A class `perm:Reason`, and per reason: `reasonId`, `ofRule` (a link to its rule), and where present `disposition`, `template`, `expression`, `origin`, `originFile`, `originSymbol` | `permutatio/ontology_rdf.py` |
| Three SPARQL examples: `reasons-per-rule`, `computed-reasons`, and the defect finder `reasons-without-rule` (none is healthy) | `permutatio/sparql.py` |

Nothing is invented: every triple is read from `rules.json`. The vocabulary is unchanged: RDF, RDF Schema and the integer type from ORDER 33, plus our own names under the `.invalid` namespace. A rules document without a `reasons` list still builds.

SPARQL now has ten worked examples (ORDER 33 listed seven).

## 2. Tests

`tests/order_37/` (8 cases): every reason appears once and links to its rule; each reason carries exactly the fields it has in the register; every link points at a rule the graph holds; a document without reasons builds; counts per rule match the register; the computed reasons question lists exactly the computed ones with their origin; a reason can be joined to its rule's own words; the defect finder is empty.

## 3. Not done

- KYA events (ORDER 36) are runtime records, not definitions, so they are not in this graph. They are queryable in SQL.
- The model-call check (ORDER 30) still takes a rule code, not a reason id.
- The texts the five computed origins produce are not registered one by one (ORDER 34 section 4).
