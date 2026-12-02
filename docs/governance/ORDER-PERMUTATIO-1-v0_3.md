# ORDER PERMUTATIO-1: the messages, v0.3

**Status:** ISSUED for build. Bill approved the draft, including decisions M1 to M5 as recommended, on 1 Dec 2026, 23:19 US Eastern.
**Version history:** v0.1 drafted 1 Dec 2026. v0.2 issued on approval; text unchanged apart from status. v0.3, 2 Dec 2026: ADR-002 folded in as WP9 (decision V2), and the as-built record added (Section 10).
**Build status:** BUILT on 2 Dec 2026, except test 12 (schema validation), which waits for the official schema files (decision M1). Bill's message of 2 Dec 2026 at 07:28 ("Approved to build with Python") was taken as approving ADR-002 decisions V1 to V3 as recommended, since the build was to include them; overturn here if that reading was wrong.
**Drafted:** 012330R DEC 26 (Tue 1 Dec 2026, 23:30 US Eastern).
**Author:** Claude. **Builder:** Claude. **Merges:** automated once CI is green (standing instruction from Bill, 1 Dec 2026). **Verifies:** Claude.
**Governing document:** PERMUTATIO-POL-001 v0.12, especially rules B4 (position states), B14 (simulator marker), B17 (double entry), B18 (append-only record), B20 (payment and obligation identity, no replacement while unresolved), B22 (deterministic decisions).
**Depends on:** PERMUTATIO-0 (books, accounts, clock) and PERMUTATIO-UX-0 Phase A (screens that this order feeds).
**Test folder:** `tests/order_1/` holds the must-fail tests of Section 6, written before the build and marked as strict expected failures until the code exists.

## Acronyms

| Short form | Meaning |
|---|---|
| ISO 20022 | The international standard for financial messages (XML based) |
| XML, XSD | Extensible Markup Language, and XML Schema Definition (the file that defines a valid message) |
| `pain` | Payments initiation: messages between a client and its bank |
| `pacs` | Payments clearing and settlement: messages between banks |
| `camt` | Cash management: statements, notifications, cancellations and investigations |
| `head.001` | Business Application Header, the envelope that names sender, receiver and message |
| CBPR+ | Cross-Border Payments and Reporting Plus, Swift's usage guidelines for ISO 20022 cross-border payments |
| UETR | Unique end-to-end transaction reference, a UUID that follows a payment across every bank |
| UUID | Universally unique identifier |
| BIC | Business Identifier Code (ISO 9362), the code that identifies a bank |
| IBAN | International Bank Account Number |
| ACSC, RJCT, PDNG | ISO 20022 status codes: settlement completed, rejected, pending |

## 1. Why this order comes next

PERMUTATIO-0 can reserve money but cannot yet move it. A reservation goes "in flight" and the ledger does not change; nothing settles; nothing comes back. Every real payment state change arrives as a message, and message identity is how a bank avoids paying twice. This order makes payments travel: the client instructs, the bank sends, the street answers (or does not), and the books follow the answers, never the hopes.

It also closes the gap PRAETORIUM shows today under "what this picture cannot see": **settlement postings not built**.

## 2. Hard limits (carried from PERMUTATIO-0)

1. Synthetic data only. No real account numbers, BICs, IBANs, names or identifiers.
2. **Synthetic BICs are test BICs.** The second character of the location code is `0`, which marks a test BIC rather than one used on the live network (ISO 9362 convention). Any BIC whose location code does not follow this is refused by the simulator.
3. No network access to any payment system, bank or market infrastructure. The "street" is a scripted responder inside the simulator.
4. No credentials. No language model and no agents in this order.
5. Every message carries the simulator marker (Section 4, WP2).
6. Documents and code comments: no em dashes or en dashes; acronyms spelled out on first use.

## 3. Market facts this order relies on (verified 1 Dec 2026)

