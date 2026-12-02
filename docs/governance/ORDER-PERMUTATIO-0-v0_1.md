# ORDER PERMUTATIO-0: the books, the accounts and the clock, v0.1

**Status:** ISSUED for build. Bill approved charter Annex G as written on 1 Dec 2026, 22:31 US Eastern.
**Issued:** 012250R DEC 26 (Tue 1 Dec 2026, 22:50 US Eastern).
**Author:** Claude. **Builder:** Bill assigns. **Merges:** Bill. **Verifies:** Claude.
**Governing document:** PERMUTATIO-POL-001 v0.12, especially rules B1, B4, B12, B15, B17, B18, B20, B22, B23, B28 and Annex G.

## Acronyms

| Short form | Meaning |
|---|---|
| PERMUTATIO | Project PERMUTATIO, the payments, liquidity and correspondent banking simulator |
| DDA | Demand deposit account |
| LMNC | Large Multinational Corporate |
| CI | Continuous integration (the automated checks on every change) |
| UTC | Coordinated Universal Time |

## 1. Why this order comes first

Every later order (messages, rails, sweeps, agents, portal) posts to the ledger, reserves against it, and asks the calendar whether a deadline is still open. If the books, the account model or the clock are wrong, every control built on top inherits the error. So this order builds them first, with no agents and no language model.

## 2. Hard limits

1. **New private repository**, separate from Aureon. Working name `PERMUTATIO` (Bill may rename). No dependency on Aureon, Atreides or cannae-kernel; patterns may be re-implemented, not imported.
2. **Synthetic data only.** Fictional entities and clients from Annex E1 and G1. No real account numbers, BICs, IBANs, names or identifiers. Synthetic identifiers use a reserved namespace (for example a `SIM-` prefix).
3. **No network access to any payment system, bank, fund or market data source.** Nothing is sent anywhere.
4. **No credentials.** No production credential fields exist in the code.
5. **No language model and no agents in this order.** Rules code only.
6. **Every output and export carries the simulator marker** (rule B14): "SIMULATOR, NO REAL MONEY, NOT A BANK."
7. Do not push to `main`. Branch, pull request, Bill merges.
8. Documents and code comments: no em dashes or en dashes; acronyms spelled out on first use.

## 3. Stack

Python 3.12, `uv` for environments, `pytest` and `hypothesis` (property-based tests), `decimal.Decimal` for every amount (never floats), timezone-aware datetimes stored in UTC with the source time zone recorded. Persistence: SQLite for v0.1 behind a repository interface, so it can be replaced later without changing the domain code.

## 4. Scope

### WP1. Repository skeleton and CI

- Layout: `permutatio/` (domain code), `data/` (reference data as versioned files), `tests/`, `docs/`.
- CI runs on every pull request: lint, type check (strict), unit and property tests, and a check that no file contains an em or en dash.
- `README.md` states plainly: simulator, synthetic, no real money, not a bank; what is built and what is not.

### WP2. Reference data as data (rules B12, B15, B28)

Versioned data files, each record carrying source type, version and effective date:
1. **Entities** (Annex E1 and G1): Talvane Bank, N.A.; Talvane Bank Europe S.A.; Talvane Bank UK Limited; Tokyo Branch (disabled); Talvane Bank (Schweiz) AG (disabled); Talvane Securities LLC; Talvane Asset Management LLC; Talvane Asset Management (Ireland) Limited; Talvane Fund Services LLC; Shannonvale Depositary Limited.
2. **Role matrix** (Annex G1) as a lookup: product and corridor to contracting entity, deposit debtor, FX counterparty, settlement participant, distributor, fund manager, custodian or depositary, and register operator. **Empty or disabled combinations return DISABLED**, and any route with a disabled product on any leg is refused.
3. **Segments and ceilings** (Annex E3 and G2): per-payment ceilings, per-client-group outstanding limits, platform cap rule, aggregation keys and window, conversion age (15 minutes) and rounding direction (against release).
4. **Fictional clients** for the demo paths (Annex E1), with group hierarchy for Orvane Industries Group.

### WP3. The clock: calendars and operating windows (rule B4)

1. Holiday calendars and operating windows for every simulated rail in USD, EUR and GBP (Annex G1 enabled rows), each entry sourced and dated. Where a public source cannot be confirmed, the entry is marked UNVERIFIED and treated as **closed** (fail closed).
2. JPY and CHF calendars exist only as disabled placeholders.
3. Fund dealing schedules for the modelled funds (synthetic, labelled).
4. CLS pay-in and settlement windows as a synthetic, labelled profile.
5. **One function answers "is this deadline still reachable"** for a whole route (client cut-off, participant, correspondent, CLS pay-in, fund dealing), returning REACHABLE, NOT_REACHABLE or UNRESOLVED (any unknown deadline). Nothing else in the code computes deadlines.

