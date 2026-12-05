<!-- SIMULATOR, NO REAL MONEY, NOT A BANK. -->
> **Public edition.** Prepared by an external AI assistant (ChatGPT) from Bill Ravelo's conversation history, verified against this repository by Claude (Annex A). Names of firms in private commercial discussions are generalised in section 1; the full record is held privately by the author. Everything else is as written.

# Treasury-as-a-Service | Project history and PERMUTATIO hand-off

**Executive summary**

Bill Ravelo’s Treasury-as-a-Service (TaaS) thesis began with a question about the ownership record for a money market fund and grew into a question about operating authority. If a bank can see cash, fund shares and payment instructions across platforms, who decides what is available, who may commit it, and what evidence shows that it arrived? The earliest explicit TaaS conversation recovered for this history was **July 23, 2025**. By **December 2, 2026**, Bill had directed the build of **PERMUTATIO**, a standalone Python simulator that makes a substantial part of that question testable using fictional institutions and money.

The clearest demonstration is a supplier payment that goes silent. Before the bank has evidence of settlement, the simulator keeps the cash reserved and directs operations to the clearing bank. Once settlement evidence arrives, it prevents a second payment and directs the inquiry downstream. A reviewer can trace the original beneficiary, payment, accounting entries and resolution. The same problem connects the early commercial thesis to the build: a client needs an accurate answer about its money even when two institutions have different information.

**Current judgment.** The project has progressed from a product thesis to an executable payments-and-liquidity research platform. The strongest evidence concerns the payment lifecycle, release authority, cash availability and exception handling. Five currencies and four client segments are the design envelope. The message lab currently demonstrates one US-dollar legal entity, with yen and Swiss francs disabled. Forecasting, autonomous agents, customer adoption and economic returns remain research questions.

**Verification and confidence.** High for the repository snapshot, charter, recorded review dispositions and successful automated build check. Moderate for the completeness of the historical reconstruction. Early entries come from retrieved conversation records. A conversation can establish when Bill advanced an idea or requested a document. It cannot establish delivery to a prospective firm, adoption, revenue or completion of a proposed milestone. No local test run was performed for this hand-off. The repository snapshot and automated run are linked in §6.

## 1. How the thesis evolved

Historical dates below use New York time. Wording summarizes the conversations; entries are not verbatim quotations. The earliest recovered date is a lower bound on the documented history.