| Fact | Status | Source |
|---|---|---|
| The Fedwire Funds Service moved to ISO 20022 on 14 July 2025 | Verified | Federal Reserve Financial Services, ISO 20022 announcements (July 2025) |
| Swift's coexistence of legacy MT and ISO 20022 for cross-border payments ended in November 2025 | Verified | Swift, "ISO 20022 bytes: the journey continues" |
| Cross-border postal addresses move to structured or hybrid only; Swift accepted a community request (August 2026) to extend the structured-address migration, so the 14 November 2026 date no longer holds and the new date must be confirmed | Verified that it was extended; new date not yet confirmed | Swift, same page and its SR2026 statement banner |
| A BIC whose location code has `0` as second character is a test BIC | Verified (convention) | ISO 9362 summary |
| T2 (euro), CHAPS (sterling) and CHIPS already run ISO 20022 | Believed true, **verify before build** | Operator sites to be cited in v0.2 |
| Exact message versions in current CBPR+ and Fedwire usage guidelines | **Verify before build** (Decision M2) | Swift MyStandards, Fedwire ISO 20022 implementation centre |

## 4. Scope

### WP1. The message model

Typed, immutable domain objects (not raw XML) for the messages a payment's life needs:

| Message | Direction | What it does here |
|---|---|---|
| `pain.001` | client to bank | Instruct a credit transfer |
| `pain.002` | bank to client | Tell the client the instruction's status |
| `pacs.008` | bank to bank | Customer credit transfer |
| `pacs.009` (including the cover variant) | bank to bank | Bank-to-bank transfer, and cover for a `pacs.008` sent direct |
| `pacs.002` | bank to bank | Status: accepted, settled (ACSC), rejected (RJCT), pending (PDNG) |
| `pacs.004` | bank to bank | Return of funds already settled |
| `camt.056` | bank to bank | Request to cancel a payment |
| `camt.029` | bank to bank | Answer to that request (cancelled, or not) |
| `camt.054` | bank to client | Debit or credit notification per posting |
| `camt.053` | bank to client | End-of-day statement |
| `head.001` | envelope | Business Application Header on every bank-to-bank message (Decision M4) |

### WP2. Render, parse and validate

1. Render each object to XML and parse it back with the Python standard library.
2. Validate every rendered message against the official ISO 20022 schema for its pinned version (Decision M1).
3. The simulator marker travels inside every message, in supplementary data and in the message identifier prefix `SIM`, so an exported message can never be mistaken for a real one.

### WP3. Identity and duplicates (rule B20)

1. Every payment carries one UETR (UUID version 4), one end-to-end identifier and one obligation identifier, from the client's `pain.001` to the last `camt.054`.
2. A repeated message identifier from the same sender, or a second `pacs.008` with a UETR already sent, is a duplicate: recorded, never processed twice, never posted twice.
3. Messages that arrive out of order (a `pacs.002` before the send it answers is recorded) are held as orphans and applied when their match appears.

### WP4. The lifecycle drives the books

Each message moves a reservation and the ledger together, in one transaction:

| Event | Reservation | Ledger |
|---|---|---|
| `pacs.008` sent | RESERVED to IN_FLIGHT | RESERVED to IN_FLIGHT on the client account |
| `pacs.002` ACSC | IN_FLIGHT to SETTLED | Client debited, settlement or nostro account credited, balanced per entity |
| `pacs.002` RJCT | IN_FLIGHT to RELEASED | IN_FLIGHT back to SETTLED_CASH, only for that payment |
| No status by the rail's deadline (from `route_status()`) | IN_FLIGHT to UNRESOLVED | Stays IN_FLIGHT; never available |
| `camt.056` sent, `camt.029` says cancelled | UNRESOLVED to RESOLVED_NOT_EXECUTED **only with two-person approval**; the message is evidence, not authority | Released after approval |
| ACSC arrives after a cancellation request | SETTLED wins; the cancellation is marked failed | Settled once; no release |
| `pacs.004` return | New credit linked to the original UETR | Client credited once; an unmatched return goes to suspense as an exception |

### WP5. The street responder

