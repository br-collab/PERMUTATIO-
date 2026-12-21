# SOC 2 crosswalk and repository hygiene, v0.1

SIMULATOR, NO REAL MONEY, NOT A BANK.

**Date:** 21 Dec 2026. **Asked by:** Bill, "do it at the one-page crosswalk level along with basic hygiene" (11:17 US Eastern).
**What this is:** a self-assessment that maps what this repository already shows to the AICPA (American Institute of Certified Public Accountants) Trust Services Criteria used in SOC 2 (System and Organization Controls 2) reports. **It is not a SOC 2 report or an audit**, and no auditor has reviewed it.
**Why no SOC 2 now:** SOC 2 reports on a service organisation's controls over its customers' systems and data. PERMUTATIO is a simulator on synthetic data with no customers, no customer data and no hosted service. A report becomes relevant only if a service built from it handles someone else's real data.

## 1. Crosswalk (Common Criteria, security)

| Criterion | What it asks | Evidence in this repository | Status |
|---|---|---|---|
| CC1 Control environment | Commitment to integrity, defined responsibilities | `SECURITY.md`; charter `docs/governance/PERMUTATIO-POL-001-v0_12.md`; standing rules in every build order | Met for a single-maintainer project |
| CC2 Communication | Information needed to run controls is available | Build orders, decision logs and review records in `docs/governance/`; README status table | Met |
| CC3 Risk assessment | Risks identified and assessed | Each order names its limits and owner decisions; independent reviews (Daybreak, CTRL-1) with findings checked in code | Met |
| CC4 Monitoring | Controls are evaluated | Each new control is switched off in turn to prove a test catches it; reviews are recorded | Met |
| CC5 Control activities | Policies put into practice | Controls are code with tests that fail when a control is switched off | Met |
| CC6 Logical access | Who can change the system | Ruleset `PERMUTATIOMAIN` on main: no deletion, no force push, pull request required, linear history, required check `checks`. `.github/CODEOWNERS` names the owner of control code | Partial: one identity; code owner review not required (no second approver exists); two-factor sign-in to be confirmed by the owner |
| CC7 System operations | Detect and respond to issues | CI on every change: tests, strict type check, bandit (static security analysis), pip-audit (known vulnerable dependencies). Private reporting route in `SECURITY.md` | Partial: secret scanning and push protection off until the owner turns them on (section 2) |
| CC8 Change management | Changes are authorised, tested and approved | Every change is a pull request with green CI before merge; actions pinned to commit hashes; workflows run with read-only permissions except Pages publishing; `uv.lock` pins dependencies | Met |
| CC9 Risk mitigation, vendors | Third-party risk | Dependencies pinned and audited; no external service holds data | Met for scope |

| Other category | Applies? |
|---|---|
| Availability (A1) | No. No service is offered; the public site is a static demonstration |
| Processing integrity (PI1) | Shown by design, not attested: idempotency, reconciliation and settlement controls are tested in code |
| Confidentiality (C1), Privacy (P) | No. Synthetic data only, enforced by the `SIM-` namespace and the policy in `SECURITY.md` |

## 2. Hygiene

| Item | State |
|---|---|
| Branch protection on main | **On** (ruleset above) |
| Pinned actions, least-privilege workflow tokens | **On** |
| Static security analysis and dependency audit in CI | **On** |
| Security policy and private reporting route | **On** (`SECURITY.md`) |
| Dependabot version updates (uv and GitHub Actions, monthly, capped at 2) | **Added** in this change (`.github/dependabot.yml`) |
| Secret scanning and push protection | **Off. Owner action**: Settings, then Advanced Security, turn both on. Free on public repositories |
| Dependabot alerts and security updates | **Off. Owner action**: same page |
| Private vulnerability reporting | **Owner action**: same page, so the route in `SECURITY.md` is shown |
| Delete branches after merge | **Off. Owner action**: Settings, General |
| Two-factor sign-in on the owner account | **Owner to confirm**; the API does not report it |

The repository settings above could not be changed from the build session: its connection to GitHub does not allow settings writes. A secret scan in CI (gitleaks) was not added, because it could not be run locally first to rule out false alarms that would block every change.

## 3. If a hosted service is ever offered

Start the records a Type II audit samples from day one: access reviews, change approvals (already kept), incident records and vendor reviews. Add a second approving identity so code owner review can be required.

## Annex A (211625Z DEC 26): corrections from the red team review

See `REVIEW-REDTEAM-2026-12-21.md`. The body above stands as first written; these ratings are corrected:

| Criterion | Was | Corrected | Why |
|---|---|---|---|
| CC4, CC5 | Met | Partial | Mutation evidence is a recorded practice, not a CI gate, so a later change can weaken a test unseen |
| CC6 | Partial | Partial, and the main gap | Zero required approvals: an agent session with push access can merge its own control change |
| CC8 | Met | Partial | Green CI is not authorisation when the same change can edit code and tests and merge without review |
| CC9 | Met | Partial | pip-audit finds only known vulnerabilities; CI tools are pinned by version, not hash; Dependabot updates need human review |
| C1, P | Not applicable, "enforced" | Not applicable, **not enforced** | Only some registers are tested as synthetic; no CI check rejects real identifiers repository-wide |
