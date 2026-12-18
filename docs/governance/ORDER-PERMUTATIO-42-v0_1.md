# ORDER PERMUTATIO-42: a read-only registry replica, v0.1

**Status:** ISSUED and built. Bill's decision, 18 Dec 2026 (06:09 US Eastern): the registry replica is for reading only ("1- yes").
**Source:** Charter 8.8 (Revocation: effective immediately) and 8.9 item 2 (every decision reconstructable from the record).
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. What and why

`permutatio/registry_replica.py` rebuilds the agent register (who is enrolled, status, mandate, who disabled whom, how often a mandate changed) from the KYA events alone. It proves the register is reconstructable from the record, and gives auditors a copy no process can alter.

## 2. The rule that keeps it safe

**Reading only.** A replica can lag. If a decision path consulted it, an agent revoked a moment ago could still look active, which breaks "effective immediately". So no decision module may import it, and a test reads every source file to enforce that. It takes a list of events, never a store handle, so it has no way to write. Its records are frozen.

## 3. What it holds

Instance, owner, principal, role, version, operator, expiry, whether keyed, the SHA-256 digest of the public key (never the key), tools, autonomy level, last recorded status, who disabled it, and the number of mandate changes. `status_at(instance, now)` applies the same expiry rule as the live registry. `up_to_seq` shows the register as it was after a given event, and `last_seq` tells a reader how stale the copy is.

## 4. Limits

- Events carry a sequence but not an event time for a disablement, so "as of" works by sequence, not by clock. Adding a time to the events is a small follow-up.
- The task list and the audit trail are not part of the replica, only the register.
- D24 (key custody, rotation) is undecided. When rotation events exist, the replica must learn them.

## 5. Tests

`tests/order_42/` (8 cases): equal to the live registry for three agents at three times; changes and who disabled; as of a sequence; no secret; immutable and cannot write; no decision module uses it; a disable before enrolment is refused; two registries in the events must be named.

Confidence: high.
