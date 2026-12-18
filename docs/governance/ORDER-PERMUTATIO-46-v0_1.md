# ORDER PERMUTATIO-46: control fixes from the red team review, v0.1

**Status:** ISSUED and built (merged 18 Dec 2026, 08:50 US Eastern, pull request 82).
**Source:** the red team review of 18 Dec 2026 (analysis in the session, summarised in `docs/REVIEW-GUIDE.md`), paths 2 to 5.
**Builder:** not recorded. The commits carry the project owner's name, and the session that wrote orders 41 to 45 did not write this one. **Merge:** by the project owner's account, with no reviewer (see the review guide, section 5).

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. What was wrong

Found by running code against order 45 and order 44 as they stood:

| Path | Defect | Shown by |
|---|---|---|
| 2 | `Registry.rotate_key` accepted `reason="SCHEDULED"` from any caller, with no person, one hour after enrolment, and the new key verified | an agent enrolled, then rotated to an attacker's key and a signature by it was accepted |
| 3 | An event rotation or a mandate change accepted two invented names as "two different people" | `approved_by=("nobody1","nobody2")` succeeded |
| 4 | The notice board isolation test looked for the text `permutatio.notices` and `from .notices`, so `from permutatio import notices` passed it | a one line source file |
| 5 | An agent that acted outside its mandate was refused each time but never stopped | no state change on a repeated breach |

## 2. What was built

- **Rotation.** `Registry.rotate_key` now accepts event rotations only. A scheduled rotation goes through `Rotator` (an internal `_rotate_key(..., automated=True)`), and only for an active agent whose key age is known and at or past the cryptoperiod. A key of unknown age is no longer treated as due.
- **Two people.** An event rotation and `change_mandate` require two different people who are both registered bank staff in the people register (`Directory.is_bank_staff`). A name that is an agent, a duplicate, or not in the register is refused.
- **Notice board isolation test.** It parses each source file with the `ast` module and looks at real import statements and at calls whose first argument is a literal string naming the module. A text search is gone.
- **Quarantine.** When an agent's signature verifies and its request is out of mandate (outcome blocked), the agent moves from `active` to `quarantined` and a `KYA_QUARANTINED` event is written. A human disable is never overwritten. The read-only replica (order 42) follows the event.

## 3. Not done

- **No way to lift a quarantine.** Nothing yet lets a person return a quarantined agent to active. It stays quarantined for the session. This is a gap, not a design choice.
- **Private by convention.** `_rotate_key(automated=True)` is an underscore method. The simulator trusts its host process, so code in the same process can call it. A process boundary or a signed request would close that.
- **Approvals are strings.** The two people are names the host passes in. They are checked against the people register but are not signed objects bound to the exact action.
- **The people register is a file.** `data/people.json` decides who is bank staff. Changing it is a pull request. The ruleset on `main` does not currently require a human approval (see the review guide).
- **The notice isolation check** reads literal module names only. A name built at run time would pass it.
- **Overdue critical notices** are listed, not escalated.

## 4. Tests

Cases added to `tests/order_44/` and `tests/order_45/`, and fixtures in orders 19, 36, 42 and 43 moved to registered staff. CI was green on the merge. Confidence: high on behaviour for paths 2 and 3 (re-run against the merged code on 18 Dec: the scheduled swap, invented names, the same person twice and two logins of one person are each refused, and a legitimate pair of bank staff is accepted). Moderate on paths 4 and 5, which are partial.
