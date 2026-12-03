# ORDER PERMUTATIO-8: corporate foreign exchange risk, v0.1

**Status:** ISSUED and built. Bill's direction, 2 Dec 2026 at 21:03 US Eastern: use a published treasury FX risk management role description as the specification to improve the build ("I am using it to improve my build").
**Source:** the role description's responsibilities, read as requirements (section 1 maps each one); charter PERMUTATIO-POL-001 v0.12, rules B6, B7 and B28; the external controls review CTRL-1 (one authoritative source per fact, checked at the point of action).
**Builder:** Claude. **Merges:** automated once CI is green.

## Acronyms

| Short form | Meaning |
|---|---|
| FX | Foreign exchange |
| ERP | Enterprise resource planning (the general ledger and sub-ledgers a company keeps) |
| ISDA | International Swaps and Derivatives Association; here, its master agreement, the contract needed before trading derivatives with a bank |
| CSA | Credit Support Annex to the ISDA master agreement: the collateral terms |
| ASC 815, ASC 830 | US accounting standards for derivatives and hedging, and for foreign currency matters |
| MTM | Mark to market |
| SoD | Segregation of duties |

## 1. From the role description to the build

The role description lists what a corporate FX risk function does. Each line became a requirement with a test. Where the simulator does not do something, it says so (section 3).

| Responsibility in the description | What PERMUTATIO-8 does | Where | Tests (`tests/order_8/test_fx.py`) |
|---|---|---|---|
| A view of currency exposures by entity and currency (balances, forecast revenue and costs, intercompany), and how accurate it is | `exposures()` nets balances, intercompany positions and monthly forecasts by entity, currency and month; the functional currency is never an exposure. `forecast_accuracy()` measures mean absolute error from history. | `permutatio/fx.py`, `data/fx_orvane.json` | X1, X3 |
| Options for each exposure: net, hedge or accept, with cost, accounting effect and risk reduction | `options()` returns NET (internal offsets), HEDGE (forward at the policy's target ratio, cost as forward points plus the counterparty's spread) and ACCEPT, each with the risk at the policy's adverse move before and after, and the accounting treatment | `options()` | X4, X5, X6 |
| Turn exposures into hedge proposals and execute approved trades | The FX agent (A2) stages proposals sized inside the policy's bands and priced with the cheapest eligible counterparty; a batch never assumes limit headroom an earlier proposal took | `propose`, `FxDesk.propose_all` | X8, X17 |
| Keep trades within policy, with segregated duties and auditable records | Agent proposes; treasurer approves the exact proposal (digest bound); technical accounting designates; a different person trades; a fourth person confirms. The approver never trades and the trader never confirms, even if the policy lists them in both roles. Every step is an event. | `FxDesk` | X9 to X12, X18 |
| Review accounting for each trade with technical accounting | A cash flow hedge cannot trade until it is designated, and designation after the trade is refused (designation at inception). Balance sheet hedges need none. | `FxDesk.designate`, `execute` | X13, X14 |
| Managed bank counterparties and ISDA and CSA terms | No ISDA executed, no trade; no CSA, no trade beyond six months; no trade beyond a counterparty's limit | `eligible_counterparties` | X7 |
| Monthly report on exposure changes, hedge results and variances | Exposures against bands with a status each, trades marked to market, forecast accuracy, unconfirmed trades, and the exposure that cannot be hedged | `FxDesk.report` | X2, X19, X20 |
| Automate routine work and help teams apply AI | The FX agent builds the view and stages proposals; it cannot approve, designate, trade, confirm or halt | `data/people.json` | X9, X18 |

Run it: `uv run permutatio fx`.

## 2. Controls, and the evidence that each one works

Each control was disabled in turn and the suite rerun (a mutation check). Every one was caught:

| Control disabled | Tests that failed |
|---|---|
| Designation before a cash flow hedge | 2 |
| Approver cannot trade | 1 |
| Trader cannot confirm | 1 |
| ISDA required | 1 |
| Pending proposals count against limits | 1 |
| No over-hedge after a forecast is revised down | 1 |
| Stale or future-dated market data | 2 |
| Unreliable forecast caps the hedge | 1 |
| Written exception below the band | 1 |
| Approval bound to the exact proposal | 1 |
| Halt | 1 |

## 3. Decisions taken in the build (overturn here if wrong)

| ID | Decision | Why |
|---|---|---|
| P8-1 | **The hedger is a client's group treasury (Orvane), not the bank.** | The role is a corporate treasury role. Orvane already has US, German, UK, Japanese and Swiss entities in the simulator. |
| P8-2 | **Japanese yen and Swiss franc exposures are reported but never hedged** while those products are disabled (B28). The report shows them as UNHEDGEABLE with their dollar size. | Honest about the product boundary; the treasurer sees the risk they are carrying. |
| P8-3 | **An unreliable forecast is hedged at most 25%**, even where the band minimum is higher; approving that needs a written exception. The tolerance is 10% mean absolute error over the available history. | Hedging a bad forecast creates exposure instead of removing it. Synthetic thresholds; owner decision. |
| P8-4 | **Balance sheet exposures are hedged with one-month forwards rolled monthly.** | Common practice for monetary items; to confirm with the owner. |
| P8-5 | **Spreads are in basis points of the mid forward**, and the cheapest eligible counterparty wins. Reasons for the others' exclusion are recorded on the proposal. | One pricing rule for every pair. |
| P8-6 | **Accounting notes are design guidance**, summarising ASC 830 and ASC 815 as commonly applied. | Never presented as accounting advice; to verify with technical accounting. |

## 4. Not built (carried forward)

- FX options, cross-currency swaps and other derivatives beyond forwards (the policy permits only forwards and swaps, and only forwards are proposed).
- Hedge effectiveness testing beyond critical terms match, and the journal entries themselves (other comprehensive income, reclassification).
- Translation exposure of net investments in foreign subsidiaries.
- Converting currency between entities through the payment path (the description's support for Treasury Operations); payments in the message lab are US dollar only.
- A live forecast feed and market data; both are synthetic files.
- A screen for the treasurer: the report is CLI output today.
