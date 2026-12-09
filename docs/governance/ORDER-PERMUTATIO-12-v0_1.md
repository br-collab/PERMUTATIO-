# ORDER PERMUTATIO-12: the daily cash buffer, promotion on held-out stress, reconciliation, v0.1

**Status:** ISSUED and built. Bill's direction, 9 Dec 2026: "Please build the rest out." Built unattended; the reading taken is in section 0.
**Source:** ORDER PERMUTATIO-11, section 6 (not built, carried forward); the case studies in ORDER-11 section 1; charter PERMUTATIO-POL-001 v0.12, Section 8.4, rules B16 and D14.
**Builder:** Claude. **Merges:** automated once CI is green.

## Acronyms

| Short form | Meaning |
|---|---|
| FX | Foreign exchange |
| MAE | Mean absolute error, in dollars |
| MAPE | Mean absolute percentage error (shown as "average error") |
| camt.053, camt.054 | ISO 20022 bank-to-customer statement (end of day) and debit or credit notification (during the day) |

## 0. The reading taken

"The rest" is ORDER-11 section 6. Four of its five lines are built here. The fifth, the economics of the tool itself (pricing), is not: it is a commercial decision for Bill, and nothing in the sources gives a price to model. Owner decision D19 (the FX minimum sample) is untouched and still Bill's.

## 1. What PERMUTATIO-12 does

| # | Build | Where | Tests (`tests/order_12/test_daily_recon_promotion.py`) |
|---|---|---|---|
| 1.1 | **A daily cash forecast** for Orvane's dollar operating account: 557 synthetic business days; a champion (weekday, month end, month start, the day after a holiday, trend, refitted every 20 days) against the same weekday last week. Payroll, quarterly tax and FX funding are known amounts, added in full. A shortfall is a funding shortfall: the day needed more than the cash kept. | `permutatio/daily.py` | D1, D2 |
| 1.2 | **The sweep buffer** is the forecast plus a one-sided 99% bound from its own past errors. Only an active unit sizes the sweep; a missing payroll, tax or FX funding file stops the model and the sweep holds. A new model record, SIM-MDL-DLY-001, signed only by a validator who did not build it. | `daily.sweep_input`, `data/model_inventory.json` | D3, D4 |
| 1.3 | **FX funding from the payroll chain** is a known need on its funding day: approved foreign currency payroll the dollar account funds, at its dollar cost at spot. | `daily.fx_funding` | D5 |
| 1.4 | **The economics (D14)**: the facility cost of the buffer's shortfall days against the extra yield from the cash it releases. Synthetic rates (4% fund yield, 6% facility). | `daily.economics` | D6 |
| 1.5 | **Promotion only on held-out stress cases (B16)**, for every model unit, monthly FX and daily cash: the last 6 stress deadlines are removed before selection; the champion is used only if it is also no worse than the baseline on them, in shortfalls and in error. With no untouched stress case, no promotion. Published per unit. | `forecast.promote`, `daily.run`, `fx_forecast.publication` | P1 to P5, D7 |
| 1.6 | **FX model version 1.2.0**: the selection rule changed, so the 1.1.0 signature does not carry over. | `data/model_inventory.json` | P6 |
| 1.7 | **Entry-level reconciliation** with a published match rate: the client's records against the bank's lines, at noon from camt.054 notifications and at the end of the day from a camt.053 statement validated against the schema. Reference match first; a match without reference only when amount, direction and value date are unique, and labelled as inferred. Breaks named and owned: amount, value date, missing on the statement, missing in the records, duplicate. Nothing is posted or forced. | `permutatio/recon.py` | R1 to R5 |
| 1.8 | **PRAETORIUM: Client models and reconciliation**: every client model unit, its state, the model in use and the held-out test behind it, published accuracy, the daily buffer's economics, and the day's breaks with their owner. | `ui/praetorium.html`, `scripts/export_snapshot.py` | C1 and the UI snapshot test |

Run it: `uv run permutatio cash-day`.

## 2. What it measured (synthetic data)

