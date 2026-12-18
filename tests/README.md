# Tests

One folder per build order, so every test traces back to the order that required it.

| Folder | Order | What it proves | State |
|---|---|---|---|
| `order_31/` | PERMUTATIO-31, the rule register | Every code the engine emits is registered and the reverse; a model quoting a rule must use its exact text; decisions join to their rules | Passing |
| `order_32/` | PERMUTATIO-32, FX quote validation | The negotiation leaves zero unvalidated handoffs; wrong or malformed quotes are refused by the host | Passing |
| `order_33/` | PERMUTATIO-33, RDF export and SPARQL | The graph reproduces the JSON sources exactly; both serializations agree; updates, SERVICE and FROM are refused | Passing |
| `order_34/` | PERMUTATIO-34, the reason register | Every reason the engine gives is registered and the reverse; a recorded text resolves to one entry; computed reasons name a real origin | Passing |
| `order_35/` | PERMUTATIO-35, payment views | Each view matches the raw events; cents are exact; the posting defect finder is empty on a good day and finds a cent out; views refuse writes | Passing |
| `order_36/` | PERMUTATIO-36, KYA events | Every KYA record is an event; no token, sealing key or public key is written; the seal chain links from the store alone; refused changes write nothing | Passing |
| `order_37/` | PERMUTATIO-37, reasons in RDF | Every reason is in the graph once, linked to its rule, with exactly the register's fields; the SPARQL counts match | Passing |
| `order_38/` | PERMUTATIO-38, four small items | Reason id quoting, SPARQL time cap, expiry as of a time, messages out and returns views | Passing |
| `order_39/` | PERMUTATIO-39, computed reason parts | Each origin's sentences equal the registered parts both ways; parts resolve in order and fail closed | Passing |
| `order_40/` | PERMUTATIO-40, KYA rules and reasons | Each control plane decision path records its registered reason; ids tie to kya.py both ways; the agent is still told only HOLD | Passing |
| `order_41/` | PERMUTATIO-41, staff assignments | Unassigned bank staff refused for call-backs and number changes; two people per client; maker-checker kept; revoke stays open | Passing |
| `order_42/` | PERMUTATIO-42, registry replica | Replica equals the live registry; as of a sequence; no secret; immutable; no decision module imports it | Passing |
| `order_43/` | PERMUTATIO-43, refusal alert policy | Each rule has a basis and a route; codes are registered; each threshold trips and re-arms as written; per agent; the agent hears only HOLD; an alert never disables | Passing |
| `order_44/` | PERMUTATIO-44, separate-channel notices | Two notices per breach; acknowledged once by bank staff only; overdue by severity; no secret; no agent-facing module imports the board; demo day view | Passing |
| `order_45/` | PERMUTATIO-45, key rotation (D24) | Policy; split custody; scheduled needs no person; event needs two; overlap; fail safe at expiry; rotator; replica; quiet window; demo day | Passing |
| `order_48b/` | PERMUTATIO-48b, signed approvals | Signed approvals bound to action, quarantine lift, escalation, authority views, PROV-O annotation | Passing |
| `order_48/` | PERMUTATIO-48a, authority and lifecycle fixes | Who may disable, absolute retired key deadline, four notice states, impossible acknowledgement time | Passing |
| `order_47/` | PERMUTATIO-47, agent control screen | Query view and replica agree on quarantine, the snapshot carries the control plane, the panel has no controls and no keys | Passing |
| `order_46/` | PERMUTATIO-46, red team fixes | No test directory of its own: cases were added in `order_44/` and `order_45/`, and fixtures in orders 19, 36, 42 and 43 moved to registered staff | Passing |
| `order_30/` | PERMUTATIO-30, the model-call record | Uncited, fabricated and out-of-scope citations are removed; output is retained exactly and tampering is detected; the review is repeatable | Passing |
| `order_29/` | PERMUTATIO-29, the query layer | Every write is refused; the real store is untouched; snapshots do not see later events; rows and time are capped; every example runs | Passing |
| `order_28/` | PERMUTATIO-28, revoking a beneficiary | One bank human can revoke; a client or agent cannot; an approved payment is held; reinstating needs a new call-back; replay keeps it | Passing |
| `order_27/` | PERMUTATIO-27, bank-side call-back | A client's treasurer cannot verify a beneficiary or change a number; two bank people can; the client still approves the payment | Passing |
| `order_26/` | PERMUTATIO-26, defaults on | The default engine holds an unverified beneficiary and loads the register (covered in `order_21`) | Passing |
| `order_25/` | PERMUTATIO-25, changes to the numbers on file | Two different humans, never an agent; a proposal is used once; the last number stays; replay keeps the register | Passing |
| `order_24/` | PERMUTATIO-24, call-back numbers on file | A number from the email or another client is refused; the register covers every client; the lab uses a number on file | Passing |
| `order_23/` | PERMUTATIO-23, the diverted-account demo | The changed account is held (`BENE`), one message sent until the call-back, two after; the command exits clean | Passing |
| `order_22/` | PERMUTATIO-22, the lab requires the call-back | A new supplier is held until a different human records the call-back; a second payment needs none; the same name on a new account is held; the record names the agent proposer and the human verifier | Passing |
| `order_21/` | PERMUTATIO-21, beneficiary verification | An agent can propose but never verify; the verifier is a different, entitled human with a call-back reference; changed account or name is a new beneficiary; an unverified beneficiary is held at release. One strict expected failure: the control is not on by default | Passing, one expected failure |
| `order_20/` | PERMUTATIO-20, signed results and unvalidated handoffs | A keyed worker must sign its result; replay across request and result is refused; a forged completion leaves the task open; failed source checks are held; an unchecked accepted result is an incident; the seal covers the flag | Passing |
| `order_19/` | PERMUTATIO-19, the enforced mandate | A task outside the mandate is BLOCK; an empty mandate blocks all; autonomy is A0 to A3 and matches the charter tiers; a change needs two different people and never an agent; history and the in-force mandate are kept | Passing |
| `order_18/` | PERMUTATIO-18, signed handoff requests for internal agents | A keyed agent must sign; any changed field, another key or a bare token is refused; BLOCK keeps precedence; key reuse refused. The real `ssh-keygen` round trip is skipped only where the tool is missing and never in CI | Passing |
| `order_17/` | PERMUTATIO-17, the Know Your Agent gaps | The charter register fields exist; revocation records a person and is terminal; out-of-mandate is BLOCK with a separate-channel notice and the agent learns no reason; the audit seal shows edits, deletions and truncation; refusal counts and the alert, with no invented threshold | Passing |
| `order_16/` | PERMUTATIO-16, the ontology foundation | Every core term in `data/ontology_core.json` names a code symbol or heading that exists; homonyms are declared; the checker refuses each way a term can be made up; the inventory script cites only real files. The Know Your Agent identity records the Operator (charter 8.8) | Passing |
| `order_0/` | PERMUTATIO-0, the books, the accounts and the clock | The seventeen must-fail tests (`test_order_0.py`) and the reservation invariants over random sequences (`test_properties.py`, 1,000 examples) | Passing |
| `ux_0/` | PERMUTATIO-UX-0, ATRIUM and PRAETORIUM | Simulator marker and non-affiliation on every page, no other bank's name, colours only from the Columbia tokens, WCAG 2.2 AA contrast in both themes, assistant without authority, snapshot equal to the engine | Passing |
| `order_1/` | PERMUTATIO-1, the messages, and ADR-002 | The eighteen must-fail tests (written before the build), the settlement-cycle tests and the demo day | Passing. Tests 12 and 12b validate every message type and the business header against the official ISO 20022 schemas (decision M1) |
| `order_1h/` | PERMUTATIO-1H, hardening | One acceptance test per review finding, checking exact movements on the intended accounts | Passing |
| `order_2/` | PERMUTATIO-2, where did it stop | Hops through the USD clearer and Fedwire; no Fed reference means chase the clearer, a Fed reference means the money left finally; refusals, suspense, restart and the live demo's two break points | Passing |
| `order_3/` | PERMUTATIO-3, rails and the rail gate | The register traces to its sources; rail choice by value date and finality, then cost, then speed; fail closed; named rails never swapped; six funding answers; replay; finality transitions; a 300-example property test | Passing |
| `order_4/` | PERMUTATIO-4, the sweep engine | Investment with evidence; forecast gates; two-person authority and agent changes; fund eligibility by segment, election and limits; redemption timing; pending redemptions are not cash; a 200-example property test | Passing |
| `order_5/` | PERMUTATIO-5, the release engine and the agent boundary | Approval bound to the exact order; people not accounts; agents without authority; mandates at the commit point; screening coverage; disclosure by audience; halt; crash at the commit point; a 150-example property test | Passing |
| `order_6/` | PERMUTATIO-6, the correspondent platform | Approval by senior management; no shell banks; nested banks; payable-through; RMA; transparency; daylight overdraft; periodic review; disabled legs; nostro reconciliation | Passing |
| `order_otel/` | PERMUTATIO-OTEL, tracing prototype | Tracing is off unless a test turns it on. With it on, the books match a run with it off, and one payment produces the span tree in the order. Not a control. | Prototype, for review |
| `reference/` | Reference data | Every operating window traces to a sourced, policy or labelled row in RAIL-HOURS, with matching cut-offs | Passing |
| `fixtures/messages/` | PERMUTATIO-1 | Synthetic ISO 20022 sample messages | Generated on demand by `uv run permutatio demo --out` |

Shared fixtures (a fresh event store, the reference data, funded synthetic accounts and a request factory) live in `conftest.py`.

## How expected failures work

Tests for an order that is not built yet are marked `xfail(strict=True)`. They run on every build and must fail. When the code makes one pass, CI turns red until its marker is removed. A finished capability therefore cannot hide behind "expected to fail", and an unfinished one cannot be reported as done.

## Rules every test follows

1. Assert the side effects, not only the answer: postings balanced per entity, nothing posted on a refusal, reservation state, events written, the same state after a restart or replay.
2. Synthetic data only, with `SIM-` identifiers and test BICs.
3. No network access.
4. Property tests run at least 1,000 examples.