| Date | Conversation or decision | Conclusion to carry forward |
|---|---|---|
| July 23, 2025 | Bill interpreted the BNY and Goldman Sachs money market fund announcement as a sign that treasury itself could become a tokenized service. The discussion explored fund shares as collateral, permissioned wallets, stablecoin payments and conditional cash distributions. | The original insight concerned what institutions could do with an ownership record. The announcement established mirrored ownership records. Collateral mobility and treasury automation were Bill’s extensions of that fact. |
| August 27, 2025 | The Kaladan discussion placed treasury after custody and before electronic equities, electronic fixed income, currencies and commodities, and eventually asset servicing. | Custody supplies assets and records. Treasury supplies the next decision: hold cash, invest it, move it or reserve it for an obligation. Market-size and wallet-share figures floated in the conversation were never validated as an addressable market. |
| October 2, 2025 | Bill called the project a thought piece he wanted to make real. He used a tier-1 US bank as the demanding client case and drew comparisons with other large banks' transaction banking businesses. Chainlink was discussed as a possible bridge to tokenized assets. | Design for the controls and client relationships of an incumbent bank. Chainlink was a proposed integration choice. No dependency on it was established for the simulator. |
| October 5, 2025 | In the XDC digital treasury concept discussion, Bill asked where Kaladan belonged. The resulting concept note placed it in the “Institutional Liquidity Intelligence Layer.” | TaaS was the service offered to institutions. In this design, Kaladan supplied information and analysis to guide their liquidity decisions. |
| November 3 to 5, 2025 | A treasury infrastructure framework, cloud use case and capstone outline developed the idea into cash positioning, payment-message ingestion, yield analysis, a dashboard and an artificial intelligence (AI) copilot. The roadmap extended to June 2026. | The proposed architecture made the concept specific enough to prototype. Cloud services, a copilot and a June presentation were planning choices. Their appearance in an outline does not establish delivery. |
| November 12, 2025 | A discussion with an investment firm's venture program explored combining institutional liquidity, payments and fiat, stablecoin and tokenized settlement. Licensing, transaction charges and customization were proposed as revenue sources. | This was a business-model hypothesis. The outstanding commercial questions were who buys the service, which workflow it replaces, and what the buyer can measure. |
| November 15, 2025 | A post-trade technology vendor was discussed as an orchestration use case. A clearing firm was discussed as a potential distribution setting over clearing, custody and collateral services. Bill chose role research and a review of his value proposition before any direct TaaS pitch. | These conversations tested prospective buyers and distribution paths. They establish neither a partnership nor client validation. |
| January 6 and March 9 to 17, 2026 | Bill framed Aureon as a research platform. By March he described Verana as governance, Mentat as decision intelligence, Kaladan as capital routing and Thifur as execution. Treasury discussions included a liquidity check, a fund sweep and settlement routes. | Kaladan changed meaning with context. In 2025 it named a treasury project. In Aureon it named one architectural function. Human authority and governed routing carried forward as ideas. |
| December 1, 2026, evening | The A001 five-currency payments, liquidity and correspondent simulator charter made the new project standalone. Versions 0.2 to 0.7 removed Aureon dependencies, added forecasting and exception standards, and settled on four client segments. The economics section drew on Columbia’s Technology Management Module 12. | The project acquired an explicit unit of work: a decision about a payment or cash position under a client mandate, with an accountable person and a record of the outcome. |
| December 1, 2026, late evening | Two model reviews challenged charter assumptions. Versions 0.8 to 0.12 addressed uncertain settlement, aggregate limits, the point at which dispatch becomes committed, legal-entity roles and evidence. Version 0.12 records Bill’s approval of Annex G at 10:31 p.m. Eastern and carries decisions D15 to D18 forward. | A hold on version 0.9 was an intermediate review conclusion. Annex G subsequently established the approved starting parameters. The charter retains older draft language, so use the version history and later build orders when interpreting status. |
| December 2, 2026 | PERMUTATIO advanced through the accounting core, message lab, investigations, route selection, sweeps, release controls, correspondent banking and a common release path. External review generated repairs and regression tests. | The code and reviewed build orders became the evidence for implementation. Earlier briefs remain evidence of the problems that motivated later changes. |

## 2. What the receiving team is inheriting

Bill owns the policy and product decisions. The charter credits Claude as author, and the disposition credits Claude with implementing review fixes under Bill’s direction. Grok and ChatGPT reviewed charter iterations. The later code-controls review names OpenAI Daybreak as the external AI reviewer. These roles matter when attributing authorship and weighing the independence of assurance.

| Name | Role in the project history |
|---|---|
| Treasury-as-a-Service | The commercial and operating thesis: give an institution a common way to position cash, route payments, invest surplus cash and resolve exceptions across providers. |
| Project Kaladan | The 2025 treasury concept and later the capital-routing layer in Aureon. Its historical documents explain product intent. |
| Aureon | A related capital-markets governance research platform. Its authority model influenced the thinking. The PERMUTATIO charter expressly removes Aureon dependencies. |
| A001 / PERMUTATIO | A001 is the early simulator charter identifier. PERMUTATIO is the named project and repository to use for the executable build and its governing documents. |

The charter defines four policy packs on one accounting and decision core. Retail introduces consumer permissions and product eligibility. Commercial covers supplier payments and delegated approval. Large Multinational Corporate adds group entities, pooling, virtual accounts and an in-house bank. Institutional adds correspondent relationships, account limits and foreign-exchange settlement concerns. A policy pack describes the intended differences. Runnable coverage varies by segment.

## 3. What the simulator actually does

