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

## Annex A (11 December 2026): ORDER 14B, fund terms read from prospectuses

**Why.** The owner pointed out that money market funds do not work the way this order assumed. He was right. The 15:00 credit time and the on-chain fund that redeems at any hour were never taken from a fund document. The sections above stand as the record of what was built; this annex corrects them.

**What the prospectuses say.**

| Fund read | Source | What it says on timing |
|---|---|---|
| Franklin OnChain U.S. Government Money Fund (FOBXX, the BENJI token) | Prospectus, SEC Form 485BPOS, 2026: https://www.sec.gov/Archives/edgar/data/1786958/000165558926000970/c485bpos.htm | NAV is calculated "as of each hour from 8:00 a.m. (Eastern time) until its close of business"; the fund "normally closes for business at 5:00 p.m. (Eastern time)" on days the NYSE and the New York Fed are open; "Typically, redemptions are processed by the next business day... but may take up to seven days." Peer-to-peer share transfers "can occur at any time on any given day", but that is a transfer of shares, not cash from the fund. |
| WisdomTree Government Money Market Digital Fund (WTGXX) | WisdomTree launch note, 16 March 2026: https://www.wisdomtree.com/onchain/insights/blog/wisdomtree-launches-24-7-trading-and-instant-settlement-for-shares-of-wtgxx | Round-the-clock trading settles in USDC, with WisdomTree Securities acting as principal, "subject to inventory"; availability "may pause"; it is "Not an exchange, ATS, or continuous Fund redemption facility." Fund purchases and redemptions happen at the daily NAV on business days. |
| First American Government Obligations Fund (institutional government fund) | Prospectus, pp. 44 to 49: https://www.firstamericanfunds.com/content/dam/usbam/faf/shareholder-docs1/class-t/government-obligations/PROMMT.pdf | Orders received by 3:45 p.m. Central get the same day's NAV; wired redemption proceeds "will normally be paid by the close of the Federal Reserve wire system" (normally 5:00 p.m. Central, 18:00 New York); later orders are processed the next business day. |

**What changed.**

1. **Same-day proceeds count from 18:00 New York**, the Fedwire close, not 15:00. That is the latest time the institutional fund promises them, so the plan does not count them sooner. In ORDER 13 the hourly model (SIM-MDL-IDY-001) becomes version 1.1.0, and its earlier sign-off no longer counts. Its 3 March example is unchanged in outcome: the low path goes below zero at 11:00, and the redemption lands too late, so the plan keeps USD 634,000 more overnight.
2. **The business-day fund (SIM-FUND-TGMF) now takes its cash timing from the institutional fund.** Its token class stays a record-keeping mirror (ORDER 9). No tokenized fund read pays same-day cash, so the combination is noted in the fund's record.
3. **The on-chain fund (SIM-FUND-TOCF) is labelled hypothetical** and is not counted by default. No fund read redeems into cash or deposit tokens on a weekend. A fund with unsourced terms is treated the same way.
4. **The weekend plan now redeems USD 17.4 million on Friday, usable at 18:00, and keeps it in the account.** That costs about USD 5,800 of fund yield over the weekend. The old plan (USD 15.4 million through the on-chain fund, about USD 190) is shown only as a labelled what-if in the command, the snapshot and PRAETORIUM.

**Evidence.** `tests/order_14b` (6 tests). Each of the 6 new controls was disabled in turn and a test caught it: the hypothetical gate, the 18:00 credit hour in the case data, the hourly model's 18:00 constant, loading the terms basis, the what-if flag's default, and the on-chain fund's basis in the fund data. Two ORDER 14 tests moved to the what-if case, and test w14 now checks the first-hour lag directly.

**Decisions proposed (P14B).**

- **P14B-1.** Proceeds count from the Fedwire close rather than an earlier time. Many institutional funds wire earlier in practice, but no document read promises it.
- **P14B-2.** SIM-FUND-TGMF's dealing cut-off stays 17:00 New York; the fund read cuts off at 16:45 New York (3:45 p.m. Central). It does not change this plan, which runs at 09:00.
- **P14B-3.** Should the what-if stay on screen? It shows what a weekend redemption product would be worth, but no fund offers one today.