| Finding | Figure |
|---|---|
| Daily decision deadlines backtested | 338 |
| Funding shortfalls, last 60 deadlines and over all | 1.67% and 1.18% (tolerance 2%) |
| Held-out stress days: champion and baseline error (MAE) | USD 117,667 and USD 542,167; no shortfalls either way |
| Cash kept: worst routine day of the last year, against the interval | USD 1,088,000 against USD 664,000; USD 424,000 released |
| Facility cost of shortfall days against extra yield | USD 89 against USD 15,924; ratio 0.0056, passes D14 |
| FX units: champions chosen by the selection data but refused on held-out stress | 6 of 28 (German purchases at every horizon, Japanese imports at 1 and 3 months) |
| FX units where the baseline now wins on the selection data alone | 6 more, including UK euro sales at 1 to 6 months |
| Reconciliation, end of day: matched, match rate, matched by reference | 117 of 120 expected; 97.5%; 95.7% |
| Planted breaks found | 5 of 5 (amount, value date, missing on statement, missing in records, duplicate) |

**A consequence to look at.** On German purchases the baseline now in use over-hedges more often over the whole backtest (12.5% at 1 month) than the refused champion did (8%). The rule does what B16 asks: a model that fails on the stress cases it was not chosen on does not get promoted, and the baseline is the default. It also means the published over-hedge rate rose for that unit. Both units are advisory and capped at 25% today, so no hedge changes. Whether the tie-break should also weigh the whole-backtest over-hedge rate is a policy question (P12-4).

## 3. Controls, and the evidence that each one works

Each control was disabled in turn and the order 12 suite rerun. All 17 were caught. Two survived the first pass (the daily selection's error window, and the currency filter on FX funding); their tests were tightened (D7, D5).

| Control disabled | Caught by |
|---|---|
| Promotion refused on more held-out shortfalls | P2 |
| Promotion refused on larger held-out error | P1 |
| Selection never sees the held-out cases | P3 |
| No untouched stress case, no promotion | P4 |
| The unit uses the promotion decision, not the raw selection | P5 |
| Only an active daily unit sizes the sweep | D4 |
| Only approved payroll is FX funding | D5 |
| FX funding only on its funding day | D5 |
| Only foreign currency payroll is FX funding | D5 |
| The D14 threshold | D6 |
| Daily selection sizes buffers only from errors before the holdout | D7 |
| A reference match needs the same amount | R1 |
| A reference match needs the same value date | R1 |
| A duplicate is a break | R3 |
| An inferred match needs a unique amount and date | R2 |
| During the day, unreported is pending, not missing | R4 |
| (The model's own signature and version checks) | D3, P6 |

## 4. Decisions taken in the build (overturn here if wrong)

| ID | Decision | Why |
|---|---|---|
| P12-1 | **6 held-out stress deadlines** per unit. | Enough to catch a model that fails under stress; few enough that monthly units keep most of their history for selection. |
| P12-2 | **The daily buffer is a one-sided 99% bound.** | A buffer only hurts on one side: too little cash. |
| P12-3 | **A missing critical file stops the daily model**, as for FX. | B16 names payroll, tax and FX funding as critical sources. |
| P12-4 | **The baseline is the default when the champion fails the holdout**, even where the baseline's whole-backtest over-hedge rate is higher. PROPOSED. | B16's promotion rule; see section 2. |
| P12-5 | **Reconciliation infers a match without a reference only when it is unique, and labels it.** | Two identical amounts on one day are two questions, not two answers. |
| P12-6 | **The developer is the bank's quant (P-BANK-QUANT); the validator is bank model risk (P-BANK-MRM).** Both fictional. | The daily model sizes a bank product (the sweep), so the bank owns it. |

## 5. Still not built

- The economics of the tool itself: pricing, fees, cost to serve. A commercial decision.
- Hour-by-hour intraday positions; the daily model is business-day granularity.
- A live bank connection: statements and notifications are synthetic messages.
- Reconciliation for any account but Orvane's dollar operating account.
- D19 is still open.