| Build | Capability and operator consequence |
|---|---|
| Order 0 | Separate double-entry books by legal entity, a clock with dated reference data, and cash reservations. A reservation reduces what the next payment can spend. An unresolved original retains its reservation. |
| Orders 1 and 1H | The message lab accepts a client instruction, emits interbank messages, records responses, posts cash, produces a statement and replays the day. Hardening addressed beneficiary continuity, excess returns, late rejection, restart, duplicate identity and client disclosure. ISO 20022 is the financial messaging standard used for the lab’s messages. |
| Order 2 | The investigation distinguishes a payment held by a clearer from a settled interbank payment still under inquiry at the beneficiary’s bank. Missing evidence leaves the original unresolved. Later contradictory evidence creates a named exception. |
| Order 3 | Route selection checks the value date, cutoff, finality and funding before comparing eligible routes by cost and speed. The explanation records why alternatives lost. Some rail hours are synthetic, and an unverified window cannot establish reachability. |
| Order 4 | A two-person sweep agreement governs investment of excess cash in a money market fund. The planner protects a cash target and a forecast allowance. Redemption proceeds become spendable when they settle. The allowance can be supplied to the rules engine before a forecasting model exists. |
| Orders 5 and 7 | Approval is tied to the exact order. The engine checks the mandate, human authority, screening and halt state at release. Order 7 routes message-lab payments and sweep legs through that common path. Named agent identities exercise permissions in rules code. No language model acts for them. |
| Order 6 | The correspondent gate checks whether the respondent relationship is approved, nested banks are disclosed, required information is present and the account stays within its overdraft limit. A vostro is another bank’s account on the servicing bank’s books. Its counterpart, the nostro, is reconciled from the account owner’s perspective. |
| ATRIUM and PRAETORIUM | ATRIUM shows the client’s view. PRAETORIUM shows the bank’s operating picture, decisions and exceptions. Phase A reads engine-generated snapshots. Screen buttons do not execute transactions. |

**Scope boundary.** The five design currencies are the US dollar, euro, pound sterling, Japanese yen and Swiss franc. The repository describes US, euro and UK calendars, disabled yen and Swiss-franc legs, and a US-dollar message lab. Synthetic fees and timings support demonstrations. Foreign-exchange execution, advanced name matching, fraud screening, forecasting models and agent models remain unbuilt. Validation against an ISO 20022 schema establishes message structure. The repository still flags confirmation of the exact Swift cross-border and Fedwire usage versions as open.

## 4. Research behind the design

| Primary source | What the source establishes | Implication for the simulator |
|---|---|---|
| BNY and Goldman Sachs, July 23, 2025 [1] | Investors could subscribe and redeem eligible money market fund shares through BNY, with mirrored tokens on Goldman Sachs’ platform. BNY retained the official books, records and settlement. Collateral use was presented as a future opportunity. | Keep fund ownership, redemption requested and cash settled as separate states. A token representing shares does not establish available cash. |
| Basel Committee on Banking Supervision, April 11, 2013 [2] | The intraday liquidity monitoring framework examines whether banks can meet payment obligations on time and includes stress scenarios. | Measure the lowest available cash and the timing of obligations during the day. A balanced closing statement can coexist with a missed midday deadline. |
| Principles for Financial Market Infrastructures, April 2012, Principle 8 [3] | A financial market infrastructure should define when settlement is final and when an instruction becomes irrevocable. | Every modeled rail needs an explicit evidence rule for finality. Client approval, message dispatch, interbank settlement and beneficiary credit are separate observations. |
| Federal Reserve Financial Services, Fedwire Funds Service and business continuity guide [4 to 5] | Processing debits and credits the participating banks’ reserve accounts. Successfully processed messages carry accountability identifiers. Confirming credit to the ultimate creditor is a separate inquiry. | The investigator needs both the location of the last confirmed event and the evidence for it. An absent receipt leaves uncertainty. A simulated Fed receipt supports the interbank conclusion within the scenario. |

**Economic conclusion.** The charter identifies four possible sources of value: fewer losses and repairs, less external spend, less capital tied up, and a different allocation of work between agents and people. It predicts that capital efficiency could be the largest lever. That is a hypothesis. A credible experiment would replay the same synthetic day with and without the sweep policy, holding payment demand, opening balances, deadlines and fund settlement terms fixed. Report time-weighted idle cash, missed obligations, duplicate payments, repair minutes and fund income separately. Released cash is a balance-sheet quantity. Expense savings require an actual change in spend. No measured return on investment or client demand was established by this review.

## 5. What review changed and what remains open

At commit `45460bd`, the independent-review brief explicitly stated that the message lab and sweep engine could execute outside the release engine. It was accurate for that review target. The later Order 7 README records a common release path for both. A hand-off based on the brief alone would tell the next engineer to rebuild functionality already present.

The December 2 controls disposition accepted **15 findings**, recorded **12 fully fixed** and **3 partly fixed**, and reported the suite growing from **218 to 260 passing tests** at that review stage. That count belongs to the disposition. A later successful automated run is independently visible for the hand-off commit. Its status alone gives no new test count.

