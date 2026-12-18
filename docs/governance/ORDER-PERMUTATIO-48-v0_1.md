# ORDER PERMUTATIO-48a v0.1: administrative authority and control lifecycle

SIMULATOR, NO REAL MONEY, NOT A BANK.

Source: an independent review (Daybreak, 18 Dec 2026). Each finding was checked in the code before it was built. F02 was reproduced by running it.

## Changes

| Finding | Before | After |
|---|---|---|
| F01 disable | Any non-empty name that was not an agent could suspend or revoke | The name must be in the people register, and be bank staff or belong to the agent's principal (charter row: client and bank can each revoke). One person is enough, so emergency stop is kept |
| F02 retired key | A late scheduled rotation set the retired key's deadline to `rotation time + overlap`, so a key already refused came back for 15 minutes | Deadline is the earlier of that and `key start + cryptoperiod + overlap`. A late rotation cannot extend it |
| F03 notices | Overdue was shown only while unacknowledged. An acknowledgement before the notice was raised was accepted | `Notice.state(now)` returns OPEN, OVERDUE, ACKNOWLEDGED ON TIME or ACKNOWLEDGED LATE. An acknowledgement earlier than `raised_at` is refused. PRAETORIUM shows the four states and a late count |

## Side effects to know about

- Older tests and the orchestration demo disabled agents with free text names (for example "payments operations lead"). Those names were the weakness, so they now use registered people (P-ALICE, P-BOB). The audit demo's revocation is recorded as P-ALICE and no longer as the agent's owner organisation.
- The snapshot notice `state` field now carries the four state words.

## Not done (48b, needs a decision)

- Approvals as signed objects bound to the exact action.
- A person-authorised way to lift a quarantine.
- Escalation events for overdue critical notices.
- A registered person of the principal is matched by organisation name only. No per-client scoping inside an organisation.
