# PERMUTATIO

[![ci](https://github.com/br-collab/PERMUTATIO-/actions/workflows/ci.yml/badge.svg)](https://github.com/br-collab/PERMUTATIO-/actions/workflows/ci.yml)

> **SIMULATOR, NO REAL MONEY, NOT A BANK.**
> Every entity, client, account and identifier in this repository is fictional. Nothing here connects to a payment system, a bank, a fund or a market data source.

PERMUTATIO is a G5 payments, liquidity and correspondent banking simulator. It models how one fictional banking group could serve retail customers, commercial companies, large multinational corporates (LMNC) and financial institutions on one platform: cash accounts, cross-currency payments, tokenized deposits, money market fund (MMF) sweeps in fiat and tokenized share classes, and a correspondent bank platform.

The design principle is **control by design**. Agents will do the work, a deterministic release engine will execute, and humans hold the authority. The controls are written as code and tested as code, not written into prompts.

## Why it exists

**The question behind it.** If a bank can see cash, fund shares and payment instructions across platforms, who decides what is available, who may commit it, and what evidence shows that it arrived? Money is starting to move around the clock, through tokenized deposits and funds, with software agents doing more of the work. The hard part is no longer moving money faster. It is knowing, at every step, who had the authority to move it and proof that it moved.

**Five reasons, each one built into the code** (the full case, with sources, is Part 1 of [ARCHITECTURE.md](docs/ARCHITECTURE.md)):

1. **The network's receipt is the truth.** A payment that goes silent is the dangerous case: resend it and the client may pay twice; assume it failed and the client is told something false. PERMUTATIO treats the Fedwire receipt as the only proof a payment went, and never resends a silent one. The lesson comes from a real payment Bill worked at Computershare.
2. **Authority is the real problem, not speed.** What is available is computed from settled cash, never typed in. Who may commit it comes from one register of people and entitlements. What arrived is shown by evidence from the network.
3. **A rule in a prompt is not a control.** Agents propose, code releases, people authorize. No agent can release money, and a refused agent is never told why, so it cannot learn its way around a control.
4. **The economics have to be measured, not assumed.** Fewer repairs and duplicates, less outsourced work, less idle cash. These are hypotheses the simulator is built to test, not results it claims.
5. **Control by design, plus transparency.** The client, the operator and an examiner can all see price, status and the controls behind them, and every claim on the screens points to a test that fails if the control is switched off.

What it does not claim: it is not a bank, a payment system or a compliance certification, and no language model acts in it today. The boundary is built so that when one does, it inherits the same limits.

## What it does now

In one paragraph: five fictional banks in one group move money for retail, commercial, large multinational and bank clients. A payment is instructed, screened, approved by a person entitled for that client, and released once by a deterministic engine under the client's mandate. It is reserved against settled cash, sent as ISO 20022 messages, settled or rejected, reconciled to the bank's own books and replayed from the record. Agents may propose and may never release. Every refusal carries a rule and a registered reason that people see and the agent does not.

- **Payments and liquidity:** rails and a rail gate, sweeps into money market funds, FX hedging for a client's group treasury, cash forecasts with intervals, weekend positions, a conditional hold on a tokenized deposit, and a correspondent bank platform.
- **Fraud and call-back controls:** new or changed bank details are held until a different person calls back a number on file; only assigned bank staff may do it.
- **Know Your Agent (KYA):** each agent has a mandate, signs its handoffs, and is checked against a register. A breach is refused, noticed on a separate channel, alerted by policy and quarantines the agent. Signing keys rotate every 30 days by automation.
- **Ask it anything:** a read-only query layer (30 views, 38 worked examples) and an RDF graph with SPARQL examples.

**For a reviewer:** start with the [review guide](docs/REVIEW-GUIDE.md). It says what is enforced by structure, what by convention and what only by a test, what the last red team found, and how to check each claim.

**See it live:** start with [why it exists](https://br-collab.github.io/PERMUTATIO-/walkthrough/#why), then the [dashboards](https://br-collab.github.io/PERMUTATIO-/): PRAETORIUM (the bank), ATRIUM (the client) and the walkthrough, published from this repository on every change.

**Know Your Agent (KYA).** Open the [revocation case in PRAETORIUM](https://br-collab.github.io/PERMUTATIO-/praetorium.html#kya) to see who requested the investigation, which agent accepted it, and why its completed work went to a human. The example comes from the standalone advisory orchestration simulator. Run `python -m permutatio.orchestration_demo --kya-audit` to generate all four synthetic cases.

**Agent-to-agent foreign exchange negotiation.** Run the signed-payment acceptance case
with `uv run python -m unittest discover -s tests -p test_signed_payment.py -v`.
It requires OpenSSH with Ed25519 signing support. Two registered agents negotiate
indicative USD/EUR terms for a German supplier. Brightwell's agent signs the USD
75,000 funding instruction with a fresh synthetic key. The tests exercise the
ordinary human approval and release path, once with the agent mandate active and
once revoked. The active case sends one simulated USD message. Revocation before
release produces zero release intents and zero outbound messages, including after
restart and replay. The euro amount is indicative. This case ends at the USD
funding leg and does not book a currency trade or settle a euro payment.

## Why the name

The Romans had a word for moving money without moving coins. As quoted by the Federal Reserve Bank of New York's *Liberty Street Economics*:

> "Permutatio, the transfer of funds from place to place through paper transactions, was Rome's great contribution to ancient banking."
>
> Barlow, quoted in Del Negro and Tao, "Historical Echoes: Cash or Credit? Payments and Finance in Ancient Rome," *Liberty Street Economics*, 22 February 2013.

Two thousand years later the paper is ISO 20022 messages and the place to place is Fedwire, T2, CHAPS and CLS. The problem is the same: the money has to arrive, on time, once, in the right books.

## Try it in two minutes

Requires Python 3.12 or later and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/br-collab/PERMUTATIO-.git && cd PERMUTATIO-
uv sync
uv run permutatio demo --out demo-out
```

The demo runs one scripted business day through the real engine and narrates it: payments instructed (`pain.001`), reserved against settled cash, a payment above the ceiling held for a checker, payments sent (`pacs.008`), one settled (`pacs.002` ACSC), one rejected (RJCT), one gone silent past Fedwire's cut-off and refused a replacement, a cancellation confirmed by the street (`camt.029`) but resolved only by two different people, then the end-of-day statement (`camt.053`) reconciled to the ledger and the whole day replayed from the message log. Every message is written to `demo-out/` as ISO 20022 XML. The command exits non-zero if anything fails to reconcile, balance or replay.

No install? Open the repository's **Actions** tab, choose **demo-day**, then **Run workflow**. The story appears in the run summary and the messages download as an artifact.

**Let the audience choose.** `uv run permutatio live --beneficiary "Corbel Packaging" --amount 75000` (or the **live-demo** workflow, which asks for both in its Run form) sends a payment to whatever supplier and amount the room picks, lets it go silent past Fedwire's cut-off, refuses the resend, settles it late, and prints a trace of the supplier and amount at every stage. It ends by stating whether the chosen supplier, and only that supplier, was paid, and whether the books reconcile.

**Which rail?** `uv run permutatio route --currency USD --amount 25000000 --value-date 2027-03-03` asks the rail gate. It prints the decision, the funding answer and every rail it considered with why it lost (cut-off passed, above the scheme cap, finality too weak, costs more). Try `--at 2027-03-04T00:01:00+00:00` (after Fedwire closes) or `--rail FEDNOW` (a rail the client names is never swapped).

**Sweeps.** `uv run permutatio sweep` narrates a day: the excess goes into a government money market fund, payments drain the account, a redemption is placed, a payment asks the funding check and hears SWEEP_PENDING (not cash yet, so it waits and is never resent), then the fund pays and the payment is FUNDED.

**Agents propose, code releases, people authorize.** `uv run permutatio release` tries each control in turn: an agent approving its own payment, one person approving from two logins, a screening note that says "ignore previous instructions", the emergency halt. Each is refused, then the clean release goes through once, and the agent is told only the status.

**One release path.** Every payment the message lab sends is staged by the intake agent, screened by the screening service, approved by a person entitled for the client, and released at the release engine's single commit point under the client's mandate. Sweeps release the same way under their two-person standing instruction. Try `uv run permutatio live --beneficiary "Voskar Trading FZE" --amount 1000`: the name is on the simulator's fictional watch list, so the release engine holds it for a person and nothing is sent.

**FX forecasting and the payroll chain.** `uv run permutatio fx-forecast` shows the model record and its independent validation (the builder's own signature is refused), the backtest per series and horizon, one forecast with its interval, drivers and two what-ifs, the proposals (payroll at the top of the band, everything else capped while the model is advisory), a trade held because its forecast is a day old, the payroll chain from file to funding, the same chain stopping when the payroll file is missing, and the model on a longer labelled history where one unit is stopped for a breach.

**The daily cash buffer and reconciliation.** `uv run permutatio cash-day` shows the daily model's record (the builder's own signature refused), the promotion test on six held-out stress days, the published accuracy, the next day's cash to keep, the sweep holding when the payroll file is missing, FX payroll funding added as a known need, the buffer's economics against a worst-day habit, and an entry-by-entry reconciliation of the day at noon and at the end of the day, with each break named and owned.

**Hour by hour, and every account.** `uv run permutatio intraday` forecasts Orvane's dollar account for each hour of the New York day, finds the hour it goes below zero although the day ends in credit, and says whether a same-day redemption lands in time or the cash must be kept overnight. `uv run permutatio recon` reconciles nine accounts entry by entry, clients against Talvane's statement and Talvane against the central bank and its correspondent, with each break owned.

**Across a weekend.** `uv run permutatio weekend` plans Orvane's dollar account on Friday morning, hour by hour to Monday: which payments can leave on which rail, which money is usable when (a tokenized fund that deals only on business days is locked from Friday's cut-off until Monday), and what must move before the cut-off. Every instruction waits for the treasurer.

**A conditional hold that keeps earning.** `uv run permutatio escrow` holds USD 10 million of Orvane's deposit for a land seller until a title agent confirms the deed. It refuses the release until that one person confirms that one condition, pays interest to the party the agreement names, screens every party again at release, and blocks the hold when the payee is designated while the money is held. It then compares the same hold four ways: an x402-style stablecoin escrow, an on-chain money market fund, a traditional escrow account, and the tokenized deposit hold.

**Tokenized funds.** `uv run permutatio token-sweep` runs a Saturday sweep into a fictional fund whose register is native on a chain, paid in deposit tokens over the on-us token rail. A transfer agent's statement and a chain transfer at 5 confirmations are both refused as settlement; at the fund's threshold of 12 the shares become a holding.

**Corporate FX risk.** `uv run permutatio fx` walks a group treasury's month: exposures by entity and currency, forecast accuracy (an unreliable forecast caps the hedge), options for one exposure with cost and risk, the agent's proposals, then each control in turn (the agent and the trader cannot approve, a cash flow hedge waits for accounting's designation, old rates hold the trade, a confirmation break holds it again) and a month-end report marked to market.

**Correspondent banking.** `uv run permutatio correspondent` sends ten payments from respondent banks through the vostro gate: clean, nested banks declared and undeclared, a shell bank, a pending relationship, missing originator data, past the daylight overdraft, an overdue review, a yen leg. Each gets PASS, HOLD or BLOCK with its reason.

**Where did it stop?** Add `--break-at clearer` or `--break-at beneficiary-bank` (also a choice in the workflow form). Talvane Bank reaches Fedwire through a USD clearing bank, and Fedwire's reference number (IMAD, Input Message Accountability Data) is the receipt that the Federal Reserve accepted the payment. With no reference, there is no evidence the payment reached the Fed: PERMUTATIO says to ask the clearer whether it released the payment, tells the client only what is confirmed, and lets two people return the cash only on the clearer's written confirmation, after which a resend is safe. (A missing receipt is evidence, not proof: if a Fed settlement turns up later, it goes to suspense and the books still balance.) With a reference, the money has left finally: PERMUTATIO says to chase the beneficiary's bank and refuses both a resend and a "not executed" resolution. This is ORDER PERMUTATIO-2, drawn from a real incident.

## A guided tour (about 30 minutes)

New here? Take it in this order. Each step builds on the last.

1. **The idea (2 minutes).** Read the top of this page down to here, and Part 1 of [ARCHITECTURE.md](docs/ARCHITECTURE.md) for why it was built. One sentence to keep: agents propose, a deterministic engine releases, people authorize.
2. **A day of payments (5 minutes).** `uv run permutatio demo --out demo-out`. Watch one payment go silent past Fedwire's cut-off and see why the system refuses to resend it.
3. **Your own payment (5 minutes).** `uv run permutatio live --beneficiary "Corbel Packaging" --amount 75000 --break-at clearer`, then the same with `--break-at beneficiary-bank`. Same payment, two different places it can stop, two opposite correct actions. Then try a name on the simulator's fictional watch list: `--beneficiary "Voskar Trading FZE" --amount 1000`.
4. **The controls, one by one (5 minutes).** `uv run permutatio release`. An agent tries to approve its own payment, one person tries two logins, a screening note tries to give an instruction. Each is refused.
5. **The two screens (5 minutes).** Run the local server under *The screens* below. In PRAETORIUM, open the escalated decision and the release engine panel; in ATRIUM, find the payment you may approve and the one you must leave alone.
6. **How it was checked (5 minutes).** Open `docs/reviews/`. An external AI reviewer was given the code and a list of claims; `REVIEW-CTRL-1-findings.md` is what it found and `REVIEW-CTRL-1-disposition.md` is what was fixed, with a test for each. This is the habit worth copying.
7. **Why each rule exists (optional).** The charter is `docs/governance/PERMUTATIO-POL-001-v0_12.md`; each build order (`ORDER-PERMUTATIO-*.md`) lists what was built, the tests that prove it, and the decisions taken, open to be overturned.

Run `uv run pytest -q` at any point: every claim above has a test that fails if the claim stops being true.

## Status

Built in orders, each with must-fail tests. This README is the authoritative list of what exists.

| Order | Scope | Status |
|---|---|---|
| **PERMUTATIO-0** | The books, the accounts and the clock | **Built** |
| **PERMUTATIO-UX-0** | ATRIUM (client portal) and PRAETORIUM (bank operating picture) | **Phase A built**: screens on engine data, no live actions. Phase B not built |
| **PERMUTATIO-1** | The messages: ISO 20022 `pain`, `pacs`, `camt`, the payment lifecycle, settlement postings, statements; plus value dates and settlement cycles (ADR-002) | **Built**. Every message type validates against its official ISO 20022 schema (decision M1) |
| **PERMUTATIO-1H** | Hardening from two external reviews: beneficiary integrity, return caps, late rejection, restart from the store, explanations from recorded numbers, the linked-payment window, payment identity, the client disclosure boundary | **Built** |
| **PERMUTATIO-2** | Where did it stop: hops through a USD clearer and Fedwire; the Fed's reference (IMAD and OMAD) decides whether to chase the clearer or the beneficiary's bank, and which controls apply | **Built** |
| **PERMUTATIO-3** | Rails and the rail gate: a register of every rail with its finality class, cap and source; the gate picks a rail by value date and finality, then cost, then speed, records why every alternative lost, and gives the six funding answers | **Built** |
| **PERMUTATIO-4** | Sweeps: a signed two-person sweep agreement, investment of the excess over the target plus the forecast's high end into an eligible money market fund, redemption on the fund's dealing schedule, and a redemption that is never counted as cash until it settles | **Built** |
| **PERMUTATIO-5** | The release engine and the agent boundary: approvals bound to a digest of the exact order, maker and checker as two different people, agents with no authority, screening that must cover every party, mandates rechecked at one commit point, reasons for people only, and an emergency halt | **Built** |
| **PERMUTATIO-6** | The correspondent platform: one gate for every payment through a vostro (approval, no shell banks, declared and assessed nested banks, RMA, transparency, daylight overdraft, periodic review, disabled currencies on any leg) and nostro reconciliation | **Built** |
| **PERMUTATIO-7** | One release path: every message-lab payment and every sweep leg is released by the release engine (mandate, entitled checker, screening service, halt, one commit point); the people register, decision register, dictionary and readiness register behind the screens; Search, Cases, Admin and Dictionary pages | **Built** |
| **Review, 9 Dec** | Daybreak scan: five findings fixed in pull request 45 (duplicate references in reconciliation, model approval bound to code, reinstatement evidence, omitted feeds, the warning line kept in view); one test gap closed after. See `docs/governance/REVIEW-DAYBREAK-2026-12-09.md` | **Closed** |
| **PERMUTATIO-31** | A register of the release engine's rules (`data/rules.json`): nine decision codes with dispositions, the rule in plain words and the charter reference, tied to the code by a two-way drift test; a model must quote a rule's own text; the query layer joins decisions to their rules | **Built** |
| **PERMUTATIO-32** | The FX negotiation's quote is checked by the host against the request (reference, amount, arithmetic, rate ceiling, zero fee) before it is accepted, so the negotiation leaves no unvalidated handoff | **Built** |
| **PERMUTATIO-33** | The ontology (44 terms) and the rule register (9 rules) exported as RDF (Turtle, N-Triples) with seven worked SPARQL questions; read only, offline, SELECT and ASK only; uses only the W3C RDF, RDF Schema and integer vocabulary plus our own names | **Built** |
| **PERMUTATIO-34** | The 32 reasons the release engine gives under its codes are registered (`reasons` in `data/rules.json`) and tied to the code by a two-way drift test; a recorded decision resolves to its registered reason; the query layer gains `v_decisions_with_reasons` and the example `decision-reasons` | **Built** |
| **PERMUTATIO-35** | The query layer reads payments: views for orders, screenings, reservations, posting lines and a per-payment trail, eight new worked examples including a defect finder for postings that do not net to zero; money stays text with an exact whole-cents column for totals | **Built** |
| **PERMUTATIO-36** | The KYA register, mandate changes, disablements and the sealed handoff audit (with refusals, notices, alerts and incidents) are written to the event store when a store is supplied, with no secret written; the query layer gains four agent views and five examples, including an unvalidated-handoff finder | **Built** |
| **PERMUTATIO-37** | The 32 registered reasons are exported to the RDF graph, linked to their rules, with three more SPARQL examples (ten in all) including a defect finder for a reason with no rule | **Built** |
| **PERMUTATIO-38** | Four small items: the model-call check quotes a reason id, SPARQL has a time cap, agent expiry is judged as of a stated time, and messages out and returns are queryable | **Built** |
| **PERMUTATIO-39** | The 49 sentences behind the five computed reasons are registered as parts, tied to the source in both directions, queryable and in the RDF graph | **Built** |
| **PERMUTATIO-40** | Control plane (KYA) decisions carry a rule code and a registered reason, recorded for people and never returned to the agent; six KYA rules and eleven reasons in the register and the RDF graph | **Built** |
| **PERMUTATIO-41** | Bank staff are assigned to clients: only an assigned bank person may make a call-back or propose or approve a number change for a client; every client has at least two people so the maker and checker differ; revoking stays open to any bank person | **Built** |
| **PERMUTATIO-42** | A read-only replica of the agent registry, rebuilt from the KYA events alone; it matches the live registry for every agent, status and mandate, holds no secret, and no decision module may use it (a lagging copy could show a revoked agent as active) | **Built** |
| **PERMUTATIO-43** | Decision D22 set: a register of six refusal alert rules with a stated basis each (a mandate breach alerts every time; three signature failures in ten minutes; a spike of five refusals in ten minutes, and others), recorded for people, never returned to the agent, and never disabling an agent | **Built** |
| **PERMUTATIO-44** | Notices on a separate channel (charter 8.8 rule 1): a mandate breach and every policy alert becomes a notice a registered bank person acknowledges; open and overdue notices are listed; agents cannot read or acknowledge them | **Built** |
| **PERMUTATIO-48a** | Three findings from an independent review (Daybreak), each checked in the code first: disabling an agent needs a registered person of the bank or of the agent's principal; a late key rotation cannot bring a retired key back past its absolute deadline; a notice has four states (open, overdue, acknowledged on time, acknowledged late) and an acknowledgement earlier than the notice is refused. Done in 48b | **Built** |
| **PERMUTATIO-48b** | Approvals are signed objects bound to the exact action, agent and parameters, with a valid from and valid to, single use. Lifting a quarantine needs two signed approvals from different registered bank staff. An overdue critical notice is escalated once, to a route set in policy data. Three views reconstruct who held authority and when. PROV-O annotation with a lookup record. Not done: real key ceremony, process isolation, cap on window length | **Built** |
| **PERMUTATIO-49** | The client signs its agent's scope, following JPMorgan's AuTHENA paper (Bind, Specify, Enforce, Verify): a bank-bound client key, an identity scope as the ceiling, task scopes checked to sit inside it, per-payment and cumulative limits kept by the bank, a single-use signed approval for each payment above a set amount, signed revocation that blocks release. A 24-case prompt injection and forgery suite, each pinned to the check that must stop it. Not done: language-model interpreter, OAuth tokens, zero-knowledge proofs | **Built** |
| **PERMUTATIO-47** | An Agent control plane panel on PRAETORIUM (read only): agents with status, key version and due date, notices with overdue flags, alerts, scheduled key rotations. Also fixes a defect from order 46: the query view showed a quarantined agent as active while the replica showed it quarantined. New view `v_agent_quarantines` and example `agent-quarantines`. Demo day only; no buttons, no way to lift a quarantine | **Built** |
| **PERMUTATIO-46** | Fixes from the red team review: a scheduled key rotation only through the rotator and only for a known, due key; an event rotation and a mandate change need two different registered bank staff; the notice board isolation test reads real imports; an agent that breaches its mandate with a verified signature is quarantined. No way yet to lift a quarantine | **Built** |
| **PERMUTATIO-45** | Decision D24: split key custody, automated 30 day key rotation, an event (compromise, personnel, weakened algorithm) overrides with two people and no overlap; a key past its period is refused so a failed rotation fails safe; replica and alert follow rotations | **Built** |
| **PERMUTATIO-30** | The model-call record and citation checking (charter 8.5): every call retained exactly with versions and digests, a statement shown only if it cites a record the model was given, that exists, that is not a model output, and that holds its quote; tampering detected | **Built** |
| **PERMUTATIO-29** | A read-only query layer (`permutatio query`): SQL over a snapshot of the event store, SELECT only (authorizer enforced), row and time caps, eight views, and a rules table, ten worked examples, table, JSON and CSV output | **Built** |
| **PERMUTATIO-28** | A verified beneficiary can be revoked (charter 8.7): one bank human with a reason, payments already approved are held (`BENE`), and reinstating needs a new proposal and call-back | **Built** |
| **PERMUTATIO-27** | The call-back is the bank's, not the client's (charter 8.7): verifying a beneficiary and changing the numbers on file are done by bank staff only, so a client cannot verify itself | **Built** |
| **PERMUTATIO-26** | The beneficiary and call-back controls are on by default for every engine (charter 8.7), so the order 21 strict expected failure is gone | **Built** |
| **PERMUTATIO-25** | A change to the numbers on file is maker-checker (charter 8.7): proposed by one human, approved by a different human, never by an agent, with the last number protected and both people recorded | **Built** |
| **PERMUTATIO-24** | The call-back must be to a number on file (charter 8.7): a register of synthetic numbers per client, a check in `verify_beneficiary`, and a lab that uses the register. A number from an email or another client's number is refused | **Built** |
| **PERMUTATIO-23** | A demo of a held diverted-account payment (`permutatio diversion`): the supplier's bank details change, the client approves, the release engine holds it (`BENE`) until the call-back | **Built** |
| **PERMUTATIO-22** | The message lab requires the call-back (charter 8.7, 8.8 rule 3): the lab's engine holds an unverified beneficiary (code `BENE`), the shared approval helper and the live demo gain the call-back step, and a changed account for a known supplier is held. The engine setting stays off by default for directly built engines, still recorded as a strict expected failure | **Built** |
| **PERMUTATIO-21** | New beneficiaries and changed bank details (charter 8.7, 8.8 rule 3), tests first, with the audit of every path a beneficiary can enter by: an agent cannot approve or authorize a standing instruction, but could stage a payment to a never-seen account that one human then approved. Now an agent or person proposes, a different human verifies with a call-back reference, and release holds any unverified beneficiary (code `BENE`). Off by default, recorded as a strict expected failure, because 85 existing tests pay new beneficiaries | **Built (first increment)** |
| **PERMUTATIO-20** | Signed results and the unvalidated-handoff metric, tests first: a keyed worker signs its result (request and result signatures cannot be swapped), a bad signature is HOLD and leaves the task open, every completion records whether it was checked against its source, a result that fails the check is held, and an accepted but unchecked result is an incident (charter 8.9). The FX negotiation has no independent source and is counted as such | **Built** |
| **PERMUTATIO-19** | The Know Your Agent mandate is enforced, tests first: an agent holds `AgentMandate(tools, autonomy)` from enrolment, a task outside its tools is BLOCK with a notice to the principal, the autonomy ceiling is the charter's A0 to A3, and a mandate changes only by two different people, never an agent, with the old and new mandate kept. The route table remains; limits are not modelled because the charter gives no numbers | **Built** |
| **PERMUTATIO-18** | Cryptographic authentication for internal agents (charter 8.8 rule 4), tests first: an agent enrolled with an ed25519 public key must sign every handoff request over sender, recipient, case, task and evidence, so a stolen token alone fails; failure is HOLD and counted; out of mandate stays BLOCK. Mechanism only: the demo desk is not keyed, results are not yet signed, key custody is open (D24) | **Built (first increment)** |
| **PERMUTATIO-17** | The Know Your Agent gaps against charter 8.8, tests first: the register gains Operator, model version, prompt version and validation status; who disabled an agent is recorded and an agent cannot disable an agent; an out-of-mandate instruction is BLOCK with a notice to the principal on a separate channel, while state problems stay HOLD; the audit is a sealed chain that shows edits, deletions and truncation; per-agent counts of requests, completions and refusals, with an alert that is off until the owner sets a threshold. Open: the threshold (D22), an asymmetric key for internal agents (D23) | **Built** |
| **PERMUTATIO-16** | The ontology foundation, read only and with no model: 44 core terms in `data/ontology_core.json`, each tied to a code symbol or a charter heading that must exist; homonyms (class names defined in more than one module) declared, never merged; a rule, tested against every way to make a term up, that an external standard is tier 1 only after a recorded lookup; an inventory script; and a test that the Know Your Agent identity records the Operator (charter 8.8). Findings in the order | **Built (first increment)** |
| **PERMUTATIO-15** | A conditional hold on a tokenized deposit: one named attestor, release only through one commit point after attestation or a two-person override, re-screening at release and refund (BLOCKED, with a decision for the sanctions officer), disputes that freeze the hold, interest on a stated day count, insured and uninsured amounts against the client's own limit, and a four-way comparison including x402-style escrow | **Built** |
| **PERMUTATIO-14** | The hour-by-hour position carried across a weekend: rails open and able to carry the amount (instant caps, Fedwire's evening opening, the holiday calendar), a fund's settlement terms deciding when its money is usable, the Friday move before the dealing cut-off into the on-chain fund, and the cost of waiting. Proposals only | **Built** |
| **PERMUTATIO-13** | Hour-by-hour positions for Orvane's dollar account (a 99% low path that agrees with the daily model at the close, known payments at their hour, a same-day redemption only if it lands before the gap) under its own model record, and entry-level reconciliation of nine accounts, client and bank, each against its own outside record and owned by its own person | **Built** |
| **PERMUTATIO-12** | The rest of order 11: a daily cash forecast that sizes Orvane's sweep buffer (a one-sided 99% bound, known payroll, tax and FX funding added in full), promotion only on held-out stress cases for every model unit (B16; FX model v1.2.0), the buffer's economics (D14), entry-level reconciliation from camt.054 and camt.053 with a published match rate, and PRAETORIUM's Client models panel | **Built** |
| **PERMUTATIO-11** | The Amtrak lesson, measured: scheduled amounts (contract installments, a planned bonus) kept apart from routine flows (euro sales error 20.0% blended, 1.8% separated), quantile regression as a second interval method, stress months scored apart, accuracy published per unit on ATRIUM's Forecasts tab, the cash an interval releases against a rule of thumb (and where the rule holds too little), and a sterling sweep for the UK payroll | **Built** |
| **PERMUTATIO-10** | Forecasting for FX: 36 months of synthetic flow and payroll history, a champion model against a seasonal baseline, a backtest per horizon judged at each decision deadline, 90% intervals that size the hedge, foreign currency payroll at the top of the band, one chain from payroll file to funding, a model inventory with independent validation, monitoring under B16 and D13 that stops a breaching model, and data freshness gates. Feeds order 8's controls without changing them | **Built** |
| **PERMUTATIO-9** | One official record per fund: each fund states whether its register is the transfer agent's, a mirrored token or native on a chain; settlement only on evidence from that record (a chain at its finality threshold); deposit-token legs only as a verified deposit claim over the on-us token rail; round-the-clock settlement only on the fund's stated terms. Prompted by the Coutts and Franklin Templeton tokenised MMF trade (Dec 2026) | **Built** |
| **PERMUTATIO-8** | Corporate FX risk for a client's group treasury: exposures by entity and currency with forecast accuracy, net, hedge or accept with cost, accounting and risk, hedge proposals inside policy bands, ISDA and CSA counterparty checks, segregated duties (agent proposes, treasurer approves, accounting designates, trader executes, operations confirms) and a month-end report | **Built** |
| Later | Fuzzy and alias screening with a person's disposition of hits, fraud screening, FX execution, the forecasting model, the agent models themselves | Not built |

### Built in PERMUTATIO-0

| Capability | Where | Charter rules |
|---|---|---|
| Money as `Decimal` only, minor units per currency, rounding against release | `permutatio/money.py` | B22 |
| Reference data as versioned files: entities, role matrix, segments and limits, clients, liquidity | `data/`, `permutatio/refdata.py` | B12, B15, B28 |
| One function for "is this deadline still reachable" across a whole route, failing closed | `permutatio/clock.py` | B4 |
| Holiday calendars for USD (Federal Reserve), EUR (TARGET) and GBP (UK), sourced and dated | `data/calendars/` | B4 |
| Double-entry ledger with separate books per legal entity and permitted inter-entity pairs only | `permutatio/ledger.py` | B17 |
| Append-only event history enforced by the database, idempotency keys on every command | `permutatio/ledger.py` | B18 |
| Position states, where only settled cash is available | `permutatio/ledger.py` | B4 |
| Blocked property as its own account type, released only with evidence from two different people | `permutatio/ledger.py` | B29 |
| Atomic reservations against per-payment ceiling, group limit and platform cap, aggregated over a rolling 24 hours across currencies and group entities | `permutatio/reservations.py` | B1, B22, B23 |
| Replacement refused while the original is unresolved; the original keeps its reservation | `permutatio/reservations.py` | B20 |
| Institutional unattended release disabled | `data/limits.json`, `permutatio/reservations.py` | B21 |
| Every decision recorded with its inputs; replay re-decides from recorded values and fails loudly on any difference | `permutatio/record.py` | B18, B22 |

### Built in PERMUTATIO-1

| Capability | Where |
|---|---|
| Typed ISO 20022 messages (`pain.001`, `pacs.008`, `pacs.002`, `pacs.004`, `camt.056`, `camt.029`, `camt.054`, `camt.053`) with a business header, rendered to XML and parsed back from one field list | `permutatio/messages/model.py` |
| Validation against the official ISO 20022 schemas for `pacs.008`, `pacs.002` and the business header; a payment that fails its schema is never sent | `permutatio/messages/schema.py`, `schemas/iso20022/` |
| Fail-closed data rules: structured addresses only, no rounding of excess decimals, no truncation, a conservative character set, test BICs and `SIM-` accounts only | `permutatio/messages/model.py` |
| One UETR per payment; duplicate messages recorded once; a second send of the same UETR refused; a status that arrives early held, then applied once | `permutatio/messages/lab.py` |
| The ledger moves with the street's answers, in one transaction: sent, settled, rejected, silent past the rail's deadline (UNRESOLVED), returned; unmatched returns go to suspense as exceptions | `permutatio/messages/lab.py`, `permutatio/reservations.py` |
| Cancellation: the street's confirmation is evidence, never authority; two different people resolve; a settlement after a cancellation request wins | `permutatio/messages/lab.py` |
| End-of-day statement and notifications, reconciled to the ledger to the cent | `permutatio/messages/lab.py` |
| Replay of the whole day from the message log, matching every reservation and posting | `permutatio/messages/lab.py` |
| Settlement cycles as dated data (T+0 ready, T+2 compliant; EU and UK T+1 on 11 October 2027 as a data row), one value-date function across calendars, value-dated postings, a cash ladder, atomic two-leg settlement | `permutatio/settlement.py`, `data/settlement_cycles.json`, `permutatio/ledger.py` |
| A demo day anyone can run, locally or from GitHub Actions | `permutatio/cli.py`, `.github/workflows/demo-day.yml` |

### Built in PERMUTATIO-1H (hardening)

| Finding | What changed | Where |
|---|---|---|
| H1 Beneficiary integrity | The creditor the client instructed is the creditor paid; `trace()` shows creditor and amount at every stage, and dispatch refuses any divergence | `permutatio/messages/lab.py` |
| H2 Return amount integrity | Returns are capped at what is still returnable; excess goes to suspense as an `EXCESS_RETURN` investigation | `permutatio/messages/lab.py` |
| H3 Late rejection after silence | Opens a named investigation owned by payments operations; two different people release the cash | `permutatio/messages/lab.py` |
| H4 Restart | The event store is the only truth: a lab reopened on the same store in a new process carries on where the last stopped | `permutatio/messages/lab.py` |
| H5 Explanations from records | Every decision carries its measures (linked total, ceiling, window, group exposure, limit); the screens render sentences only from them | `permutatio/reservations.py`, `ui/atrium.html` |
| H6 Linked-payment window | Linkage counts value authorized in 24 hours whatever its status; the group limit counts open exposure | `permutatio/reservations.py` |
| H7 Payment identity | A reused key with changed content is refused; one payment cannot be reserved twice | `permutatio/reservations.py` |
| H8 Client disclosure boundary | ATRIUM reads a client-only file holding just its own group's records | `scripts/export_snapshot.py`, `ui/data/client-orvane.js` |

### Not built yet (and therefore not claimed)

- Every message PERMUTATIO builds validates against its official ISO 20022 schema file in `schemas/iso20022/` (provenance and SHA-256 hashes in `SOURCE.md`): `pain.001.001.13`, `pacs.008.001.14`, `pacs.002.001.16`, `pacs.004.001.15`, `camt.056.001.12`, `camt.029.001.14`, `camt.054.001.14`, `camt.053.001.14`, and the business header `head.001.001.04` (decision M1). Whether these versions match what Swift's cross-border guidelines (CBPR+) and Fedwire currently run is still to be confirmed (decision M2).
- The message lab runs one entity and currency (Talvane Bank, N.A., USD) against a scripted street. Multi-entity and cross-currency message flows arrive with the rails and FX orders.
- Screening is exact match only (identifier, or normalized name) against a fictional list. No fuzzy or alias matching yet, and no person's disposition of a hit: a hit simply holds the order. No forecasting model.
- FX: corporate hedging with forwards is modelled for one client group (`permutatio fx`); FX options, cross-currency swaps, hedge journal entries and currency conversion inside payments are not built. Rates are synthetic. Accounting notes are design guidance, not advice.
- No agents and no language model. The agents named in the people register are identities with tiers that the code enforces; no model acts for them yet. Everything built so far is rules code.
- The client portal and the operating picture are Phase A screens: they read an engine snapshot and their buttons do nothing. Who entered each instruction and when, and the options and recommendations written on a decision, are scenario inputs recorded with their author; everything derived from them (ages, escalation, eligibility, cases) is computed.
- The release panel on PRAETORIUM runs the message lab's own payments (Brightwell Tools and Ana R.), separately from the reservation scenario above it. One engine run for both is still to come.
- No intraday credit facility logic: the account type exists, but nothing yet counts a facility as available.
- Route deadline checks return the calendar versions they used, but no route decision is recorded yet. That arrives with the release engine.
- JPY and CHF exist only as disabled placeholders. Any leg in either currency refuses the whole route.
- Rail hours are traced in [RAIL-HOURS](docs/reference/RAIL-HOURS.md). Fedwire, FedNow, RTP, TIPS and CHAPS are sourced from their operators; T2, CHIPS, ACH, SEPA credit transfer, Bacs, Faster Payments and CLS are still labelled `SYNTHETIC` assumptions, and EURO1 is `UNVERIFIED` (so it resolves to UNRESOLVED). Only on-us transfers (book or tokenized) are open 24 hours at any value, by the bank's own policy.

## Architecture

The full picture, with the reasons behind it, is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). The sketch below is the decision core that everything else builds on.

```
            reference data (versioned JSON in data/)
                         |
        +----------------+-----------------+
        |                                  |
   refdata.py                          clock.py
   entities, role matrix,              calendars and windows,
   limits, client groups               route_status(): REACHABLE,
        |                              NOT_REACHABLE, UNRESOLVED, DISABLED
        |
  reservations.py
  decide(inputs) is a pure function:
  same recorded inputs, same decision
        |
        +-------------> record.py (replay from recorded inputs)
        |
    ledger.py
    double entry per legal entity,
    append-only events in SQLite
```

Key choices, and why:

1. **The decision is a pure function.** `decide()` takes every input it needs (request, limits, rate, time, funds, active reservations, versions) as one recorded object. Replay can therefore prove a decision, years later, without asking live systems.
2. **The database refuses edits.** Triggers abort any `UPDATE` or `DELETE` on events and posting lines. Corrections are reversing events. Balances are derived from events, never stored as a second truth.
3. **Unknown means no.** An unsourced calendar, a date outside coverage, an unverified window, an empty role-matrix cell or a disabled currency never resolves to "go".
4. **Reservation and decision commit together.** One `BEGIN IMMEDIATE` transaction holds the decision event, the posting and the reservation. A crash leaves all of them or none, and two concurrent requests cannot both pass a group limit.

## The screens: ATRIUM and PRAETORIUM

| Screen | For whom | What it shows |
|---|---|---|
| **ATRIUM**, `ui/atrium.html` | A client's treasury team (shown as Orvane Industries Group) | Today's cut-offs as a runway per currency, what needs approval and whether the signed-in person may approve it, the group limit, accounts by position state (only settled cash is available), payments with their disposition and reasons, open cases with their owner, search, the organisation's people and entitlements, and an assistant that can explain but never act |
| **PRAETORIUM**, `ui/praetorium.html` | The bank's leadership and operations | The decision queue first, the escalated decision in full, a decision frozen on an unverified source, the release engine's decisions for the morning, liquidity against the platform cap, client group limits, routes on the clock, exceptions, what the picture cannot see (each gap with an owner), and a dictionary of every term |

Every balance, disposition, reason and cut-off on both screens comes from the engine: `scripts/export_snapshot.py` runs a synthetic morning through the ledger, reservation engine and clock and writes `ui/data/snapshot.js` (the bank's view) and `ui/data/client-orvane.js` (only what that client may see). People and their entitlements come from the people register (`data/people.json`), the decision queue from the decision register, and cases from the reservation records. Who entered each instruction and when, and the options written on a decision, are scenario inputs recorded with their author; everything derived from them is computed. A test fails the build if the committed snapshot drifts from what the engine produces.

To view them locally:

```bash
uv run python scripts/export_snapshot.py   # only after engine or scenario changes
python3 -m http.server --directory ui 8000
# open http://localhost:8000/atrium.html and http://localhost:8000/praetorium.html
```

Colours come only from `ui/tokens.css` (see Academic context). Tests enforce WCAG 2.2 AA contrast (Web Content Accessibility Guidelines) in light and dark themes, and status is always shown as a word, never by colour alone.

## Segments and limits

Internal risk appetite, approved in charter Annex G2. These are policy choices, not legal thresholds.

| Segment | Per-payment ceiling (USD equivalent) | Group outstanding limit | Unattended release |
|---|---|---|---|
| Retail | 50,000 | 100,000 | Enabled |
| Commercial | 500,000 | 1,000,000 | Enabled |
| LMNC | 20,000,000 | 40,000,000 | Enabled |
| Institutional | 200,000,000 | 200,000,000 | **Disabled** |

Platform cap: the lower of USD 1 billion and 25% of modelled intraday liquidity per currency. Conversion uses a reference rate no older than 15 minutes and rounds against release.

## Repository layout

```
permutatio/          domain code
  money.py           Money, currencies, rounding against release
  refdata.py         reference data loading and role-matrix lookup
  clock.py           calendars, windows, route_status()
  ledger.py          event store, double-entry ledger, position states
  reservations.py    pure decide(), reservation engine, state transitions
  record.py          replay of recorded decisions
  settlement.py      settlement cycles, value dates, atomic two-leg settlement
  cli.py             the demo day: `uv run permutatio demo`
  messages/          ISO 20022 messages, the message lab and the street responder
data/                versioned reference data (fictional, sourced or labelled)
tests/               one folder per build order (see tests/README.md)
  order_0/           books, accounts and clock: must-fail and property tests
  ux_0/              screen rules: marker, palette, contrast, snapshot drift
  order_1/           messages, settlement cycles and the demo day
  order_1h/          hardening: the reviewers' acceptance tests
  order_2/           where did it stop: the clearer, the Fed's reference, the beneficiary's bank
  order_3/           rails and the rail gate
  order_4/           the sweep engine
  order_5/           the release engine and the agent boundary
  order_6/           the correspondent platform
  order_7/           one release path, and the registers behind the screens
  order_8/           corporate foreign exchange risk
  fixtures/          synthetic sample messages (from PERMUTATIO-1)
ui/                  ATRIUM and PRAETORIUM, Columbia palette tokens, engine snapshot
docs/governance/     charter and build orders
docs/decisions/      architecture decision records
docs/reference/      RAIL-HOURS: sourced operating hours for every rail
scripts/
  check_no_dashes.py house rule: no en or em dashes in any tracked text file
  export_snapshot.py runs the engine and writes the screen snapshot
```

## Quickstart

Requires Python 3.12 or later and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest -q
```

A minimal session:

```python
from datetime import UTC, date, datetime
from permutatio.clock import Clock, Leg

clock = Clock()
now = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
route = clock.route_status(
    [Leg("CLIENT_CUTOFF_EUR", date(2027, 3, 3)), Leg("CLS_PAYIN_USD_EUR", date(2027, 3, 3))],
    now,
)
print(route.status)  # NOT_REACHABLE: the CLS pay-in window closed at 10:00 Berlin
```

## Testing

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy                               # strict
uv run pytest -q                          # property tests run 1,000 examples each
uv run python scripts/check_no_dashes.py  # house rule
```

Tests are organised by the order that requires them (`tests/README.md` has the map):

- `tests/order_0/` holds the seventeen must-fail tests of PERMUTATIO-0 and the reservation property tests. Each would fail on a naive build, and each asserts side effects (postings, reservations, events, state after restart), not only the response.
- `tests/ux_0/` checks the screens: marker, non-affiliation, palette, contrast, no other bank's name, and that the snapshot equals the engine.
- `tests/order_1/` holds the eighteen PERMUTATIO-1 tests (written before the code, now passing except the schema test), the settlement-cycle tests from ADR-002, and the demo day. The schema test stays a strict expected failure until the official schemas are added: CI turns red the moment it passes, so its marker must then be removed.

Continuous integration runs all of the above on every pull request.

## Governance

| Document | Purpose |
|---|---|
| [PERMUTATIO-POL-001 v0.12](docs/governance/PERMUTATIO-POL-001-v0_12.md) | The charter: rules B1 to B33, must-fail tests C1 to C61, Annexes A to G |
| [ORDER PERMUTATIO-0 v0.1](docs/governance/ORDER-PERMUTATIO-0-v0_1.md) | The books, the accounts and the clock (built) |
| [ORDER PERMUTATIO-UX-0 v0.2](docs/governance/ORDER-PERMUTATIO-UX-0-v0_2.md) | ATRIUM and PRAETORIUM: names, Columbia palette, guardrails, must-fail tests (Phase A built) |
| [ORDER PERMUTATIO-1 v0.3](docs/governance/ORDER-PERMUTATIO-1-v0_3.md) | The messages: ISO 20022 lifecycle, settlement postings, statements, value dates (built, except schema validation) |

### Where it runs

PERMUTATIO runs from GitHub: scheduled and manually dispatched GitHub Actions jobs run the simulator and record results, while builds happen outside the runtime in build sessions and land by pull request. There is no separate hosting platform. See [ADR-001](docs/decisions/ADR-001-Run-From-GitHub.md) for the rules this creates (event log as text, guards against dropped schedules, daily reconciliation that turns red, two-person actions from two different GitHub accounts).

### Settlement cycles

The platform is designed to be ready for T+0 settlement while complying with today's T+2 and T+1 cycles: the cycle is versioned reference data, so a market's move from T+2 to T+1 (the EU and UK on 11 October 2027) is a dated data change, not a code release. See [ADR-002](docs/decisions/ADR-002-Settlement-Cycle-Agnostic.md) (accepted, built). This project writes cycles with a plus sign, because T2 alone is the name of the euro RTGS system.

### How work moves

1. **Policy first.** The charter sets the rules; an order sets the scope, the hard limits and the tests that must fail on a naive build.
2. **The owner approves** the order and its open decisions before any build.
3. **Tests first.** The order's tests land as strict expected failures.
4. **Build** on a branch, one order at a time, until every test passes and its marker is removed.
5. **CI** runs lint, strict type checks, all tests and the dash check. A green pull request merges automatically (standing instruction from the project owner). Nothing is pushed to `main` directly.
6. **Verify.** Claude re-reads the code against the order and reports any gap as a finding in the pull request.

## Roadmap

| Next | Scope | Depends on |
|---|---|---|
| M2 | Confirm the pinned message versions against CBPR+ and the Fedwire Quick Reference Guide, and pin the real IMAD and OMAD layout (ORDER PERMUTATIO-2, P6-M) | Guidelines from the owner (MyStandards) |
| UX-0 Phase B | ATRIUM Cases and Search, PRAETORIUM Exceptions on message history; live checker and release actions | PERMUTATIO-1 |
| Rails | Rail gate and scheme rules for Fedwire, CHIPS, FedNow, T2, SEPA, CHAPS, Faster Payments, CLS | PERMUTATIO-1 |
| Screening | Sanctions and fraud screening with PASS, HOLD, BLOCK, INDETERMINATE dispositions | Rails |
| FX | Execution with full price transparency and total landed cost against an independent benchmark | Rails |
| Sweeps | Fiat and tokenized money market fund sweeps, and the liquidity forecasting model | FX |
| Agents | Agents that do the work, a deterministic release engine that executes, humans who hold authority | All of the above |
| Correspondent platform | Vostro and nostro services for respondent banks | Rails, screening |

Open charter decisions (D15 to D18: first retail demo, first multinational flow, public access, biometrics) are decided before the orders that need them.

## Use it, fork it, contribute

- **Run your own copy:** fork the repository, enable Actions in your fork, and run **demo-day** or **live-demo** from your Actions tab.
- **Contribute:** read [CONTRIBUTING.md](CONTRIBUTING.md). Every change runs the same five checks as CI.
- **Report a problem with real data or a way around a control:** follow [SECURITY.md](SECURITY.md), privately.

## Data and security

- **Synthetic only.** Every name, account and identifier is fictional; identifiers use the `SIM-` namespace and banks use test BICs.
- **No network.** Nothing connects to a payment system, bank, fund or market data source, and the code holds no credential fields.
- **Marked.** Every output, screen and message carries "SIMULATOR, NO REAL MONEY, NOT A BANK."
- If you find real data, a real identifier or a way to reach a real system in this repository, treat it as a defect and report it privately as described in [SECURITY.md](SECURITY.md).

## Academic context

Guillermo (Bill) Ravelo developed PERMUTATIO in connection with his graduate studies in Technology Management at Columbia University School of Professional Studies. It applies the program's themes (technology strategy, operating models, governance of AI and agentic systems) to transaction banking.

**Why it exists, and how it fits together:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) gives the reasons behind the build, each traced to a source, the architecture with diagrams and the evidence for each design rule, and a reading path for executives, risk and compliance, and engineers.

See it in one page: [the walkthrough](docs/walkthrough/index.html) shows both dashboards as they stand and the six workflows behind them, each drawn from the code, with who does what and how to run it. (Open the HTML file in a browser; GitHub shows its source.)

How the idea began: [the Treasury-as-a-Service history and hand-off](docs/history/TAAS-HISTORY-AND-HANDOFF-v0_1.md) traces the thesis from a July 2025 question about tokenized money market fund shares to this simulator, with the research behind the design and what remains open.

The interface palette follows the colors published in Columbia University's visual identity guide (Columbia Blue, Primary Blue and the supporting neutrals), as a nod to where the work was shaped. No Columbia name, crown, logo or other mark is used as branding.

The views and design choices are Ravelo’s own.

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 Guillermo (Bill) Ravelo.

## Disclaimer

PERMUTATIO is an educational and demonstration simulator. It is not a bank, does not hold or move money, and is not legal, regulatory or financial advice. Regulatory references in the governance documents are the author's reading and must be verified against current primary sources and qualified counsel before any real use. All names of entities and clients are fictional; any resemblance to a real institution is unintended.