A deterministic, seeded responder plays the other banks and market infrastructures: accept and settle, reject with a reason code, stay silent, settle late after a cancellation request, return days later, deliver twice, deliver out of order. Every scenario is named and replayable.

### WP6. Client reporting

1. A `camt.054` for every posting on a client account.
2. A `camt.053` at end of day per account: opening balance plus entries equals closing balance, and the closing balance equals the ledger to the cent. Any difference is a break, raised, never hidden.

### WP7. Data quality, failing closed

1. Postal addresses must be structured (Decision M5). Unstructured address lines are refused.
2. An amount with more decimals than its currency allows is refused, never rounded.
3. If mapping a field would truncate or drop information (for example remittance text longer than the target field), the message is refused, not cut.
4. Character set limits from the pinned usage guidelines are enforced on render.

### WP8. Feed the screens

Export lifecycle events into the UI snapshot so ATRIUM **Cases** and **Search** and PRAETORIUM **Exceptions** run on message history instead of sample data (UX-0 Phase B).

### WP9. Value dates and settlement cycles (from ADR-002, decision V2)

1. Settlement cycles are versioned reference data per product and market, with effective dates. T+0 is cycle 0.
2. One value-date function returns a business day on every calendar involved, and fails closed.
3. Every posting carries a value date as well as its booking time; positions can be read as of any value date (the cash ladder). Money arriving with a future value date is not available until that date.
4. Two-leg settlement (PvP, DvP) posts every leg or none.

## 5. Out of scope (later orders)

Rail-specific gates and scheme rules, sanctions and fraud screening, FX execution, sweeps and the forecasting model, agents and the release engine, the correspondent platform, any real network.

## 6. Tests that must fail on a naive build (and pass here)

Each test asserts the outcome and its side effects: postings balanced per entity, no posting on refusal, reservation state correct, event written, the same state after replay.

1. A `pain.001` repeated with the same message identifier from the same sender is processed once.
2. A second `pacs.008` with a UETR already sent is refused as a duplicate; nothing posts twice.
3. A `pacs.002` RJCT releases only that payment's reservation.
4. A `pacs.002` ACSC posts settlement balanced within each entity and moves the money out of IN_FLIGHT.
5. No status by the rail's deadline makes the payment UNRESOLVED; the funds stay unavailable and a replacement is refused.
6. A `camt.029` confirming cancellation does not resolve the payment by itself; resolution needs two different people.
7. ACSC after a cancellation request: settled once, cancellation marked failed, no release.
8. A `pacs.004` return credits the client once, linked to the original UETR; an unmatched return goes to suspense as an exception.
9. A message with an unstructured postal address is refused.
10. An amount with too many decimals for its currency is refused, not rounded.
11. A mapping that would truncate remittance information is refused, not truncated.
12. Every rendered message validates against its pinned schema.
13. Parsing a rendered message gives back the same object (property test, 1,000 examples).
14. A `camt.053` closing balance equals opening plus entries and equals the ledger; a deliberate mismatch is raised as a break.
15. A `pacs.002` that arrives before its send is recorded is held, then applied once.
16. A BIC that is not a test BIC is refused by the simulator.
17. Every rendered message carries the simulator marker.
18. Replaying the message log rebuilds the same reservations, postings and statuses as the live run.

## 7. Acceptance

- All Section 6 tests pass in CI and their expected-failure markers are removed (a passing test still marked as expected to fail breaks the build).
- Property tests run at least 1,000 examples.
- The README's "built" and "not built" lists match the code, and PRAETORIUM no longer lists settlement postings as a gap.

## 8. Decisions for Bill

