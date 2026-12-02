# ADR-002: Settlement-cycle agnostic, ready for T+0 and compliant with T+2 today

**Status:** ACCEPTED (decisions V1 to V3 taken as approved with Bill's build approval, 2 Dec 2026, 07:28 US Eastern). Proposed by Claude on 2 Dec 2026 at 07:30 US Eastern, following Bill's direction the same morning: "T0 ready yet T2 compliant ... it's very greenfield."
**Related:** charter PERMUTATIO-POL-001 v0.12 (B4 position states, B17 double entry, B18 append-only record, B22 deterministic decisions); ORDER PERMUTATIO-1 v0.2; RAIL-HOURS.

## Acronyms and notation

| Short form | Meaning |
|---|---|
| T+0, T+1, T+2 | Settlement on the trade date, one business day later, two business days later. This project always writes the plus sign, because **T2** alone is the name of the Eurosystem's real-time gross settlement system |
| DvP, PvP | Delivery versus payment (securities against cash) and payment versus payment (one currency against another): both legs settle or neither does |
| MMF | Money market fund |
| CLS | CLS Bank, the foreign exchange settlement system; CLSNow is its same-day service |
| LQM | Large quantitative model, the platform's liquidity forecaster |

## 1. Decision (proposed)

Build one settlement engine in which **the settlement cycle is a number held in versioned reference data**, never written into code. T+2 today, T+1 when a market moves, and T+0 when it is possible all run through the same path. T+0 is simply cycle 0, not a special case bolted on later.

## 2. Where settlement cycles touch PERMUTATIO

| Activity | Typical cycle today | What is moving | Basis |
|---|---|---|---|
| Credit transfers on Fedwire, CHAPS, T2, instant rails | Same day (T+0); future-dated payments carry a later value date | More hours, not shorter cycles (see RAIL-HOURS) | Operator rules |
| FX spot | T+2 for most pairs, T+1 for some (for example USD/CAD) | Same-day PvP exists through CLSNow for some currencies | **Market convention, not law** |
| MMF subscriptions and redemptions (the sweeps) | T+0 or T+1, set by each fund's prospectus | Tokenized share classes can transfer on T+0 | Fund documents |
| Securities, where clients or sweeps touch them | US T+1 since May 2024; EU and UK T+2 until they move | **EU and UK move to T+1 on 11 October 2027** | [FCA, About T+1 settlement](https://www.fca.org.uk/markets/about-t1-settlement); [European Commission, shorter settlement cycle](https://finance.ec.europa.eu/news/shorter-settlement-cycle-2025-07-03_en) |

## 3. The design rules

1. **Cycles are data.** Each cycle is held per product, market and currency pair, with an effective date. The 11 October 2027 switch is a dated row in the data, not a code release.
2. **One value-date function.** It takes the trade date, the cycle and the calendars of every currency involved, and returns a date that is a business day for all of them. It extends the existing clock, so its answers fail closed the same way (unknown calendar gives UNRESOLVED).
3. **Every posting carries two dates.** Booking time is when the event was recorded; value date is when the money is good. Positions can be read as of any value date, which gives a cash ladder (projected positions for T+0, T+1, T+2 and so on). "Available" stays settled cash with a value date on or before today.
4. **Settlement is atomic across legs.** A two-legged settlement (PvP or DvP) posts both legs in one transaction or posts nothing. The ledger already commits all lines or none; this makes the two-leg instruction an explicit, tested object.
5. **T+0 removes time, not controls.** With no gap between trade and settlement, funding, screening and validation must happen before the trade is accepted, not afterwards. Every control is placed by the latest moment it can act under T+0, so it is already early enough for T+1 and T+2.
6. **Liquidity models assume gross.** T+0 removes the netting window. The forecaster plans for gross funding needs and treats netting as an upside, not a base case.
7. **Nothing claims a market is T+0 when it is not.** The simulator can run any cycle, but a cycle is SOURCED only from the market's rules, and other cycles are labelled SYNTHETIC or scenario, the same discipline as RAIL-HOURS.

## 4. What already fits, and what is missing

| Already fits | Missing |
|---|---|
| The ledger commits all lines or none, across entities | Value date on every posting, and positions read by value date |
| Position states for gaps between trade and settlement (redemption pending, redemption receivable, in flight) | A two-leg settlement instruction (PvP and DvP) as an explicit object |
| One clock function, failing closed, with versioned calendars | Settlement cycles as versioned reference data, and the value-date function |
| Decisions recorded with their inputs, replayable | The cash ladder in PRAETORIUM's liquidity view |

## 5. Tests that must fail on a naive build

1. A trade on the day before a holiday in one currency only gets a value date that is a business day in both currencies.
2. The same trade gets T+2 before an effective date and T+1 on and after it, with no code change.
3. T+0, T+1 and T+2 run through the same function. A property test over random dates and cycles (1,000 examples) always lands on a joint business day, never earlier than the trade date.
4. A PvP settlement where one leg cannot post leaves both legs unposted.
5. Cash with a future value date is never counted as available today.
6. The cash ladder for each value date equals settled cash plus every posting dated on or before that date.
7. A control that acts after acceptance fails a T+0 scenario: the scenario must show the control acting before acceptance.

## 6. Why now and not later

Adding a value date to postings after PERMUTATIO-1 settles real flows would mean migrating every recorded posting. The append-only record makes that a re-statement, not an edit. Adding it before the first settlement posting costs almost nothing.

## 7. Decisions for Bill

| ID | Decision | Recommendation |
|---|---|---|
| V1 | Accept this ADR: one settlement engine with cycles as data, T+0 as cycle 0 | Approve |
| V2 | Fold rules 2 to 4 (value-date function, value-dated postings, two-leg settlement) and tests 1 to 6 into ORDER PERMUTATIO-1 as version 0.3, before its build starts | Approve. PERMUTATIO-1 carries the interbank settlement date in every message anyway, and this avoids a later migration |
| V3 | Source first: FX spot conventions for USD, EUR and GBP pairs; CLSNow eligible currencies; US, EU and UK securities cycles with the 11 October 2027 date | Approve |