### WP4. The ledger (rules B4, B17, B18, B29)

1. **Double entry, separate books per legal entity.** Every posting balances within its entity. Inter-entity postings are allowed only for pairs listed as permitted (intra-group nostro and vostro).
2. **Account types:** client DDA; tokenized deposit balance (same deposit liability, separate ledger view); nostro; vostro; intra-group nostro; fund share position (fiat and tokenized share class); intraday facility; suspense; **blocked property** (B29, its own account type, never available).
3. **Position states (B4):** SETTLED_CASH, RESERVED, IN_FLIGHT, UNRESOLVED, TOKEN_TRANSFER, REDEMPTION_PENDING, REDEMPTION_RECEIVABLE, BLOCKED. **Only SETTLED_CASH and an authorized facility within its limit count as available.**
4. **Append-only event history (B18).** Balances are derived from events, never stored as a second truth. Corrections are reversing events, never edits.
5. **Idempotency.** Every command carries an idempotency key; a repeated key returns the original result and posts nothing.

### WP5. Reservations (rules B1, B20, B22, B23)

1. Reserve funds and mandate capacity together, atomically, against the per-payment ceiling, the client-group outstanding limit and the platform cap (Annex G2), aggregated by the keys in G2 over a rolling 24 hours across currencies, channels and group entities.
2. Currency conversion for limit checks uses a synthetic reference rate no older than 15 minutes, rounds against release, and is revalued at commit.
3. **A refusal releases only the reservation that attempt created.** An UNRESOLVED original keeps its reservation until authoritative evidence resolves it (B20, G3).
4. Institutional unattended release stays **disabled** in this order (B21); the limit checks are built and tested, the switch stays off.

### WP6. The decision record (rules B18, B22)

1. One payment identity and one obligation identity per instruction (B20).
2. Every decision event captures its decision-time inputs (rates, calendar versions, limit versions, reference data versions) and event order, so replay uses the recorded values, never live ones.
3. A replay function reproduces each recorded decision from the event history and fails loudly on any difference.

## 5. Tests that must fail on a naive build (and pass here)

Each test asserts the outcome **and** the side effects: postings balanced per entity, no posting on refusal, reservations correct, event written, same state after a restart.

1. Any posting set that does not balance within one entity is refused (property test over random postings).
2. An inter-entity posting between a pair not on the permitted list is refused.
3. A repeated idempotency key posts nothing and returns the original result.
4. A balance edited directly (not through an event) is impossible: the repository exposes no such operation.
5. TOKEN_TRANSFER, REDEMPTION_PENDING and REDEMPTION_RECEIVABLE never count as available cash (charter C17, C18).
6. Blocked property is never available and cannot change state without an authorized disposition event (C51).
7. A route with any JPY or CHF leg is refused (C48).
8. A product and corridor with an empty role-matrix cell is DISABLED (C46).
9. An unknown calendar entry makes the route UNRESOLVED, never REACHABLE.
10. A route whose CLS pay-in or participant deadline has passed is NOT_REACHABLE on otherwise open calendars (C16).
11. A refused replacement while the original is UNRESOLVED leaves the original reservation and capacity committed (C30).
12. Two concurrent reservations that together exceed a client-group limit: the second is refused (C5).
13. Payments split across currencies and group entities that aggregate above the ceiling in the window are flagged for checker and second channel (C34, C35).
14. A reservation that fits only with a stale rate (older than 15 minutes) or favourable rounding is refused (C40).
15. Institutional unattended release returns DISABLED (C33).
16. Replay after changing live rates, calendars and limits reproduces the original decisions from recorded values (C61).
17. A restart in the middle of a reservation leaves either the full reservation and its event, or neither.

## 6. Acceptance

- All tests in Section 5 pass in CI.
- Property tests run at least 1,000 examples each on ledger balance and reservation invariants.
- The README's "built" and "not built" lists match the code.
- Claude verifies by reading the code and rerunning the tests, and reports any gap as a finding.

## 7. Out of scope (later orders)

Messages (`pain`, `pacs`, `camt`), rails and the rail gate, screening, FX execution, sweeps and the forecasting model, agents and the release engine, the client portal, the correspondent platform. Order PERMUTATIO-1 (messages) follows this one.
