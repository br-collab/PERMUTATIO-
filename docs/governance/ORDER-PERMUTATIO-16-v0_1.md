# ORDER PERMUTATIO-16: the ontology foundation, v0.1

**Status:** ISSUED, first increment built. Bill's direction, 17 Dec 2026: "approved to proceed in build" (19:44 US Eastern), then "Also set it all up in the gh. Go direct into it as these builds are better contained there." (20:06).
**Source:** charter PERMUTATIO-POL-001 v0.12, Sections 8.3 (hard rules for agents), 8.5 (explainability), 8.8 (Know Your Agent), rules B18 and B31; `docs/governance/ORDER-TREASURY-ORCHESTRATION-DRAFT.md`.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## Acronyms

| Short form | Meaning |
|---|---|
| KYA | Know Your Agent, charter Section 8.8 |
| XAI | Explainable artificial intelligence, charter Section 8.5 |
| FIBO | Financial Industry Business Ontology, hosted by the Enterprise Data Management Council and standardized by the Object Management Group |
| OWL | Web Ontology Language |
| RDF | Resource Description Framework |
| SPARQL | The World Wide Web Consortium query language for RDF |
| SHACL | Shapes Constraint Language, for validating a graph |
| PROV-O | The World Wide Web Consortium provenance ontology |

## 0. The findings to read first

1. **Seven class names are defined in more than one module, and each pair is a different thing.** `Party` (three modules: `correspondent.py`, `escrow.py`, `messages/model.py`), `Kind` (`decisions.py`, `fx.py`), `Assessment` (`decisions.py`, `rails.py`), `Outcome` (`escrow.py`, `reservations.py`), `Hour` (`intraday.py`, `weekend.py`), `Reconciliation` (`messages/lab.py`, `recon.py`) and `Funding` (a dataclass in `payroll_chain.py`, an enum of the six funding answers in `rails.py`). An ontology that keyed on the bare name would merge them. This order keeps them apart and makes the test refuse an undeclared one.
2. **The Know Your Agent code implements part of charter 8.8.** The charter register has seven fields: Identity, Principal, Operator, Mandate, Model, Revocation, Evidence. `kya.Identity` has eight fields (instance, owner, principal, scope, role, version, mandate, expires). Operator had no field when this order was written (built in ORDER PERMUTATIO-17). Model was only a `version`. Revocation existed as behaviour (`Registry.disable`), not as a field. The charter says KYA signs with a registered key (8.8 rule 4); `kya.py` issues a host token. Signing appears to live in `signed_payment.py` (its tests generate ed25519 keys with `ssh-keygen`), which this order did not review. This may be intended for an offline first increment. Test `test_kya_identity_records_the_operator` recorded the Operator gap as a strict expected failure. ORDER PERMUTATIO-17 closed it and the marker is removed.
3. **Charter 8.2 to 8.8 and the code agree on two vocabularies.** The five authority tiers A0 to A4 (`release.Tier`) and the four dispositions PASS, HOLD, BLOCK, INDETERMINATE (`rails.Disposition`) match the charter exactly.
4. **Two registries exist.** `release.Directory` holds registered people and agents with their logins. `kya.Registry` holds agent instances with credentials. This order records both and does not judge whether they should be one.

## 1. The rule: three tiers, and nothing else

| Tier | What it is | What it must carry |
|---|---|---|
| 1 | Defined by an external standard, imported by its published identifier | `standard`, `identifier`, `source_url` and `retrieved_on`, recorded after a lookup in the standard's own published source |
| 2 | Defined by this repository | At least one source: a code symbol that exists (checked by parsing, not by line number) or a document heading that exists |
| 3 | Anything else | Not allowed. A term with no source is a defect |

No tier 1 term exists yet. None has been looked up in its published source. A mapping between tiers is a claim by the builder, labelled as such and open to challenge in the challenge register (rule B14).

## 2. What is built (first increment)

| Item | Where |
|---|---|
| 44 core terms: authority tier, dispositions, the KYA classes, mandate, standing instruction, order, decision record, model record, ledger, rail, segment, payment, the three parties, the orchestration desk and others | `data/ontology_core.json` |
| The source rule, the homonym rule and a checker that refuses each way a term can be made up (no source, missing file, missing symbol, missing heading, unknown tier, both symbol and heading, external term with no lookup record, undeclared homonym) | `tests/order_16/test_ontology_sources.py` |
| An inventory script that lists every class, field, enum member, constant and charter table row with its file and line, and the class names defined twice. Read only, nothing is imported or run | `scripts/ontology_inventory.py` (`uv run python scripts/ontology_inventory.py`) |

Line numbers in the inventory are informational. No test depends on one, so editing a file never breaks this order. Renaming or removing a cited symbol or heading does break it, on purpose.

## 3. External sources to look up before anything enters tier 1

Retrieved 17 Dec 2026 during planning. Nothing here is used yet.

| Candidate | What was confirmed | What is not confirmed |
|---|---|---|
| FIBO | Hosted by the Enterprise Data Management Council and standardized by the Object Management Group. Released quarterly. The Q1 2024 notes mention a business calendar concept in Financial Business and Commerce | Whether it covers payment messages, mandates or agent authority |
| ISO/TR 22126-2:2025 | A Technical Report (not an International Standard) on the ISO 20022 e-Repository in RDF and OWL, built around the auth.016 sample message | Fit to the pain, pacs and camt messages this repository uses |
| OpenTelemetry generative AI conventions | Status Development; moved to a separate repository | Stability. Not adopted. See the OTel order, which recommends dropping tracing |
| PROV-O, OWL-Time, SHACL, ODRL | Not looked up in this build | Everything. Listed so the lookup is not forgotten |

## 4. Not built, and why

| Item | Why not now |
|---|---|
| RDF export and SPARQL queries | Needs the curated terms first. The export is a regenerable projection of the event store, never a source of truth (rule B18) |
| Read only query views over the event store, with example output | Next increment. Example output will come from running the engine, never typed by hand |
| A model-call record in the event store, citation checking for model statements | Needs a model. Charter 8.5 already requires that an uncited claim is removed and that model output is retained as recorded |
| Orchestration acceptance gates 1 to 5 | They stay in the orchestration draft and keep their order |
| Any language model, network call or credential | None. The README promise of no network and no credential fields stands |

## 5. Owner decisions (proposed)

| Id | Question | This order's default |
|---|---|---|
| D20 | Seven class names are defined twice or three times. Rename them in code (a separate order), or only namespace them in the ontology? | Ontology only. No code is edited |
| D21 | Add an Operator field to `kya.Identity`, and what to call it? | Built in ORDER PERMUTATIO-17 under the charter's own word, `operator` |

## 6. Tests

`tests/order_16/test_ontology_sources.py`: all ten tests pass. The Operator test was a strict expected failure until ORDER PERMUTATIO-17 built the field, and its marker is now removed.
