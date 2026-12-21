# Red team review of the SOC 2 crosswalk and hygiene findings

SIMULATOR, NO REAL MONEY, NOT A BANK.

**DTG (date-time group):** 211625Z DEC 26 (21 December 2026, 16:25 UTC; 11:25 US Eastern).
**Directed by:** Bill, "have the red-team review your findings and document" (211624Z DEC 26).
**Reviewed:** `docs/governance/SOC2-CROSSWALK-v0_1.md` and the repository state on main after PR #90 (merge 211620Z DEC 26).
**Reviewer:** Claude, in an adversarial role, against its own earlier findings. Not independent: the same author wrote the crosswalk. Treat this as a self red team, not an outside test.
**Method:** assume every control works exactly as written, then find the cheapest way around it. Each path below was checked against the live ruleset, workflows and tests before it was written down.

## Attack paths, cheapest first

### 1. A compromised or misled agent session merges its own change

- **The path.** The ruleset on main requires a pull request and a green `checks` run, but **zero approving reviews**, and code owner review is not required. Build sessions (Claude and other agents) hold push access and, by standing approval, merge their own pull requests once CI is green. An adversary who steers one session, by prompt injection through a document it reads or by stealing its token, opens a pull request that weakens a control **and the test for it in the same change**. CI passes, and the session merges.
- **Assumption falsified:** "a pull request with green CI is an authorised change" (crosswalk CC6 and CC8, both marked Met or Partial).
- **To close:** require one approving review from a human identity on paths listed in `CODEOWNERS` (control code, tests, data, workflows). Agents may open pull requests there but not merge them.

### 2. A test is weakened and nobody notices

- **The path.** The claim "each new control is switched off in turn to prove a test catches it" is a **builder's practice recorded in documents**, not a CI gate. A later change can loosen an assertion or delete a test, and CI only checks that the remaining tests pass.
- **Assumption falsified:** "the mutation evidence still holds on main" (crosswalk CC4 and CC5, marked Met).
- **To close:** a CI check that runs a fixed set of control mutations (as the builders already do by script) and fails if any survives; or, cheaper, a committed inventory of control tests whose removal or rename fails CI.

### 3. A poisoned dependency arrives through the update channel this review just added

- **The path.** PR #90 added monthly Dependabot updates. pip-audit only catches **known** vulnerabilities, so a hijacked release of a dependency passes CI, and under path 1 an update pull request can be merged without a person reading it. Separately, `bandit` and `pip-audit` are fetched at run time by version, not by hash.
- **Assumption falsified:** "pinned and audited dependencies" (crosswalk CC9, marked Met).
- **To close:** Dependabot pull requests are never merged by an agent and need a person's review; pin the CI tools by hash or add them to `uv.lock`.

### 4. Real data lands in a public repository

- **The path.** The crosswalk says synthetic data is "enforced by the `SIM-` namespace". It is not enforced repository-wide: some registers have tests (test BICs in order 6, synthetic registers in orders 24 and 31), but no CI check rejects a real-looking account number, IBAN, live BIC or name added to `data/` or a document. With secret scanning still off, a credential pasted by mistake is public the moment it is pushed and stays in history.
- **Assumption falsified:** "synthetic only, enforced" (crosswalk C1 and P, marked not applicable).
- **To close:** turn on secret scanning and push protection (owner action already listed); add a CI scan of `data/`, `docs/` and `ui/` for live BIC, IBAN and card-number patterns.

### 5. The owner account is the single key to everything

- **The path.** One account owns the repository and can edit or disable the ruleset, which has no bypass list but does not stop an administrator from changing it. Two-factor sign-in is unconfirmed. Whoever controls that account controls every control above, and changes to the ruleset itself are not reviewed by anyone.
- **Assumption falsified:** "branch protection is on" (hygiene table, marked On).
- **To close:** confirm two-factor sign-in with a hardware key or passkey; keep the ruleset change history under review (GitHub records it); a second owner identity when one exists.

## Checked and not a finding

- **Workflow input injection.** `live-demo.yml` passes form inputs through environment variables, not straight into shell commands, so a crafted supplier name cannot run code. Good practice, already in place.
- **Workflow permissions.** Every workflow is read-only except Pages publishing, which needs its write and identity-token permissions.

## Fund first

**Require one human approving review on the `CODEOWNERS` paths.** It closes path 1 outright, makes paths 2 and 3 visible to a person before merge, and is a settings change only the owner can make. The cost: agents can no longer merge control changes on their own, which slows build orders by one human review each.

## Corrections to the crosswalk

Recorded as Annex A of `SOC2-CROSSWALK-v0_1.md`, without changing its body.
