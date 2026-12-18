# ORDER PERMUTATIO-36: the KYA register and the handoff audit are written to the event store, v0.1

**Status:** ISSUED and built. Bill's direction, 18 Dec 2026: "Next" (04:52 US Eastern). I read it as approval of the step I named after ORDER 35: persist the KYA records so they can be queried.
**Source:** charter PERMUTATIO-POL-001 v0.12 Section 8.8 (Know Your Agent, KYA), rules 1 to 6, and Section 8.9 (trajectory trace, unvalidated handoffs); ORDER PERMUTATIO-35 section 0 (the finding that KYA was memory only).
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. The gap

`Registry` and `Handoff` kept everything in Python objects: the register, who disabled whom, mandate changes, the sealed audit, refusals, notices, alerts and incidents. When the process ended they were gone, and no query could read them.

## 2. What changed

`Registry(store=...)` and `Handoff(store=...)` (a handoff uses its registry's store by default) write an append-only event for each:

| Event | When | Holds |
|---|---|---|
| `KYA_ENROLLED` | an agent is enrolled | the register entry, its tools and autonomy, whether it is keyed, and a SHA-256 digest of its public key |
| `KYA_DISABLED` | a person suspends or revokes an agent | instance, new and previous status, who |
| `KYA_MANDATE_CHANGED` | two people change a mandate | maker, checker, old and new tools and autonomy |
| `KYA_HANDOFF` | every audit record | the full record and its seal |
| `KYA_REFUSAL` | every counted refusal | instance, time |
| `KYA_NOTICE`, `KYA_ALERT`, `KYA_INCIDENT` | each is raised | the same record the object keeps |

**No secret is written.** Not the credential token, not the sealing key, not the public key itself. A test searches every payload for them. An attempt that is refused (the same person as maker and checker, an agent trying to disable an agent) writes nothing. With no store supplied, nothing changes.

Each registry and handoff has a short random id, carried in its events and in its idempotency keys, so two of them on one store cannot silently overwrite each other.

The audit chain can now be checked from the store alone: each `KYA_HANDOFF` event's `prev_seal` is the previous event's `seal`. The seal is a keyed hash, so only the live handoff can verify the seals themselves; the store proves the order and that nothing was dropped.

## 3. Query layer

Views `v_agents` (current status, who disabled, current mandate), `v_agent_handoffs`, `v_agent_refusals`, `v_agent_mandate_changes`; examples `agents`, `agent-handoffs`, `agent-refusals`, `agent-mandate-changes` and the defect finder `unvalidated-handoffs` (no rows is healthy, charter 8.9). The synthetic demo day now includes a small agent desk on the same store: one case handed on and checked, one request refused, a mandate widened by two people, and one agent revoked. `Desk` takes an optional store.

## 4. Tests

`tests/order_36/` (15 cases): enrolment recorded with no token or key material; a public key recorded only as a digest; disablement and mandate changes recorded with the people; refused changes write nothing; every audit record is an event and the seal chain links from the store alone; the sealing key and tokens never appear; refusals, notices, incidents and alerts recorded; two handoffs on one store do not collide; no store means no change; the desk writes to a store; the views match; the unvalidated finder agrees with `unvalidated_handoffs()`.

## 5. Not done

- The registry is still not rebuilt from the events. Persisting is one way: a restart does not restore the live registry.
- "expired" is a status computed from the clock; the view shows enrolled, suspended or revoked, not expired.
- The demo agents are unkeyed. Key custody and rotation for internal agents is still decision D24, and no key is stored here.
- The refusal alert threshold and window are still unset (decision D22). Alerts are recorded when an owner sets them.
- KYA events are not in the RDF graph (ORDER 33) and have no rule or reason ids.