The most important correction concerned the source of decision facts. A resolution record could disagree with a later settlement receipt. A caller’s screening list could omit a party named on the order. A dated cash view could treat already committed funds as available. The fixes made the receipt authoritative for execution, the order authoritative for required parties, and the ledger authoritative for cash. That principle should survive future model integration.

| Open item | What the successor needs to establish |
|---|---|
| Review F09, concurrent decisions | Demonstrate the relevant behavior with two independent writers. The disposition also records that payment-reference uniqueness depends on a transactional recheck. |
| Review F11, release replay | Reconstruct a release from recorded mandate and reference versions, compare the full outcome, and document which types of record alteration the controls can detect. A message-day replay already exists and serves a different purpose. |
| Review F14, installation | The documented run path is a repository checkout. Verify a standalone installed package can find its schemas and reference data before distributing that installation method. |
| Charter decisions D15 to D18 | The charter carries forward first retail demonstration scope, first multinational flow, public access and biometrics. Check later signed build orders before treating a charter-level item as an implementation decision. |
| Rail and message fidelity | Confirm current operator usage profiles and versions, replace synthetic rail assumptions with dated operator sources, and preserve the distinction between disabled, unverified and supported routes. |
| Economic validation | Establish the baseline commercial scenario and outcome measures before attributing value to a forecasting model or agent. |

## 6. Receiver’s first session

1. **Pin the build.** The hand-off uses commit `e9ffcdb9a1a8dc49691ada2d731b414c61fc5c97`. Start from the README at that revision, the version 0.12 charter and the review disposition. The repository’s continuous integration check, run 57, completed successfully on that exact commit. [6 to 9]
2. **Follow one payment before touring the screens.** Use Python 3.12 or later and the uv package manager. The commands below are the repository’s documented entry points. Compare the two investigation runs. Record the last confirmed event, which institution owns the next inquiry and whether the original funds remain available.
3. **Inspect the accounting evidence.** In the scripted day, compare the payment reference and beneficiary across the instruction, interbank message, response, statement and ledger. Record whether reconciliation and replay agree. Then run the release and sweep demonstrations to see who can authorize and when cash becomes spendable.
4. **Choose the next decision.** For engineering assurance, take F09 or F11 and record the result against the pinned baseline. For treasury research, run the matched sweep experiment in §4. For client demonstration, use the commercial supplier-payment investigation. It already connects the business question to observable evidence.

~~~bash
git clone https://github.com/br-collab/PERMUTATIO-.git
cd PERMUTATIO-
git checkout e9ffcdb9a1a8dc49691ada2d731b414c61fc5c97
uv sync
uv run pytest -q
uv run permutatio demo --out demo-out
uv run permutatio live --beneficiary "Corbel Packaging" --amount 75000 --break-at clearer
uv run permutatio live --beneficiary "Corbel Packaging" --amount 75000 --break-at beneficiary-bank
uv run permutatio release
uv run permutatio sweep
~~~

## Source register

Historical material comes from retrieved conversations on the dates in §1 and the November 3, 2025 correspondence titled *Project Kaladan: Treasury Infrastructure Framework*. Useful search terms for the earlier design work are *Project Kaladan: Use Case*, *Project Kaladan Capstone Outline* and *XDC Digital Treasury Concept Note*. These are conversation-reported artifact titles. The primary evidence for the simulator is the pinned repository.

