# ORDER PERMUTATIO-14: the same account across a weekend, v0.1

**Status:** ISSUED and built. Bill's direction, 11 Dec 2026 at 09:26 US Eastern: "Do the weekend extension first and then do the escrow hold."
**Source:** the Financial Stability Oversight Council (FSOC) annual report's point that markets are heading toward continuous trading and liquidity built around a business day has to work on nights and weekends; ORDER PERMUTATIO-9 (one official record per fund, settlement hours) and ORDER PERMUTATIO-13 (hour by hour). Rail hours from `docs/reference/RAIL-HOURS.md`.
**Builder:** Claude. **Merges:** automated once CI is green.

## Acronyms

| Short form | Meaning |
|---|---|
| RTP | The Clearing House's Real-Time Payments network |
| FedNow | The Federal Reserve's instant payment service |
| Fedwire | Fedwire Funds Service, the Federal Reserve's large-value payment system |
| FSOC | Financial Stability Oversight Council |

## 1. What PERMUTATIO-14 does

| # | Build | Where | Tests (`tests/order_14/test_weekend.py`) |
|---|---|---|---|
| 1.1 | **A weekend, hour by hour**, from Friday 09:00 to Monday 18:00 New York, planned on Friday morning. Business days follow the hourly model's 99% low path (SIM-MDL-IDY-001, the shape of its latest forecast day); closed days carry a declared allowance for unplanned instant payments. | `weekend.plan`, `data/weekend_orvane.json` | W12 |
| 1.2 | **A fund's settlement terms decide, not its label.** A fund that deals in the business-day window is locked from Friday's 17:00 cut-off to Monday's credit, even with a token class. A continuously settling fund is usable at any hour after its on-chain finality lag. | `weekend.fund_credit` (uses `sweeps.dealing_settlement`) | W1, W2, W10 |
| 1.3 | **The on-chain fund only under the signed agreement**: on its fund list, tokenized funds allowed, and its deposit token a verified deposit (ORDER 9 and rule B28, through `sweeps.fund_check`). Otherwise the money waits in the account. | `weekend.weekend_fund_problem` | W8, W13 |
| 1.4 | **A rail counts only if it is open and can carry the whole amount.** Instant rails always open but capped; Fedwire opens at 21:00 the evening before each business day; the bank holiday calendar applies. A payment is never split to fit a cap. A payment that cannot leave on time gets the earliest workable hour as a proposal for the treasurer and the payee. | `weekend.rail_open`, `check_rails`, `schedule` | W3, W4, W7 |
| 1.5 | **The Friday decision**: the gap the weekend needs beyond the account and the on-chain fund, before business-day money is next usable, is redeemed before Friday's cut-off and parked in the on-chain fund (keeps earning) or the account. On-chain redemptions are requested one finality lag ahead. | `weekend.plan` | W5, W10, W14 |
| 1.6 | **After the cut-off, the gap goes to the treasurer**, not to the facility: options are a facility with credit approval or new payment times. The plan proposes only; every instruction carries the treasurer's approval. | `weekend.plan` | W6, W9 |
| 1.7 | **The cost of waiting**: fund yield forgone in the account, the spread given up in the on-chain fund, and the facility's cost if credit approved it. | `weekend.plan` costs | W11 |
| 1.8 | **PRAETORIUM**: the weekend section in the Client models panel (lowest position by day with and without the plan, payments and rails, instructions). | `ui/praetorium.html`, `scripts/export_snapshot.py` | C1 and the UI snapshot test |

Run it: `uv run permutatio weekend`.

## 2. What it shows (synthetic data)

| Finding | Figure |
|---|---|
| Lowest point if nothing moves on Friday | USD 17.4 million below zero, Monday 13:00 |
| Business-day money, if left in the tokenized government fund after Friday's cut-off | Next usable Monday 15:00 |
| The USD 12 million Sunday payment | Over the USD 10 million instant cap; proposed for Fedwire at Sunday 21:00, Monday value |
| Friday instruction | Redeem USD 15.4 million from the tokenized government fund by 09:00, credited 15:00, parked in the on-chain fund |
| Lowest point with the plan | Zero; never below |
| Cost of waiting, weekend | USD 193 in the on-chain fund; USD 5,135 in the account; USD 7,702 on the facility if credit approved it |
| Planned at Friday 18:00 instead | Uncovered: USD 15.4 million below zero, the decision goes to the treasurer |
| Holiday Monday (Memorial Day 2027 case) | Business-day money locked until Tuesday 15:00; Fedwire's first opening is Monday 21:00 for Tuesday value |

## 3. Controls, and the evidence that each one works

Each control was disabled in turn and the order 14 suite rerun. All 12 were caught. Two survived the first pass (the fund list check, and the rule that on-chain money cannot cover an hour inside its finality lag from the plan time); W13 and W14 were added.

| Control disabled | Caught by |
|---|---|
| Continuous settlement decides, not the token label | W1 |
| On-chain finality lag | W1, W10 |
| A business-day credit no earlier than its credit hour | W2 |
| The instant-rail cap, never split | W3 |
| Fedwire opens the evening before a business day | W3, W4 |
| Friday's cut-off refuses pre-positioning | W6 |
| The weekend fund on the signed fund list | W13 |
| Consent and deposit-token checks (`fund_check`) | W8 |
| The gap horizon ends when business-day money is usable again | W5 |
| On-chain redemptions requested one lag ahead | W10 |
| The closed-day allowance | W12 |
| On-chain money counts only after the lag from the plan time | W14 |

## 4. Decisions taken in the build (overturn here if wrong)

| ID | Decision | Why |
|---|---|---|
| P14-1 | **Plan on Friday at 09:00, hourly, to Monday 18:00.** | Leaves the dealing window open for the Friday move, and covers Monday's first business hours. |
| P14-2 | **One hour of on-chain finality** for the fictional chain, and **15:00** as the business-day fund's credit hour (as in ORDER 13). Synthetic. | No real chain or fund is modelled. |
| P14-3 | **USD 150,000 a day for unplanned weekend instant payments.** Declared, not forecast. | There is no weekend history to learn from. |
| P14-4 | **Business days reuse the hourly model's latest forecast shape.** | A forecast for each specific Friday and Monday would need its own history; stated as a limit. |
| P14-5 | **Park in the on-chain fund when allowed**, because it keeps earning; the account otherwise. | The cost comparison is shown so the treasurer can choose differently. |
| P14-6 | **Never split a payment to fit a cap, never draw on the facility, never move a payment time.** Each is a person's decision. | Splitting to avoid a limit is a control breach in spirit; credit and counterparties are not the plan's to commit. |

## 5. Still not built

- The bank's own side of the weekend: prefunding its RTP position and its Federal Reserve account balance when Fedwire is closed.
- A forecast of weekend flows from weekend history.
- Weekends for the sterling and euro accounts.
