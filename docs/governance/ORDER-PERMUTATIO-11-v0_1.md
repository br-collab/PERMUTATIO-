# ORDER PERMUTATIO-11: scheduled amounts apart, accuracy published, v0.1

**Status:** ISSUED and built. Bill's direction, 9 Dec 2026 at 07:43 US Eastern: "Let's work on those gaps", with three case studies matched to the gap list.
**Source:** ORDER PERMUTATIO-10, section 4 (not built, carried forward); the case studies in section 1; charter PERMUTATIO-POL-001 v0.12, Section 8.4 and rule B16.
**Builder:** Claude. **Merges:** automated once CI is green.

## Acronyms

| Short form | Meaning |
|---|---|
| FX | Foreign exchange |
| MAPE | Mean absolute percentage error (shown here as "average error") |
| SAP RTT | SAP's real-time treasury module, named in the Amtrak case |

## 1. The case studies, and what each one asks of the build

All three were checked against their sources on 9 Dec 2026. Quotes are as published.

| Case | What the source says | What it asks of PERMUTATIO |
|---|---|---|
| **Amtrak and J.P. Morgan Cash Flow Intelligence** (J.P. Morgan Payments case study, 15 May 2025) | About 40% of Amtrak's budget comes from state and federal support, paid "in three large installments each year". Tara Ashmore, Senior Director of Treasury, asked for a forecasting tool in October 2022, used the beta, and went live in May 2023. The tool separated daily card receipts, monthly state receipts and infrequent federal receipts, which "significantly increased projection accuracy". Amtrak freed balances held for cash flow gaps and invested them; "near-100% reconciliation" with real-time reporting. **No accuracy figure is published.** | Keep scheduled lump sums apart from routine flows (sections 2.1 and 2.2). Show the cash an interval releases (2.5). Measure and publish accuracy rather than describe it (2.4). |
| **J.P. Morgan Cash Flow Intelligence, the product** (Bloomberg, 4 March 2024) | "About 2,500 clients" about a year after launch; manual work cut by "almost 90%" for some corporate clients; free at the time, with fees under consideration; people still make the liquidity decisions. | The market leads with time saved. PERMUTATIO leads with accuracy measured, governed and published. |
| **Tony Wimmer**, then head of data and analytics, J.P. Morgan wholesale payments (same article) | "Cashflow forecasting is very complex and you need a lot of judgment." "I'm a firm believer that component of machines enhanced by humans will not go away for a long time." | Already the design: order 8's five roles, where the agent proposes and people decide. Order 10's model risk keeps a person on every stop and reinstatement. |
| **Orvane** (PERMUTATIO's own fictional large multinational) | Foreign currency payroll in two entities (order 10). | Fund the UK entity's dollar payroll through a sterling sweep (2.6). |

The point the comparison makes: no one in these sources publishes an accuracy figure. PERMUTATIO's edge is accuracy that is measured at each decision date, governed by a model record, and shown to the client.

## 2. What PERMUTATIO-11 does

| # | Build | Where | Tests (`tests/order_11/test_scheduled_and_published.py`) |
|---|---|---|---|
| 2.1 | **A schedule of known amounts** in the history: three contract installments a year in Orvane US's euro sales (a fictional public-sector contract, SIM-CTR-ORV-001, echoing Amtrak's three installments), and the London branch's December bonus from the HR plan. Past and coming months. | `permutatio/fx_history.py`, `data/fx_history_orvane.json` | S1 |
| 2.2 | **The models learn the routine flow only**; the known amount is added back with no forecast error and appears as its own driver. The value of separating is measured, not asserted: each such series is also backtested blended. | `forecast.Series.routine`, `backtest`, `run_series` | S2, S3, S4 |
| 2.3 | **A second interval method**: linear quantile regression (5% and 95%) on the same drivers. The hedge uses the more conservative low end of the two methods. | `forecast.QuantileBand` | S5, S6 |
| 2.4 | **Stress months scored apart** (B16): quarter ends, December, and months under 20 business days. A breach under stress alone stops the unit once the stress subset has 10 decision dates (proposed). **Accuracy published** per unit: decision dates tested, over-hedge rate, average error, range coverage, stress figures and state. | `forecast.is_stress`, `model_risk.status`, `fx_forecast.publication` | S7, S8, S9 |
| 2.5 | **The cash an interval releases**, against a 20% rule of thumb (synthetic policy value), for forecast outflows over three months. It runs both ways: released where the range is narrow, and the rule shown holding too little where the range is wide. A payroll run in the register is known: no buffer. Only an active unit may release. | `fx_forecast.reserves` | S10, S14 |
| 2.6 | **A sterling sweep for Orvane UK**, so its dollar payroll is funded through the sweep engine like the US parent's. | `payroll_chain.orvane_fundings` | S11 |
| 2.7 | **Model version 1.1.0**: the method changed, so the inventory records a new version and digest, and the 1.0.0 signature does not carry over. | `data/model_inventory.json` | S12 |
| 2.8 | **ATRIUM's Forecasts tab**: next month with its range and drivers, the published accuracy, the scheduled split, the buffers, and each payroll chain from file to funding. Only Orvane's client view carries it. | `ui/atrium.html`, `scripts/export_snapshot.py` | S13 |