| ID | Decision | Recommendation |
|---|---|---|
| M1 | Validate against the official ISO 20022 schemas, adding `lxml` as a development-only dependency (the runtime stays dependency free) | Approve. Without schema validation, "valid ISO 20022" is a claim, not a fact |
| M2 | Pin message versions to the current CBPR+ and Fedwire usage guidelines, verified from their published sources before build | Approve. Claude confirms the versions and cites them in v0.2 |
| M3 | No IBANs. Accounts use proprietary `SIM-` identifiers inside the standard's "other" account field | Approve. A well-formed synthetic IBAN can collide with a real account; a `SIM-` identifier cannot |
| M4 | Every bank-to-bank message carries a Business Application Header | Approve. It is how real networks name sender and receiver, and duplicate detection uses it |
| M5 | Structured postal addresses only, stricter than the market's hybrid option | Approve. Simpler, and it is where the market is going |

## 9. Tests added by WP9

19. A trade the day before a holiday in one currency only gets a value date that is a business day in both.
20. The EU and UK securities cycle changes from T+2 to T+1 on 11 October 2027 by data alone.
21. T+0, T+1 and T+2 run through one function; a property test (1,000 examples) always lands on a joint business day.
22. A two-leg settlement with one bad leg posts nothing.
23. Cash with a future value date is not available today.
24. The cash ladder equals settled cash plus every posting dated on or before each day.

## 10. As built (2 Dec 2026)

| Item | Where | State |
|---|---|---|
| Message model, render and parse (WP1, WP2, WP7) | `permutatio/messages/model.py` | Built. Versions pinned in `VERSIONS`, still to be confirmed (M2) |
| Identity, duplicates, orphans (WP3) | `permutatio/messages/lab.py` | Built |
| Lifecycle drives the books (WP4) | `permutatio/messages/lab.py`, `permutatio/reservations.py` | Built. Reservation transitions now move the money between position states in the same transaction, and IN_FLIGHT to RELEASED is allowed for a definitive rejection only |
| Street responder (WP5) | `permutatio/messages/lab.py` | Built: settle, reject, silence, late settlement after cancellation, returns, duplicates, early status |
| Client reporting (WP6) | `permutatio/messages/lab.py` | Built: `camt.053` and `camt.054`, reconciled to the ledger |
| Feed the screens (WP8) | | Not yet: the screens still read the PERMUTATIO-0 snapshot. Next, with UX-0 Phase B |
| Value dates and cycles (WP9) | `permutatio/settlement.py`, `data/settlement_cycles.json`, `permutatio/ledger.py` | Built |
| Demo day | `permutatio/cli.py`, `.github/workflows/demo-day.yml` | Built |
| Tests | `tests/order_1/` | All 18 order tests pass. Test 12 now validates `pacs.008`, `pacs.002` and the header against the official schemas; test 12b (every message type) is a strict expected failure until the remaining schema files arrive. WP9 tests 19 to 24 and the demo test pass |
| Schema validation (M1, partial; decision A of 2 Dec 2026, 07:47) | `permutatio/messages/schema.py`, `schemas/iso20022/` | Built for `pacs.008.001.14`, `pacs.002.001.16`, `head.001.001.04`, using the files held in Project Atreides. Versions moved from `.08`, `.10` and `.02` to match those files; confirming them against CBPR+ and Fedwire guidelines remains open (M2) |
| Schema validation (M1, complete; 2 Dec 2026, 10:33) | `permutatio/messages/model.py`, `schemas/iso20022/` | The six remaining schema files, downloaded by Bill from the ISO 20022 catalogue, are pinned with hashes. `pain.001` moved to `.13`, `pacs.004` to `.15`, `camt.056` to `.12`, `camt.029` to `.14`, `camt.054` and `camt.053` to `.14`. Making them validate required real structure: group headers, payment information and debtor agent in `pain.001`, case assignments in `camt.056` and `camt.029`, typed opening and closing balances, entry status and bank transaction code in `camt.053` and `camt.054`. Test 12b passes and is no longer an expected failure |

**Limits of this build, stated plainly:**
- The lab runs one entity and currency (Talvane Bank, N.A., USD) against a scripted street. Cross-currency and multi-entity message flows come with the rails and FX orders.
- The XML follows ISO 20022 element names for the main paths but is not yet proven against the official schemas.
- The simulator marker travels in supplementary data and an XML comment, which a real network would not carry; that is deliberate.
