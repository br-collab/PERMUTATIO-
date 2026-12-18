# Review guide for PERMUTATIO

For anyone about to review this repository: what it is, what it does today, what is enforced by structure and what only by convention or by a test, what the last red team found, and how to check it yourself. Written 18 Dec 2026 against `main` after pull request 84. Every statement points to something you can run or read.

SIMULATOR, NO REAL MONEY, NOT A BANK. Every entity, client, account and identifier is fictional (identifiers start `SIM-`). Nothing connects to a bank, a payment system or a market data source.

## 1. What it is, in plain words

PERMUTATIO simulates one fictional five-bank group (called the G5) that moves money: cash accounts, cross-currency payments, tokenized deposits, money market fund sweeps and a correspondent banking platform. It is a test bed for one rule: **agents propose, a deterministic release engine releases, humans authorize.** The controls are code with tests, not instructions in a prompt.

## 2. What it does today

Detail per order is in the README status table. In short:

| Area | What it does | Orders |
|---|---|---|
| Books | Double entry per legal entity, an append-only event store (SQLite triggers refuse edits and deletes), balances derived from events, decisions replayable from recorded inputs | 0 |
| Payment messages | ISO 20022 `pain`, `pacs` and `camt` messages that validate against the official schemas, the payment lifecycle, statements, settlement cycles | 1, 1H |
| Routing | A register of rails with finality, caps and cut-offs, and a rail gate that records why each alternative lost | 2, 3 |
| Sweeps and funds | Two-person sweep agreements, redemptions never counted as cash until they settle, one official record per fund | 4, 9 |
| Release engine | Approvals bound to a digest of the exact order, maker and checker as two people, agents with no authority, screening that must cover every party, one commit point, an emergency halt | 5, 7 |
| Correspondent platform | One gate for every vostro payment, nested banks, nostro reconciliation | 6 |
| Corporate treasury | FX exposure and hedge proposals, forecasting with intervals, daily and hourly cash positions, weekend position, a conditional hold on a tokenized deposit | 8 to 15 |
| Beneficiary controls | Verified beneficiaries, call-back to a number on file, maker-checker on a change of number, revocation, bank-only call-back, bank staff assigned to clients | 21 to 28, 41 |
| Know Your Agent (KYA) | An agent register with mandate, signed handoffs, a sealed audit, refusals with registered reasons, alerts, notices on a separate channel, key custody with automated 30 day rotation, a read-only replica of the register | 17 to 20, 36, 40, 42 to 48b |
| Rules and reasons | Every release decision carries a rule code and a registered reason, tied to the code by drift tests; exported as an RDF graph with SPARQL examples | 31, 33, 34, 37, 39 |
| Ask a question | A read-only query layer: SELECT only, row and time caps, 30 views, 38 worked examples | 29, 35 |

Run it: `uv run permutatio demo --out demo-out` plays one business day and exits non-zero if anything fails to reconcile, balance or replay.

## 3. Where the control lives

| Principle | Where | Proof |
|---|---|---|
| The decision is a pure function of recorded inputs | `reservations.py`, `record.py` | replay tests |
| Nothing is edited, only reversed | `ledger.py` triggers | `tests/order_0/test_order_0.py` |
| An agent has no authority; a person releases | `release.py`: `ReleaseEngine`, `Directory`, `StaffAssignments` | tests in orders 5, 7, 21 to 28, 41 |
| An agent acts only inside a mandate, and signs | `kya.py`: `Registry`, `Handoff` | orders 17 to 20, 36, 40, 46 |
| A refusal tells the agent nothing | `Handoff._refused`, reasons recorded for people | order 40 |
| Unusual refusals raise an alert for people | `alert_policy.py`, `data/alert_policy.json` | order 43 |
| A person sees and acknowledges it | `notices.py` | order 44 |
| A signing key expires and rotates | `key_policy.py`, `data/key_policy.json` | order 45 |
| The registry can be read without being decided on | `registry_replica.py` | order 42 |

## 4. What is structural, what is convention, what is only a test

Read this before you judge any claim of isolation.

**Structural (the code cannot do otherwise):** the event store refuses edits and deletes; the query layer runs through a SQLite authorizer that allows SELECT only; an ed25519 signature must verify; a signing key past its cryptoperiod plus the overlap is refused (a failed rotation fails safe).

**Convention (a caller could break it from inside the process):**
- Agents and the control plane share one Python process. The simulator trusts its host.
- `Registry._rotate_key(..., automated=True)` is private by an underscore. The public `rotate_key` accepts event rotations only.
- Approvals such as "two different bank staff" are names the host passes in. They are checked against the people register. They are not signed objects bound to the exact action.

**Only a test (a change could remove the guarantee and the suite might still pass):**
- "No decision module imports the replica" is a text search. "No agent module imports the notice board" is an `ast` check of real imports and literal module names, not a process boundary.
- Tests are the specification, and a pull request can edit tests in the same change. I did exactly that to older tests when I scoped order 40, so a green check shows the suite is consistent with itself, not that the controls still hold.

