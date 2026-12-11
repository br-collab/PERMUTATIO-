# ORDER PERMUTATIO-13: hour by hour, and every account reconciled, v0.1

**Status:** ISSUED and built. Bill's direction, 9 Dec 2026 at 08:32 US Eastern: "For now do these two: hour-by-hour positions within the day; reconciliation for any account other than Orvane's dollar account."
**Source:** ORDER PERMUTATIO-12, section 5 (not built, carried forward); charter PERMUTATIO-POL-001 v0.12, Section 8.4, rule B16 and D13.
**Builder:** Claude. **Merges:** automated once CI is green.

## Acronyms

| Short form | Meaning |
|---|---|
| FX | Foreign exchange |
| MAE | Mean absolute error, in dollars |
| camt.053, camt.054 | ISO 20022 bank-to-customer statement (end of day) and debit or credit notification (during the day) |

## 1. What PERMUTATIO-13 does

| # | Build | Where | Tests (`tests/order_13/test_intraday_and_recon.py`) |
|---|---|---|---|
| 1.1 | **Hourly receipts and payments** for every day of the daily history, summing exactly to each day's routine flow, so the hourly and daily views are one history. | `intraday.generate` | I1 |
| 1.2 | **An hour-by-hour forecast**, 09:00 to 18:00 New York. The day's total from the daily model; receipts and payments spread by their own hourly shares over the last 20 business days (champion) or evenly (challenger). Each day forecast only from the days before it. | `intraday.run`, `intraday.plan` | I6, I7 |
| 1.3 | **Known amounts at their hour**, in full: FX funding 09:00, payroll 10:00, tax 13:00. | `intraday._known_hour` | I2 |
| 1.4 | **A 99% low path**: each hour's own one-sided bound on how far the cumulative outflow ran ahead of the forecast. From the last posting hour the daily model's bound decides, so the two models agree at the close. | `intraday.low_path` | I3 |
| 1.5 | **Money that lands after the gap does not count**: a same-day fund redemption (credited at 15:00, a synthetic fund term) is used only if the low path stays above zero until then; otherwise the gap is kept in the account overnight. The intraday facility's cost is shown beside it, but the plan never draws on credit by itself. | `intraday.action_for`, `intraday.plan` | I4, I5 |
| 1.6 | **The same model risk rules**: a model record (SIM-MDL-IDY-001), an independent validator, promotion only on held-out stress days, a stop on a missing critical file. Only an active unit changes the sweep; anything else is advice to treasury operations. | `data/model_inventory.json`, `intraday.apply_plan` | I6, I8, I9 |
| 1.7 | **Every account reconciled**, entry by entry: Orvane US, UK and DE, Brightwell and Quillfern against Talvane's statement; Talvane's central bank accounts in New York, Frankfurt and London and its euro nostro against their outside records. Each account's own person owns its breaks: the client's for client accounts, payments operations for the bank's. Each statement in its own currency and schema-checked. | `recon.ACCOUNTS`, `recon.reconcile_all` | A1 to A6 |
| 1.8 | **PRAETORIUM**: the hourly chart and table, and the every-account reconciliation, in the Client models panel. | `ui/praetorium.html`, `scripts/export_snapshot.py` | C1 and the UI snapshot test |

Run it: `uv run permutatio intraday` and `uv run permutatio recon`.

## 2. What it measured (synthetic data)

| Finding | Figure |
|---|---|
| Days tested, hour by hour | 239 |
| Days the actual lowest hour fell below the low path | 0.42% (0.00% over the last 60; tolerance 2%) |
| Days that ended with enough cash but went below zero during the day | 116 of 239 |
| Held-out stress days: champion and baseline error (MAE) | USD 197,500 and USD 443,167 |
| 3 March: opening cash, first hour below zero, lowest point | USD 310,000; 11:00; USD 634,000 below zero at 13:00 |
| Plan for 3 March | Keep USD 634,000 more overnight (same-day redemption at 15:00 is too late) |
| Cost of that choice against the intraday facility, one day | USD 70.44 of fund yield forgone, against USD 22.01 of facility interest |
| Accounts reconciled; end-of-day match rate across all | 9; 99.31% |
| Planted breaks found, by account | All, and nothing else (A1) |

**Two things to look at.** First, 116 of 239 days is a lot, and it comes from the synthetic timing: payments leave in the morning and card settlement arrives at 14:00. The size is not a claim about any real company; the point is that the daily view cannot see it at all. Second, the facility is cheaper than keeping the cash overnight on these synthetic rates. The plan still keeps the cash, because drawing on credit needs a credit approval the plan does not have (P13-3).

## 3. Controls, and the evidence that each one works

Each control was disabled in turn and the order 13 suite rerun. All 11 were caught. One survived the first pass (a forecast that peeks at its own day's hours); I7 was tightened to move a day's receipts between hours, since scaling them evenly leaves the hourly shares unchanged.

| Control disabled | Caught by |
|---|---|
| Known amounts post at their own hour | I2 |
| Each day forecast only from the days before it | I7 |
| Only an active unit changes the sweep | I8 |
| The daily bound decides at the close | I3 |
| A same-day redemption only if it lands before the gap | I5 |
| The promotion decision, not a fixed model, is used | I6 |
| Unknown break kinds are refused | A4 |
| The statement carries the account's own currency | A2 |
| Each account's breaks go to its own owner | A3 |
| Each account's planted breaks are reconciled | A1 |
| Each account's day is built in its own currency | A2 |

## 4. Decisions taken in the build (overturn here if wrong)

| ID | Decision | Why |
|---|---|---|
| P13-1 | **Hourly checkpoints, 09:00 to 18:00 New York.** | Enough to show the noon gap; minute-level positions need a real posting feed. |
| P13-2 | **Same-day redemption proceeds credited at 15:00.** Synthetic. | The fund data gives a 17:00 dealing cut-off but no credit time; 15:00 is a placeholder to verify against any real fund's terms. |
| P13-3 | **The plan keeps cash overnight and never draws on the facility by itself**, even when the facility is cheaper. | Intraday credit is a credit decision (charter: credit committee delegate), not a forecasting one. |
| P13-4 | **Talvane's own accounts are owned by payments operations (P-ALICE).** | The bank's books against the central bank and the correspondent are the bank's reconciliation, not a client's. |
| P13-5 | **Ana's retail account is not in the list.** | A retail account holder does not reconcile entries; the bank's own deposit controls cover it. |

## 5. Still not built

- Pricing the tool (a commercial decision).
- Minute-level or real-time positions, and a live bank posting feed.
- The other Orvane entities' hourly positions (sterling and euro); only the dollar account has a daily model to build on.
- D19 and P12-4 are still open.

## Annex A (11 December 2026): the redemption time is now sourced

The 15:00 same-day redemption credit used in this order was not taken from any fund document. ORDER 14B replaced it with 18:00 New York, the Fedwire close, which is when the First American Government Obligations Fund prospectus says wired proceeds are normally paid (pp. 44 to 49). The hourly model becomes version 1.1.0 and needs a new sign-off. The 3 March result does not change: the account goes below zero at 11:00, before the redemption can land, so the plan still keeps USD 634,000 more overnight. Details and sources: Annex A of `ORDER-PERMUTATIO-14-v0_1.md`.