Run it: `uv run permutatio fx-forecast` (section 7 is new); open ATRIUM's Forecasts tab on the live site.

## 3. What it measured (synthetic data, 36 months)

| Finding | Figure |
|---|---|
| Euro sales, 3-month horizon: average error blended with the installments | 20.0% |
| The same, routine flow forecast and the installment added back | 1.8% |
| London payroll, 3-month horizon: blended with the December bonus, then separated | 9.4%, then 0.7% |
| London payroll's model in use | The main model now beats the baseline (in order 10 it did not) |
| Dollar outflows, next three months: cash a 20% rule holds that the range would release | USD 1,007,200 (released only once each unit is active) |
| Dollar outflows where the rule holds too little (German purchases, a noisy series) | USD 4,143,800 short |

The second figure matters as much as the first: an interval is not only a way to release cash, it is the evidence that a flat rule is under-reserving a volatile flow.

## 4. Controls, and the evidence that each one works

Each control was disabled in turn and the order 10 and 11 suites rerun. Every one was caught. One survived the first pass (the known amount added back); its test was tightened.

| Control disabled | Caught by |
|---|---|
| The backtest learns the routine flow only | S3 |
| The forecast learns the routine flow only | S4 |
| The known amount is added back | S4 |
| The more conservative low end of two methods | S5 |
| A breach under stress stops the unit | S8 |
| The stress subset's minimum sample | S8 |
| A register payroll run carries no buffer | S10 |
| Only an active unit releases cash | S10 |
| A stale register is not used for buffers | S14 |
| Funding in the entity's own currency | S11 |
| Only Orvane's client view carries its forecasts | S13 |

## 5. Decisions taken in the build (overturn here if wrong)

| ID | Decision | Why |
|---|---|---|
| P11-1 | **Known amounts are recorded as a schedule, not learned.** A contract installment or a planned bonus is a fact with a date, not a pattern. | The Amtrak lesson; and it keeps the interval honest about what is uncertain. |
| P11-2 | **The hedge takes the more conservative low end of the two interval methods.** | Two methods that disagree are a warning, not an average. |
| P11-3 | **The stress subset is judged on its own from 10 decision dates.** PROPOSED, part of D19. | B16 asks for monitoring by stress condition; 30 stress dates would take years of monthly data. |
| P11-4 | **The 20% rule of thumb is a synthetic comparison value**, not a policy anyone should adopt. | It exists to measure what an interval changes. |
| P11-5 | **Model version 1.1.0 needs a new validation.** | A changed method is a changed model (charter 8.4 rule 6). |

## 6. Still not built

- Daily or intraday forecasting (Amtrak's daily card receipts); this order stays monthly.
- Real-time bank reporting and reconciliation (Amtrak's near-100% reconciliation, SAP RTT).
- Promotion on untouched stress cases scored by funding outcomes (B16).
- A bank-side screen of every client's model units; PRAETORIUM does not show them yet.
- The economics of the tool itself (the article notes fees were under consideration): no pricing model here.

## Sources

- [Amtrak cash flow forecasting, J.P. Morgan Payments, 15 May 2025](https://www.jpmorgan.com/insights/payments/analytics-and-insights/amtrak-cash-flow-forecasting)
- [JPMorgan's AI-Aided Cashflow Model Can Cut Manual Work by 90%, Bloomberg, 4 March 2024](https://www.bloomberg.com/news/articles/2024-03-04/jpmorgan-s-ai-aided-cashflow-model-can-cut-manual-work-by-90) (read via the BNN Bloomberg copy: https://www.bnnbloomberg.ca/jpmorgan-s-ai-aided-cashflow-model-can-cut-manual-work-by-90-1.2042247)
