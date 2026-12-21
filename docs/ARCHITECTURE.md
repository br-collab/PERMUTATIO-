# PERMUTATIO architecture, and why it exists

> **SIMULATOR, NO REAL MONEY, NOT A BANK.** Every institution, person, account and amount here is fictional. Nothing connects to a payment system, a bank, a fund or a market.

**Bottom line up front.**
**Who:** Bill Ravelo built PERMUTATIO, as the working form of the Treasury-as-a-Service (TaaS) thesis he has written about since July 2025.
**What:** a payments, liquidity, correspondent banking and foreign exchange (FX) simulator in which AI agents do the work, a deterministic release engine executes, and people hold the authority.
**Where:** this repository; the two screens under `ui/`; the walkthrough page under `docs/walkthrough/`.
**When:** built in build orders 0 to 49 between 1 and 21 December 2026, each merged only on green continuous integration (CI), 1,010 tests passing on main. The 9 December Daybreak review and its fixes are recorded in `docs/governance/REVIEW-DAYBREAK-2026-12-09.md`.
**Why:** because the hard part of moving money is not sending it. It is knowing what is truly available, who may commit it, and what evidence proves it arrived. As AI agents take over the work, those three answers have to live in code that an agent cannot talk its way around.

This page has three parts. **Part 1** is the why, in Bill's words where he gave them, each with its source. **Part 2** is the architecture, and every piece of it points back to a reason in Part 1. **Part 3** is how to read the project, by who you are and how much time you have.

---

## Part 1. The why

### Why 1. The servicing layer decides whether money moved

At Computershare, Bill worked a payment that had gone silent. In his words:

> "We didn't get a FEDWIRE number and that is when we realized that the issue was with the USD clearer."
> (Source: `docs/governance/ORDER-PERMUTATIO-2-v0_1.md`, header.)

The lesson is that a payment's status is not a field someone types. It is evidence from the network. A Fedwire reference (the IMAD, Input Message Accountability Data) means the Federal Reserve accepted the payment and settlement is final; no reference means there is no evidence the payment ever reached the Fed. Those two cases need opposite actions (chase the clearer, versus chase the beneficiary's bank and never resend), and a system that cannot tell them apart will either pay twice or tell a client something false.

