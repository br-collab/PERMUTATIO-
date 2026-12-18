# ORDER PERMUTATIO-48b v0.1: signed approvals, controlled recovery, escalation

SIMULATOR, NO REAL MONEY, NOT A BANK.

Approved by the owner on 18 Dec 2026 after the Daybreak review and a second written review (bitemporal time, the W3C PROV Ontology (PROV-O), continuity of authority). Nothing here changes the principle: agents propose, a deterministic release engine releases, humans authorize.

## What was built

| Area | Before | After |
|---|---|---|
| Two person rule | Two names were checked against the people register | Two **signed approvals**, each bound to the exact action, the agent and the exact parameters (SHA-256 digest), with a valid from and a valid to. `permutatio/approvals.py` |
| Actions covered | Event key rotation, mandate change | Event key rotation, mandate change, and lifting a quarantine |
| Reuse | Nothing stopped one approval being used twice | Each approval is single use. The use is recorded as `KYA_APPROVAL_USED` |
| Quarantine | Permanent until someone re-registered the agent | `Registry.lift_quarantine` needs two different registered bank staff with signed approvals. Only a quarantined agent can be lifted. Recorded as `KYA_QUARANTINE_LIFTED`, and the register replica follows |
| Overdue critical notice | Shown as OVERDUE and nothing more | `escalate_overdue` records `KYA_NOTICE_ESCALATED` once per notice, to the route in `data/alert_policy.json` |
| Reconstruction | Not possible from the store alone | Views `v_authority`, `v_quarantine_lifts`, `v_notice_escalations` and three worked examples answer who held authority, in what window, and whether the use fell inside it |
| Outside vocabulary | None | PROV-O `SoftwareAgent` and `actedOnBehalfOf` as tier 1 annotations (ONT-045, ONT-046), with a lookup record. Annotation only |

## Valid time and recorded time

An approval carries a valid time (when it may be used). The event store carries a recorded time (`recorded_at`, when the store learned it). They are kept apart on purpose. `v_authority.within_window` compares the use with the window, and `recorded_at` is shown separately. PROV-O `actedOnBehalfOf` has no time of its own (checked in the W3C namespace document dated 19 May 2013, which gives no domain or range for it), so the interval is this repository's own term (ONT-047, tier 2) and is not claimed as PROV-O.

## Owner decisions, proposed defaults (change them if you disagree)

| Id | Decision | Default used |
|---|---|---|
| D26 | Maximum length of an approval window | None set. A window is required and must end. Proposed next: a cap in policy data |
| D27 | Escalation route and severities | Route "bank senior management", severity CRITICAL only |

Also decided: `disable` stays a one person emergency stop (revoking should be fast, restoring should be slow).

## Limits, stated plainly

- Keys in the repository are labelled stand-ins (`SIM-PUBKEY-...`, `SIM-SIG:...`). Anyone holding a real key could sign as that person. The real path would be the existing `kya.ssh_verify`, and has no key ceremony yet.
- The used-approval set is held in memory by the registry. Rebuilding it from events after a restart is not implemented.
- A person of the agent's principal is still matched by organisation name only.
- The control plane still shares a process with the code it controls. Process isolation is not part of 48b.
- FIBO and OWL-Time were discussed and not adopted. Adopting either needs its own lookup record (rule B14 and ORDER 16).
- The older tests and the demo day were moved to signed approvals. The query layer now has 30 views and 38 worked examples.
