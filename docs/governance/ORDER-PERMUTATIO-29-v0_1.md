# ORDER PERMUTATIO-29: a read-only query layer over the event store, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Approved the next steps" (21:55 US Eastern), after the recommendation to build the query layer with example output. It answers the original request: "ability to query and output the data with examples."
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.9 (the trajectory trace and the audit record); the event store (`permutatio/ledger.py`).
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## Acronyms

| Short form | Meaning |
|---|---|
| SQL | Structured Query Language, the standard language for asking questions of a table |
| JSON | JavaScript Object Notation, a text format for structured data |
| CSV | Comma-separated values, a text format for tables |

## 1. What it is

Every decision is an event in one SQLite table. `permutatio query` lets a person, an auditor or an agent ask questions of a synthetic day in SQL and see the answer as a table, JSON or CSV.

## 2. How it stays read only

| Control | How |
|---|---|
| A copy, not the store | The query runs on a snapshot (`serialize` and `deserialize`) of the event store. The real store is never opened for the query, and later events are not visible |
| SELECT only | The SQLite authorizer allows select, read, recursive and function actions and denies everything else (insert, update, delete, create, drop, attach, pragma). The connection is also set query-only. A text check on the first word is a third layer, not the only one |
| One statement | A second statement is refused |
| Functions | `load_extension` is denied |
| Limits | 1,000 rows (the result says when it cut) and a step limit that stops a runaway query |

## 3. The views

`v_events`, `v_release_decisions`, `v_why_held`, `v_approvals`, `v_beneficiary_events`, `v_callback_changes` and `v_model_calls` (added by ORDER 30). Each is a select over `events` with the JSON payload turned into columns. They add no facts.

## 4. Worked examples

`permutatio query --list` shows nine, each with a plain question and its SQL, run on a synthetic day that holds a payment for a changed account, a call-back, a change to a number on file, and a revocation. Examples: which payments are held and why (`why-held`), who verified each beneficiary on which number (`who-verified`), which beneficiaries an agent proposed and a human verified (`agent-proposed`), who changed a number and why (`number-changes`).

## 5. Tests

`tests/order_29/test_query_layer.py` (21 tests), written first. They cover eleven refused statements (including a second statement, an empty string, `load_extension` and `PRAGMA`), the real store left untouched, snapshot isolation, the row cap, the runaway query, the held-payment and beneficiary examples, every example returning rows, JSON and CSV output, the dash rule, and the command.

## 6. Still open

- The command runs on the synthetic demo day. Pointing it at a stored database file is a small extension that was not asked for.
- Views exist for release, approvals, beneficiaries and number changes. Payments, postings and the KYA register have no views yet.
- This is a table, not a graph. The ontology work (RDF and SPARQL export) is a separate order.
