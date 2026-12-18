# Treasury agent orchestration
Draft build order for owner review. Synthetic simulator only. Charter v0.12 sections 8.1 through 8.9 and Annex B govern. A workforce role and a client mandate identify different principals even when they concern the same payment.

## First increment
Run `python -m permutatio.orchestration_demo` from the repository root. Three synthetic unresolved payments pass through one in-memory desk. The orchestrator records a reconciliation observation, assigns an investigation and routes the recommendation to a person. Conflicting evidence goes to payments operations. A missing receipt leaves execution unresolved. Inputs are fixtures, and the human assignment is a recorded event. The experiment has no model runtime, persistent queue, authentication, PRAETORIUM feed or release interface.

## Management and authority
The bank treasury operations lead owns the workforce, assigns queues and names a human fallback per shift. The client treasurer owns each client treasury mandate. The risk officer independently reviews increases in autonomy. The registrar verifies identity, mandate, expiry and revocation. Only authorized humans activate a policy revision. A person may halt the system. Restart requires distinct payments operations lead and risk officer identities with recorded evidence. A supervisor can block individual work. Global halt and restart are human controls.

| Principal | Permitted work | Hard boundary |
|---|---|---|
| Client treasury agent | Read its own entity's authorized balances and obligations. Draft a funding, sweep or payment request under its mandate. | Check account, currency, beneficiary, product, size, expiry and remaining authority. Missing bounds deny staging. No access to bank investigations. |
| Bank liquidity and sweep worker | Forecast a range and propose a redemption or sweep. | Require fresh data and a signed sweep agreement. Pending redemption cannot fund a payment. |
| Bank reconciliation worker | Match statement and ledger evidence or refer a break. | Cannot force a match, adjust cash or close a disputed case. |
| Bank investigations worker | Assemble evidence and draft the next inquiry. | Cannot resend, resolve a disputed recall or return cash. |
| Bank routing and intake workers | Validate immutable instructions and propose an eligible rail. | Cannot change the beneficiary, amount or a client-specified rail. |
| Orchestrator | Assign work, enforce deadlines, retain evidence and escalate. | Cannot mint a mandate, sign as a checker or release. |

## Managed dispatch contract
Before activation, register an instance against its principal, human owner, segment, legal entity, allowed tasks, tools, policy version, model or rule version and expiry. Start in observation. Shadow-test before enabling recommendations. Staging requires a separately approved mandate. On expiry or revocation, suspend outstanding assignments and route them to the human fallback.

For each assignment persist the case, parent event, authenticated sender and recipient, scope, task, deadline, evidence digest and policy version. Bind the idempotency key to the payload. Commit the event and queue transition atomically. Recheck identity and mandate on claim and completion. Treat peer output as data. A duplicate returns the recorded result. Changed content, expired work or conflicting evidence opens a human case. Bound retries by deadline and attempt count. Keep separate segment queues and capacity. Only the existing release engine may execute under standing authority or an entitled person's approval.

## PRAETORIUM and explainability
Extend the existing bank Common Operating Picture (COP). Join assignments, decisions and evidence by case and run identity. Display worker, owner, scope, task, age, deadline, last evidence, next action, halt state and stale feeds. Show missing coverage explicitly. Operators see their authorized cases. Auditors can replay deterministic rules and inspect recorded model outputs. Clients receive permitted status through ATRIUM. Agents receive status only on a refusal. Never send protected reasons through retry messages. Explainable artificial intelligence (XAI) requires evidence citations for model claims, policy versions for rules and retained model inputs and outputs under audience controls.

## Sequence and acceptance
1. Persist and replay the advisory handoff against the existing payment history. Kill the worker after claim and after completion. Recover once without losing or duplicating the recommendation.
2. Enforce scoped identity and management controls. Reject cross-client reads, stale assignments, self-approval, direct peer instructions and work completed after revocation. Halt Commercial while Institutional continues. Exercise the separately authorized group halt and two-person restart.
3. Feed the same events into PRAETORIUM. Demonstrate one case from intake to human disposition. Verify freshness, protected fields and reconciliation to case history.
4. Activate one client treasury agent and one bank employee agent in shadow. Run an agent-to-agent payment request with a signed synthetic mandate. Mutate amount, currency, beneficiary and expiry independently. The original request may stage only under its mandate. Each altered request must be held or refused. Measure duplicate work, wrong recommendations and time to human ownership.
5. Introduce the investigations model in shadow against frozen cases. Retain the actual output, citations and version. Missing citations, fabricated evidence or an asserted release authority must fail evaluation. Human approval of promotion is recorded independently of the worker.

Each numbered item is a future acceptance gate. Initial fixture tests exercise only scoped handoff, replay within a desk instance, changed-content refusal and three investigation outcomes.

## Implemented follow-on increment: Know Your Agent
The offline Desk now checks both identities before assigning work and again before accepting a result. The trusted host issues one synthetic credential per registered instance. An instance is bound to its version, scope, represented principal, owner, role, trace mandate and expiry. Revocation is terminal. A held completion preserves the submitted evidence and records the human fallback owner. ORDER PERMUTATIO-17 refines this: an out-of-mandate instruction is now BLOCK with a notice to the principal, and only state problems (expired, suspended, revoked) are HOLD. A replacement instance cannot finish its predecessor's assignment.

Generate a synthetic operator export with `python -m permutatio.orchestration_demo --kya-audit > kya.json`. Open PRAETORIUM, load the file under Know Your Agent, and select SIM-TRACE-REVOKED to compare authority at assignment and completion. This is a local file viewer for synthetic operator data. No server-side access control, durable queue, authenticated human administration or live ledger feed is implemented by this increment. The fixture host owns case data and clocks and the runtime is single-threaded.
