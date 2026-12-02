# ORDER PERMUTATIO-3: rails and the rail gate, v0.1

**Status:** ISSUED and built. Bill's direction, 2 Dec 2026 at 11:30 US Eastern: "You are approved to finish all programming in Python."
**Source:** charter PERMUTATIO-POL-001 v0.12, section 13 step 3 ("rails and cut-offs for the five currencies; a rail gate covering the RTGS systems, the instant rails and RTP"), principle 5 (finality classes), section 8 (dispositions and the six funding answers), rule B4, Annex E2.2 (rail choice).
**Builder:** Claude. **Merges:** automated once CI is green.

## Acronyms

| Short form | Meaning |
|---|---|
| RTGS | Real-time gross settlement |
| RTP | The Clearing House's Real-Time Payments network |
| CHIPS | Clearing House Interbank Payments System |
| TIPS | TARGET Instant Payment Settlement |
| ACH | Automated Clearing House |

## 1. What is built

| ID | Requirement | Where | Acceptance tests (`tests/order_3/test_rails.py`) |
|---|---|---|---|
| R1 | **Rail register as data.** Every rail for the five currencies, plus on-us book and tokenized transfers, with its operating window, finality class, where it settles, lead days, scheme cap (with whose cap it is), synthetic fee and settlement time, status and its RAIL-HOURS row. JPY and CHF rails stay disabled with their currencies. | `data/rails.json`, `RailRegister`, `check_register` | Every rail traces to a window and a RAIL-HOURS row; sourced caps match; disabled currencies have no enabled rail; an inconsistent file is caught |
| R2 | **Choosing a rail (E2.2).** Meet the instructed value date and the required finality first; then the lowest total cost to the client; then the fastest settlement; ties broken by name. Every alternative is recorded with why it lost. Finality needs: ANY, SAME_DAY_FINAL (gross final, final on release, ledger final), IMMEDIATE (instant gross final or on-us). The beneficiary bank's reachability is an input. | `decide`, `assess` | Order of tests; full alternatives; above the instant cap goes high value; deferred net never meets same-day finality; reachability respected |
| R3 | **Time.** The window, the client cut-off and the calendars come from the clock (one deadline function, rule B4). Batch rails with lead days must be submitted that many business days before the value date. The engine never moves a value date later than instructed. | `submission_date`, `assess` | After Fedwire closes a large payment is BLOCK, not rolled; instant rails still carry small ones; weekend SEPA Instant works and T2 does not; Bacs lead days |
| R4 | **Fail closed and client instructions.** An unverified window is INDETERMINATE, never PASS. A rail the client named is used or the payment is refused; it is never swapped for another. Disabled currencies are refused. On-us beneficiaries go on the book, every day. | `decide` | EURO1 named or alone is INDETERMINATE; a named rail that cannot carry the payment is BLOCK; JPY BLOCK; Saturday on-us PASS |
| R5 | **The six funding answers** (charter section 8): FUNDED, WILL_QUEUE, WILL_FAIL, CAP_BREACH, SWEEP_PENDING, INDETERMINATE, each with the arithmetic that produced it. A payment that is not funded is HOLD with its rail proposed and the action named ("wait, do not resend"); an unreadable position is INDETERMINATE. | `funding`, `Position` | Eight cases including unreadable figures; HOLD with SWEEP_PENDING |
| R6 | **Replay.** A decision is recorded with its exact inputs and the versions of the register, windows and calendars; the recorded inputs reproduce it, and a tampered record fails. | `record`, `replay` | Round trip through JSON; tamper detected |
| R7 | **Finality is a fact (rule B4).** A status transition table per finality class. A settled gross-final or posted ledger-final payment can never become rejected; a queued payment is not a failed one; a deferred-net payment can be returned after settlement. A return on a final rail is a new payment back. | `TRANSITIONS`, `transition` | Three tests |
| R8 | **Property.** Over random currencies, amounts, needs, times across four days and on-us flags, the chosen rail is always enabled, in the right currency, within its cap, eligible, and no eligible rail is cheaper. | | 300 examples |
| R9 | **Command line.** `permutatio route --currency USD --amount 25000000 --value-date 2027-03-03 [--need ...] [--rail ...] [--at ...] [--on-us]` prints the decision, funding and every alternative with its reason. | `permutatio/cli.py` | Output test |

## 2. Decisions taken in the build (overturn here if wrong)

| ID | Decision | Why |
|---|---|---|
| R3-1 | A fifth finality class, **DEFERRED_NET**, beside the charter's four. | Batch rails and Faster Payments settle interbank later, in net cycles. Calling them "final on release" would overstate finality; the charter's own principle (finality is a fact) requires the distinction. |
| R3-2 | **Policy caps where the scheme cap is not verified here:** ACH USD 100,000; SEPA Instant EUR 1,000,000; Bacs GBP 20,000,000. Labelled POLICY, never presented as the scheme's figure. | Fail closed: an unknown cap cannot be treated as no cap. Replace each with the sourced scheme figure when retrieved. |
| R3-3 | **Fees and settlement times are synthetic,** used only to rank rails. | No real price is claimed. The ranking rule is the charter's; the numbers are placeholders. |
| R3-4 | **An unfunded payment is HOLD with the rail proposed,** not routed to queue on the rail. | Queuing behaviour differs by RTGS (daylight overdrafts, queues, prefunding) and is not modelled yet. |
| R3-5 | **On-us windows run on UTC.** | Talvane's ledger day. To revisit with the entity model if a US client's on-us payment after 19:00 New York must keep its New York value date. |

## 3. Open items

* Source the remaining scheme caps and operating hours marked SYNTHETIC or UNVERIFIED in RAIL-HOURS (ACH same-day cap, SEPA Instant, Bacs, T2, CHIPS, SCT, EURO1).
* Wire the gate into the message lab so `send` routes through it (with the release engine, ORDER PERMUTATIO-5).
* Cross-border (CBPR+ and cover payments) is CORRESPONDENT_DEPENDENT and arrives with the correspondent platform.

## 4. As built (2 Dec 2026)

All nine requirements are built with their tests; the full suite, mypy strict, ruff and the dash check pass.