1. [BNY and Goldman Sachs launch tokenized money market funds solution, July 23, 2025](https://www.bny.com/corporate/global/en/about-us/newsroom/company-news/bny-and-goldman-sachs-launch-tokenized-money-market-funds-solution.html)
2. [Basel Committee, Monitoring tools for intraday liquidity management](https://www.bis.org/publications/201304-standards-monitoring-tools-intraday-liquidity-management)
3. [Bank for International Settlements, Principles for Financial Market Infrastructures, Principle 8](https://www.bis.org/committees/cpmi/pfmi/overview)
4. [Federal Reserve Financial Services, Fedwire Funds Service](https://www.frbservices.org/financial-services/fedwire-funds-service/)
5. [Federal Reserve Financial Services, Fedwire Funds Service Business Continuity Guide](https://www.frbservices.org/financial-services/fedwire-funds-service/fedwire-funds-service-business-continuity-guide/)
6. [PERMUTATIO repository, pinned hand-off revision](https://github.com/br-collab/PERMUTATIO-/tree/e9ffcdb9a1a8dc49691ada2d731b414c61fc5c97)
7. [Policy charter v0.12 with revision history and approval record](https://github.com/br-collab/PERMUTATIO-/blob/e9ffcdb9a1a8dc49691ada2d731b414c61fc5c97/docs/governance/PERMUTATIO-POL-001-v0_12.md)
8. [Review CTRL-1 disposition and outstanding work](https://github.com/br-collab/PERMUTATIO-/blob/e9ffcdb9a1a8dc49691ada2d731b414c61fc5c97/docs/reviews/REVIEW-CTRL-1-disposition.md)
9. [GitHub Actions run 57 for the hand-off revision](https://github.com/br-collab/PERMUTATIO-/actions/runs/46987136653)

## Annex A (2 Dec 2026, 18:25 US Eastern): verification by Claude

Added after reading the hand-off against the repository. The body above is unchanged except for two mechanical edits: range dashes are written as "to" under the house style, and the link in source 1 had a stray suffix (`%5D.html`) that made it fail; it now points to the release.

| Claim | Checked against | Result |
|---|---|---|
| Pinned commit `e9ffcdb` | `git log` on main | Correct. It is the merge of pull request #29 (the README guided tour) and is the tip of main at 18:25. |
| CI run 57 succeeded on that commit | GitHub Actions API | Correct: run 57, workflow `ci`, conclusion success, head `e9ffcdb`. |
| Annex G approved at 10:31 p.m. Eastern, 1 Dec 2026 | Charter v0.12, revision line and Annex G heading | Correct (recorded as 22:31 US Eastern). |
| BNY and Goldman Sachs release, 23 Jul 2025: BNY keeps the official books, records and settlement; tokens mirror the shares | BNY newsroom page | Correct. |
| Test count | `uv run pytest` at `e9ffcdb` | 301 passed. The 218 to 260 figure in section 5 is the CTRL-1 disposition's count at that stage, as the document says. |

**Status notes at the pinned commit** (additions to the open-items table in section 5, not replacements):

- **F09, concurrent decisions:** partly demonstrated since the hand-off's review stage. Pull request #28 (Daybreak's review of Order 7) added `tests/review/test_f09_dispatch.py`, in which a second lab instance on the same database turns on the halt, or settles the original at the Fed, between release and dispatch; both are refused under the write lock. Still to show: two writers racing at the release commit point itself.
- **F11, release replay:** replay now carries mandate changes and revocations (`tests/review/test_f11_mandate_replay.py`). The release replay verifier the table describes is still not built.
- **Added in #28, not in the table:** dispatch keeps the approved value date or holds the payment (`test_f16_dispatch_value_date.py`), and sweep legs are funded together and roll back if cash falls short (`test_f17_sweep_funding.py`).

## Annex B (5 Dec 2026): a second external signal, Coutts and Franklin Templeton

An addition to the research table in section 4, not a replacement. Source: [Coutts and Franklin Templeton complete innovative tokenised money market fund trade, NatWest Group press release, 4 December 2026](https://www.natwestgroup.com/news-and-insights/news-room/press-releases/2026/coutts-and-franklin-templeton-complete-innovative-tokenised-mone.html).

| What the release establishes | What it leaves open | Implication for the simulator |
|---|---|---|
| Coutts (a NatWest private bank) subscribed to a Franklin Templeton tokenised money market fund on the Benji platform, on a public blockchain, paying with Coutts tokenised bank deposits rather than a stablecoin. Archax supported the trade and provided custody. Described as a proof of concept and the first such trade in the UK. The stated aim is to cut the time capital sits uninvested; moving deposits between investments "can currently take several working days." | The blockchain, the fund's name, the transfer agent and the official register are not named. Whether settlement was intraday or round the clock is not stated ("intraday yield capabilities" is described as a platform feature). No regulator is named for the trade. "Natively onchain" is Franklin Templeton's own description. | Where BNY and Goldman Sachs (section 4, source 1) mirrored shares while BNY kept the official books, this trade uses a fund described as native on chain and settles with a deposit token. The question in Why 2 of `docs/ARCHITECTURE.md` (what evidence shows it arrived) then depends on which record is official: the fund's register, the chain, or the bank's ledger behind the deposit token. The simulator already models a tokenized fund class, an on-us tokenized deposit rail and a tokenized deposit product gated on a verified deposit claim (rule B28). It does not yet record, per fund, which record is authoritative for ownership and settlement. |