**What it became in the build:** the message lab models all four hops (Talvane Bank, the US dollar clearer, Fedwire, the beneficiary's bank), the Fed receipt is the authoritative fact for "did it go", a silent payment is never resent, and a late settlement after a "not executed" decision raises an exception instead of vanishing. See the *Silent payment* workflow in the walkthrough and `tests/order_2/test_where_did_it_stop.py`.

### Why 2. The real question is operating authority

The TaaS thesis began on 23 July 2025 with the BNY and Goldman Sachs tokenized money market fund announcement and grew into a question about operating authority:

> "If a bank can see cash, fund shares and payment instructions across platforms, who decides what is available, who may commit it, and what evidence shows that it arrived?"
> (Source: `docs/history/TAAS-HISTORY-AND-HANDOFF-v0_1.md`, opening.)

**What it became in the build:**
- *What is available* is computed, never stored: only settled cash counts, a fund redemption request is not cash until it settles, and a reserved debit reduces spendable cash at once (`ledger.py`, `reservations.py`, `tests/review/test_f03_spendable_cash.py`).
- *Who may commit it* comes from one register of people and their entitlements (`data/people.json`, read by `Directory.load()` in `release.py`). Two logins of one person are one person.
- *What evidence shows it arrived* is the receipt from the network, as in Why 1.

### Why 3. A rule in a prompt is not a control

The charter records what Bill's own earlier agent build showed: "a rule living only in a prompt is not enforced." It also records the regulatory reality that the bank answers for every action an agent takes.

> "Agents perform as close to 100% of the work as possible ... They hold no new authority."
> (Source: `docs/governance/PERMUTATIO-POL-001-v0_12.md`, section 1.)

**What it became in the build:** the three-way split that runs through every module. Agents propose and stage (tiers A0 to A2). Deterministic rules code releases. People authorize, either for one order or once, up front, through a standing instruction (the way a signed sweep agreement already works in banking). No agent holds release authority, and a refusal reason is never returned to the agent that asked, so an agent cannot learn its way around a control (charter section 2, principle 4).

### Why 4. The economics have to be measured, not assumed

The charter's economic thesis comes from Columbia Technology Management PS5128, Module 12 (Dr. Sedighi, 1 December 2026): "AI can change what makes a cost necessary," across four constraints. PERMUTATIO is designed against all four:

| Constraint | What PERMUTATIO is built to change |
|---|---|
| Economic leakage (retain value otherwise lost) | Fewer repairs, returns, duplicates and sanctions false positives; bad instructions stopped before release |
| External spend (buy less) | Screening, investigations and reconciliation done by agents instead of outsourced queues |
| Capital intensity (employ less capital) | Forecasting plus sweeps reduce idle balances and intraday buffers; expected to be the largest lever, **to be measured, not assumed** |
| Work architecture (assemble capability differently) | Agents do the work, code releases it, people hold authority |

The same charter lists the counterweights: many agentic AI projects are expected to be cancelled, agent abuse is a growing breach source, freed capacity is not savings until redeployed, and regulators will keep autonomy behind the technology. That is why authority stays with people (charter section 0).

### Why 5. Control by design, plus transparency

Bill's positioning, recorded in the charter on 1 December 2026: **control by design plus transparency.** The client, the operator and the examiner can all see price, status and the controls behind them. The charter is explicit that visibility alone proves nothing, so every public claim must point to a tested enforcement outcome (charter section 1A, rule B32).

**What it became in the build:** two screens fed from the real engine (not hand-written mock data), a dictionary that spells out every status word, a readiness panel that names what the picture cannot see and who owns each gap, and a test behind every claim on this page.

### What the why does not claim

- PERMUTATIO is not a bank, a payment system or a compliance certification. It models obligations as controls with evidence; anyone relying on a regulatory point must verify it against current primary sources or counsel.
- The economic case (Why 4) is a hypothesis. The simulator is built to measure it; it has not proven it.
- Agents here are named identities exercising permissions in rules code. No language model acts in the simulator today. The architecture is built so that when one does, it inherits the same boundary.

---

## Part 2. The architecture

### One sentence

**Agents do the work, code releases it, people hold the authority, and every decision leaves evidence that can be replayed.**

### The whole system on one page

```mermaid
flowchart TB
  PEOPLE["<b>People: the authority</b><br/>client approvers, bank operations and risk,<br/>senior management, treasury roles<br/>approve exact orders, sign standing instructions, halt"]
  AGENTS["<b>Agents: the work, tiers A0 to A2</b> (Why 3)<br/>intake, sweep, fx, correspondent, liquidity, service<br/>stage and propose only"]
  REG["<b>Registers: one source per fact</b><br/>people.json, mandates, standing instructions,<br/>watch list, reference data, rails, FX policy"]
  ENGINE["<b>Deterministic engines: the release</b> (Why 2, Why 3)<br/>reservations, rail gate and clock, screening service,<br/>release engine with one commit point,<br/>sweeps, FX desk, correspondent gate"]
  DEC["<b>Decision register</b><br/>every HOLD becomes a record<br/>with an owner and a clock"]
  RECORD["<b>Record: the evidence</b><br/>double-entry ledger per legal entity,<br/>append-only event store, replay"]
  STREET["<b>Simulated street</b> (Why 1)<br/>ISO 20022 messages, USD clearer,<br/>Fedwire, beneficiary bank"]
  SCREENS["<b>Screens: transparency</b> (Why 5)<br/>ATRIUM for the client,<br/>PRAETORIUM for the bank"]

  AGENTS -- "stage" --> ENGINE
  REG -- "read at the point of action" --> ENGINE
  PEOPLE -- "authorize" --> ENGINE
  ENGINE -- "HOLD" --> DEC
  DEC -- "a person decides" --> PEOPLE
  ENGINE -- "post and record" --> RECORD
  ENGINE -- "release" --> STREET
  STREET -- "receipts decide the status" --> RECORD
  RECORD -- "snapshot" --> SCREENS
  SCREENS -- "what people see" --> PEOPLE
```

Three things feed the engine: agents bring work, registers bring facts, people bring authority. Only the engine releases. Agents have no arrow to the street, so everything that leaves passes the engine, and the street's receipts, not anyone's opinion, set the status in the record.

### The layers

| Layer | Modules | What it owns | Why it exists |
|---|---|---|---|
| Money and time | `money.py`, `clock.py`, `settlement.py` | Exact decimal amounts (floats refused); calendars, cut-offs and windows; value dates from settlement cycles held as data | A weekend is not an error and a missed cut-off is not a failure. Time is an input to every decision. |
| Reference data | `refdata.py`, `data/*.json` | Entities, the role matrix, limits, clients, rails, calendars, versioned with effective dates | Code reads rules; it never hard-codes them. A changed limit is a data change with a version, not a code change. |
| Registers | `data/people.json`, `data/watchlist.json`, mandates and standing instructions in `release.py` and the message lab | Who may approve for whom; who may screen; client limits and sweep agreements | One authoritative source per fact (the CTRL-1 lesson, below). |
| Decisions | `reservations.py`, `rails.py`, `record.py` | Whether cash can be reserved; which rail can carry a payment and why the others lost | Pure functions over one recorded input object, so replay can prove a decision years later without asking live systems. |
| Release | `release.py`, `screening.py` | The agent boundary, approvals bound to an order digest, mandates, the emergency halt, the single commit point | The only path from a staged order to the street (Why 3). |
| Workflows | `messages/lab.py`, `sweeps.py`, `correspondent.py`, `fx.py`, `decisions.py` | Payments end to end; sweeps under a two-person standing instruction; the correspondent gate; corporate FX hedging with segregated duties; decisions handed to people | Each is a way money or risk moves, and each releases through the same engine or the same pattern. |
| Record | `ledger.py` and the event store | Double entry per legal entity; append-only events; balances derived, never stored | The books are the evidence. Corrections are reversing events, never edits. |
| Messages and street | `messages/model.py`, `messages/schema.py`, the `Street` in `messages/lab.py` | `pain.001`, `pacs.008`, `pacs.002`, `pacs.004`, `camt.029`, `camt.053`, `camt.054`, `camt.056`, validated against the official ISO 20022 schemas; a deterministic clearer, Fedwire and beneficiary bank | The network's answer is the status (Why 1). |
| Screens | `scripts/export_snapshot.py`, `ui/` | ATRIUM and PRAETORIUM, fed by a snapshot the real engine produces | Transparency, with the client seeing only its own data (Why 5). |

### The spine: one payment, start to finish

Every other workflow hangs off this one.

```mermaid
sequenceDiagram
  autonumber
  participant C as Client approver
  participant I as Intake agent
  participant R as Reservations
  participant S as Screening service
  participant E as Release engine
  participant L as Ledger and event store
  participant N as Clearer, Fedwire, beneficiary bank

  I->>R: Instruction (pain.001) asks to reserve settled cash
  R-->>L: Decision, posting and reservation in one transaction
  I->>E: Stage the order with a fingerprint of the instruction
  S->>E: One authoritative result per party on the order
  C->>E: Approve the exact order (digest bound), second channel above the threshold
  E->>E: Commit point: halt, order version, screening, mandate, daily limit, rechecked together
  E-->>L: RELEASE_INTENT recorded
  E->>N: pacs.008, only if the UETR is unused, the intent exists and the halt is off
  N-->>L: pacs.002 and the Fed receipt (IMAD, OMAD) decide the status
  Note over N,L: No receipt past cut-off: chase the clearer, never resend
```

If any check fails, the payment is HOLD (waits for a person, cash stays reserved) or BLOCK (refused, nothing posted or sent). An outcome nobody can see is INDETERMINATE: funds stay reserved and nothing is resent.

### The design rules, and the evidence for each

Each rule is code, and each has tests that fail if the rule stops holding.

| Rule | What it means | Evidence |
|---|---|---|
| **One authoritative source per fact** | Each decision takes its facts from one source at the point of use: the Fed receipt for execution, the order for the parties to screen, the directory for people, the ledger for spendable cash, the mandate for its currency. A contradiction becomes an exception for a person, never a silent choice. | Adopted after the external review CTRL-1 found that "the weakest design assumption is that separately supplied descriptions of a transaction agree" (`docs/reviews/REVIEW-CTRL-1-disposition.md`); `tests/review/` |
| **Agents propose, code releases, people authorize** | No agent can approve, release, halt or lift a halt. An agent approving its own order, one person using two logins, and an instruction hidden in a screening note are all refused. | `tests/order_5/test_release.py`, `tests/order_7/test_one_release_path.py`; `uv run permutatio release` |
| **One release path** | Message-lab payments and sweep legs both release at the same single commit point, under a mandate or a standing instruction. A committed release is returned as committed on retry instead of being run twice. | `tests/order_7/`, `tests/review/test_f17_sweep_funding.py` |
| **Unknown means no** | An unsourced calendar, an unverified rail window, an empty role-matrix cell, a disabled currency, stale market data or a missing mandate never resolves to "go". | `tests/order_1h/`, `tests/order_3/`, `tests/order_8/test_fx.py` |
| **Decisions are pure and replayable** | A decision is a function of one recorded input object; replay reruns it on the recorded inputs, never on live data. | `tests/order_0/test_order_0.py` (test 16, replay uses recorded values, not live ones); the demo replays its whole day and exits non-zero on any mismatch |
| **The record refuses edits** | Database triggers abort any update or delete on events and posting lines. Balances are derived. | `tests/order_0/` |
| **Finality is a fact, not a status** | Each rail has a finality class and its own transition table. A queued payment is not a failed one; resending it would pay twice. | `tests/order_2/`, `tests/order_3/` |
| **Segregation of duties** | In FX, five different roles touch one trade: the agent proposes, the treasurer approves, technical accounting designates, the trader executes, operations confirms. The approver never trades and the trader never confirms. | `tests/order_8/test_fx.py` (each control disabled in turn was caught; see ORDER-PERMUTATIO-8 section 2) |
| **Only the official record settles** | Each fund states which record is official: the transfer agent's register, a token that mirrors it, or a register native on a chain. Shares settle only on evidence from that record; a chain transfer counts at the fund's finality threshold. A deposit token pays only as a verified deposit claim. | `tests/order_9/test_official_record.py` (each control disabled in turn was caught; see ORDER-PERMUTATIO-9 section 3) |
| **A model is a controlled thing** | A forecast is never a number alone: it carries an interval, drivers and the model version. A model sizes nothing until someone independent of its builder signs the exact version; it is monitored on the side that hurts at each decision deadline, and a breach stops it and sends it to a person. A champion is promoted only if it is no worse than the simple baseline on stress cases held out of its selection. | `tests/order_10/test_forecast_fx.py`, `tests/order_12/test_daily_recon_promotion.py` (each control disabled in turn was caught; see ORDER-PERMUTATIO-10 section 2 and ORDER-PERMUTATIO-12 section 3) |
| **Untrusted input stays data** | Incoming XML is parsed with external entities and network access off. | `tests/security/test_untrusted_xml.py` |

### The workflows on top of the spine

| Workflow | Module | What a person still owns | Walkthrough section |
|---|---|---|---|
| Payment release | `messages/lab.py`, `release.py` | Approving the exact order | Payment release |
| Silent payment | `messages/lab.py` (the `Street`) | Two different people resolve "not executed", only on the clearer's written confirmation | Silent payment |
| Sweeps | `sweeps.py` | Two people sign the agreement; a person sets the mandate | Sweeps |
| FX forecasting and payroll | `forecast.py`, `model_risk.py`, `fx_forecast.py`, `payroll_chain.py` (ORDERS 10 and 11) | Model validation signs; the treasurer owns a stopped model; order 8's five roles decide every trade | `uv run permutatio fx-forecast` |
| Daily cash and reconciliation | `daily.py`, `recon.py`, `forecast.promote` (ORDER 12) | Bank model risk signs the daily model; treasury operations owns every reconciliation break | `uv run permutatio cash-day` |
| Conditional hold | `escrow.py` (ORDER 15) | The named attestor confirms; the escrow officer and a second person override; the sanctions officer decides a blocked hold | `uv run permutatio escrow` |
| Across a weekend | `weekend.py` (ORDER 14) | The treasurer approves every instruction; the payee agrees any new payment time; credit approves any facility use | `uv run permutatio weekend` |
| Hour by hour, every account | `intraday.py`, `recon.reconcile_all` (ORDER 13) | Bank model risk signs the hourly model; credit approves any facility use; each account's own person works its breaks | `uv run permutatio intraday`, `uv run permutatio recon` |
| Tokenized funds | `sweeps.py` (ORDER 9) | Two people consent to tokenized funds in the signed agreement; settlement waits for the official record | `uv run permutatio token-sweep` |
| Corporate FX hedging | `fx.py` | Approve, designate, trade, confirm, each a different person | FX hedging |
| Correspondent banking | `correspondent.py` | Senior management approves relationships; a person approves each due diligence refresh | Correspondent gate |
| Decisions | `decisions.py` | The owner, or senior management on escalation, decides; status is computed, never typed | Decision register |

### Deliberately not built yet

Payments in the message lab are US dollar only; yen and Swiss franc products are disabled; screening is exact-match on a fictional list; forecasts and market data are synthetic files; there is no FX treasurer screen yet; FX covers forwards only. The full list, with owners, is in the README status table and in each build order's "Not built" section.

---

## Part 3. How to view it

Pick the path that matches you. Each path is a list of things to open in order, with the question each one answers. You do not need to read code for the first two.

### Path A. Ten minutes: the executive or the classmate

1. **This page, Part 1** (3 minutes). Question: why would anyone build this?
2. **The walkthrough page** (`docs/walkthrough/index.html`; open it in a browser, since GitHub shows only its source). Look at the two screens first, then the *Payment release* diagram (4 minutes). Question: what does a bank and a client actually see?
3. **The "Who does what" table** at the bottom of the walkthrough (1 minute). Question: where exactly does the agent stop and the person start?
4. **The README "Status" table** (2 minutes). Question: what is real today and what is not?

### Path B. Thirty minutes: risk, compliance, audit or operations

1. Path A, steps 1 to 3.
2. **The *Silent payment* workflow** in the walkthrough, then `docs/governance/ORDER-PERMUTATIO-2-v0_1.md` section 1. Question: does the system know the difference between "not sent" and "sent but not credited"?
3. **The design rules table above.** Pick any two rules and open the test file named as evidence. Question: is the control enforced, or only described?
4. **`docs/reviews/REVIEW-CTRL-1-findings.md` and `REVIEW-CTRL-1-disposition.md`.** Question: when an outside reviewer found weaknesses, what changed, and is there a test for each fix?
5. **The charter, sections 1, 2 and 8** (`docs/governance/PERMUTATIO-POL-001-v0_12.md`). Question: is the authority model written down before the code, and does the code match it?

### Path C. Sixty minutes: the engineer

1. Path A, step 1, then Part 2 of this page.
2. Run it:
   ```bash
   uv sync
   uv run pytest -q                                  # 1,010 tests
   uv run permutatio release                          # each control, tried and refused
   uv run permutatio live --beneficiary "Corbel Packaging" --amount 75000 --break-at clearer
   uv run permutatio fx                               # the FX month, end to end
   ```
3. Read `permutatio/release.py` from the top: the directory, the order digest, `_after_approval()` and the commit point. Then `permutatio/messages/lab.py`, `_apply_send`, to see the dispatch rechecks.
4. Read one build order end to end, for example `docs/governance/ORDER-PERMUTATIO-7-v0_1.md`: requirement, test, decision, and what was not built.
5. Try to break a rule. Comment out one check in `release.py` or `fx.py` and rerun the tests. A test should fail; if none does, that is a finding.

### How to read the diagrams

- Diamonds are checks. Every arrow out of a diamond is labelled PASS, HOLD or BLOCK (or "refused").
- HOLD always lands on a person. BLOCK always means nothing moved.
- The diagrams are drawn from the code paths, not from intent. Their Mermaid sources sit in `docs/walkthrough/flows/`, so a change to a workflow changes its picture in the same pull request.

### How to check a claim on this page yourself

Every claim here names either a file, a test or a command. If a claim has none of those, treat it as a design intention, not a fact, and raise it through the challenge intake the charter describes (section 1A).

---

## Sources

- Charter: `docs/governance/PERMUTATIO-POL-001-v0_12.md` (sections 0, 1A, 1, 2, 8).
- Build orders: `docs/governance/ORDER-PERMUTATIO-0` to `ORDER-PERMUTATIO-8`, especially ORDER-PERMUTATIO-2 (the Computershare incident) and ORDER-PERMUTATIO-7 (one release path).
- History: `docs/history/TAAS-HISTORY-AND-HANDOFF-v0_1.md`, which cites the public announcement [BNY and Goldman Sachs launch tokenized money market funds solution, 23 July 2025](https://www.bny.com/corporate/global/en/about-us/newsroom/company-news/bny-and-goldman-sachs-launch-tokenized-money-market-funds-solution.html).
- Reviews: `docs/reviews/REVIEW-CTRL-1-findings.md` and `REVIEW-CTRL-1-disposition.md`.
- Walkthrough: `docs/walkthrough/index.html`.