**Control as data (editing a file changes what is allowed):** `data/people.json` (who is bank staff, and `approve_for` with `*` meaning a checker for any client), `data/staff_assignments.json`, `data/rules.json`, `data/alert_policy.json`, `data/key_policy.json`, `data/callback_numbers.json`, `data/watchlist.json`. Each is a normal pull request.

## 5. Governance of this repository, as of 18 Dec 2026

- **One account.** Every commit and every merge is by `br-collab`. Commits are authored by the project owner's name and merged by GitHub's web-flow. There is no second identity.
- **Three merges happened with no review on 18 Dec:** pull request 51 (an escrow fix opened 11 Dec, merged 08:43), pull request 82 (order 46, 08:50) and pull request 83 (the same branch merged again, 09:00, 14 seconds after it was opened). Pull requests 82 and 83 come from one branch, so the history carries the change twice (squash, then merge commit). The code is identical.
- **The ruleset `PERMUTATIOMAIN` (id 29908264) is now active on `main`:** a pull request is required, the `checks` job must pass, history must be linear, force pushes and deletion are blocked, the bypass list is empty.
- **Human approval is not required.** Required approvals are set to 0 on purpose, because one account cannot approve its own pull request. A code owners file (`.github/CODEOWNERS`) exists but is not enforced.
- **Consequence:** CI is a gate against breakage, not an independent review. A pull request can change the workflow file, the tests and the data registers, and the same account can merge it. Restoring one required human approval from a second identity is the change that closes most of what is left.

## 6. Red team review of 18 Dec 2026

Five paths, cheapest first. Status checked against `main` at commit `73500b9` by re-running the attacks.

| Path | Finding | Status |
|---|---|---|
| 1 | No gate on `main`; one account authors and merges | **Partly closed.** Pull request, CI and linear history now required. No human approval (section 5) |
| 2 | A scheduled key rotation with no person, one hour after enrolment | **Closed against the public API.** Refused. Still reachable from inside the process (section 4) |
| 3 | The two-person rule accepted invented names | **Closed** for event rotations and mandate changes: both must be distinct registered bank staff. Since order 48a, disabling an agent also needs a registered person of the bank or of the agent's principal. Since order 48b the approvals are signed and bound to the exact action (stand-in keys only) |
| 4 | The notice board isolation test was a text search | **Partly closed.** An `ast` check. No process boundary |
| 5 | Alerts end in a list nobody must read | **Partly closed.** An authenticated mandate breach quarantines the agent. No human way to lift a quarantine, and overdue notices are listed, not escalated |

## 7. Known limits and not built

- No agent is a language model. The agents are identities and tiers that the code enforces; nothing here proves how a real model would behave.
- Nobody is actually notified. A notice route is a name, not a channel.
- Keys are stand-in strings, not real keys; the key generator is an injected function.
- Nothing decides that a key compromise has happened. That is a person's call.
- A failed signature login records no reason id.
- The older order 17 alert has no severity and is not a notice.
- Acknowledging a notice does not check the order 41 client assignment, because a principal's name carries no client id.
- Screening is exact match only. No fuzzy or alias matching, and no person's disposition of a hit.
- Outside ontologies (FIBO, PROV-O, OWL-Time, SHACL, ODRL) are not used. The ontology is 44 internal terms with W3C RDF and RDF Schema vocabulary only.
- Two tests (`tests/test_signed_payment.py` and the order 18 end to end case) need `ssh-keygen`, so only continuous integration (CI) proves them.

## 8. Check it yourself

```bash
uv sync --locked
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run python scripts/check_no_dashes.py
uv run pytest -q
uvx bandit -q -r permutatio scripts --severity-level medium
uv run permutatio demo --out demo-out
uv run permutatio query --help
```

The CI workflow is `.github/workflows/ci.yml`. It runs on every pull request and every push to `main`.

## 9. Online

- Repository: https://github.com/br-collab/PERMUTATIO-
- Dashboards (published by `.github/workflows/pages.yml`): https://br-collab.github.io/PERMUTATIO-/ with PRAETORIUM (the bank) and ATRIUM (the client). This address comes from the README. It was not opened when this guide was written.
- The Pages workflow runs only when `ui/`, `docs/walkthrough/`, `site/` or the workflow itself changes. The last run in the Actions history is 11 Dec 2026. The screens read a snapshot of the engine. Since order 47 PRAETORIUM has an **Agents** panel (read only) with agent status, quarantine, notices and overdue flags, alerts and key rotations, for the demo day only. Run the **pages** workflow from the Actions tab to republish.

## 10. Where I would push next

1. Get one required human approval back, from a second GitHub identity, with code owner review on `.github/`, `data/`, `tests/` and `permutatio/release.py`.
2. Make approvals signed objects over the exact action, verified against the people register.
3. Put the control plane in a separate process from the agents.
4. Give a person a way to lift a quarantine, and escalate overdue critical notices. The Agents panel shows both but cannot act on them.
5. Check `data/people.json`: a wildcard `approve_for` makes one person a checker for every client.
