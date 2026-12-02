# ORDER PERMUTATIO-4: the sweep engine, v0.1

**Status:** ISSUED and built. Bill's direction, 2 Dec 2026 at 11:30 US Eastern: "You are approved to finish all programming in Python."
**Source:** charter PERMUTATIO-POL-001 v0.12, section 13 step 4 ("sweep engine with the sweep agreement, fund eligibility and redemption timing"), section 5 (sweep policy), section 8.4 (forecasting rules), rules B4, B6, B15, B16, Annex C tests 14, 17, 18, 21 and 24, Annex E1 (fictional funds).
**Builder:** Claude. **Merges:** automated once CI is green.

## Acronyms

| Short form | Meaning |
|---|---|
| MMF | Money market fund |
| DDA | Demand deposit account |
| LVNAV | Low volatility net asset value (a European money market fund type) |
| NAV | Net asset value per share |
| TFS | Talvane Fund Services LLC, the fictional share register operator |

## 1. What is built

| ID | Requirement | Where | Acceptance tests (`tests/order_4/test_sweeps.py`) |
|---|---|---|---|
| S1 | **Invest the excess with evidence.** Keep the account at its target plus the high end of the forecast interval; invest the rest. The bank's books (TB-NA) and the share register (TFS) each post balanced lines in one atomic transaction. Evidence: agreement version, balance before and after, fund, shares, NAV, the rule, every fund considered. Executing twice with one key moves money once; only a PASS decision executes. | `plan`, `SweepBook.execute` | Three tests |
| S2 | **Forecast gates.** A point estimate with no interval is refused (8.4 rule 1); a missing critical source (payroll, tax, FX funding) stops automatic sizing (B16, Annex C test 14); a forecast older than the freshness gate holds the sweep (8.4 rule 5). | `_forecast_problem` | Three tests |
| S3 | **The agreement is the authority** (section 5 rule 1, B6). Two different people sign it. A change to the eligible fund list made by an agent without a second, different human blocks the next standing sweep (Annex C test 24). | `_authority_problem` | Two tests |
| S4 | **Eligibility in code** (section 5 rules 2, 3, 6; B15). Currency, fund status, investor eligibility by segment, explicit election for a fund that can charge a liquidity fee, a hard per-fund limit that spills to the next eligible fund or leaves cash on deposit, and retail sweeps only into a fund open to all investors and distributed through the modelled broker-dealer (Annex C test 21). Currencies with no fund (JPY, CHF) keep cash on deposit and say so. A suspended fund takes nothing. | `fund_check`, `plan` | Five tests |
| S5 | **Redemption timing and funding** (section 5 rules 4 and 5; B4; Annex C tests 17 and 18). A shortfall triggers a redemption from holdings. The request is a REDEMPTION_PENDING state, not cash: the rail gate's funding check answers SWEEP_PENDING until the fund pays. A suspended fund's accepted redemption is never cash. After the dealing cut-off the redemption settles the next business day and cannot be settled early. | `dealing_settlement`, `settle_redemption`, `position` | Four tests |
| S6 | **Property.** Over random cash, holdings, forecast highs and fund limits, an investment never leaves cash below the target plus the forecast high and never breaks the per-fund limit; a redemption never exceeds holdings or overshoots the requirement. | | 200 examples |
| S7 | **Command line.** `permutatio sweep` narrates a day: invest, payments, redemption, SWEEP_PENDING, the fund pays, FUNDED, both books balance. | `permutatio/cli.py` | One test |

## 2. Decisions taken in the build (overturn here if wrong)

| ID | Decision | Why |
|---|---|---|
| S4-1 | **Funds are data** (`data/funds.json`): a government fund with a tokenized class, an institutional prime fund that can charge a liquidity fee, an accredited-only private fund (for the retail test), and EUR and GBP LVNAV funds. All fictional. | Charter Annex E1 names the government and liquidity funds; the prime and accredited funds exist so the rules have something to refuse. |
| S4-2 | **Investor eligibility by segment:** retail reaches only funds open to all; commercial adds professional-only; LMNC and institutional add institutional-only; accredited-only is never reached by a standing sweep. | An accredited or qualified investor needs an investor-level determination that a standing sweep cannot make. To confirm with counsel before any real use. |
| S4-3 | **The buffer is the forecast's high end** (cash kept = target plus the high bound of the interval). | Charter 8.4 rule 2: the interval sets the buffer. A one-sided worst case is the conservative reading. |
| S4-4 | **Freshness gate is 60 minutes** (POLICY). | Owner decision per Annex D item 13; placeholder until set. |
| S4-5 | **One share register (TFS) for all funds**, including the Irish ones. | The role matrix names TFS as register operator for every corridor. Fund administration for the Irish funds can be split later. |
| S4-6 | **Prime fund liquidity fees are not sized**; the fund is simply refused without the client's election. | The charter requires the election; modelling the fee amount needs the rule text and fund documents, which are not verified here. |

## 3. Open items

* Tokenized share transfers (moving shares, not cash, at weekends) and pledges.
* Per-manager concentration limits (section 5 rule 6 names them; per-fund limits are built).
* The forecasting model itself (section 8.4 rules 3 and 4: backtesting, champion and challenger). This order consumes a forecast; it does not produce one.
* Sweeps executed through the release engine (ORDER PERMUTATIO-5) rather than directly.

## 4. As built (2 Dec 2026)

All seven requirements are built with their tests; the full suite, mypy strict, ruff and the dash check pass.
