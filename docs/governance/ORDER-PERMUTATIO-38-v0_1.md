# ORDER PERMUTATIO-38: four small items from the open list, v0.1

**Status:** ISSUED and built. Bill's direction, 18 Dec 2026 (05:17 US Eastern): "Tier 2: all ... can you do it in one shot?", after the open items were ranked from least to most effort.
**Source:** ORDER PERMUTATIO-30 (model-call record), 33 (SPARQL), 34 (reason register), 35 and 36 (query views).
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. What changed

| # | Item | What now holds |
|---|---|---|
| 1 | The model-call check takes a reason id | A statement may carry `reason_id` (one of the 32 registered reasons). Its text must fit that reason's fixed template, equal the reason text on every decision it cites, and each cited decision must resolve to the same id. A computed reason has no fixed text and cannot be quoted. A rule code and a reason id together are refused. The rule code path is unchanged. |
| 2 | SPARQL has a time cap | `sparql.run(..., max_seconds=10.0)`. The question is vetted first, then runs in a child process killed at the cap, because rdflib has no clock to interrupt. A failure in the child is refused with its message, never hidden. |
| 3 | The agents view can judge expiry | `QuerySession.snapshot(store, as_of=...)`. `v_agents.status_as_of` says "expired" at or after an agent's licence end, using the registry's own rule. With no as-of time the column is NULL (unknown), never a guess. A time without a zone is refused. The old `v_agents` is now `v_agents_base`. New example `agents-in-force`, and `permutatio query --as-of ISO_TIME`. |
| 4 | Messages out and returns are queryable | Views `v_messages_out` and `v_returns`, read through the lab's own message parser. A sent message that cannot be read shows as `UNREADABLE`, not dropped. Each return shows its outcome: `APPLIED`, an exception kind, or `NO_OUTCOME_RECORDED`. New examples `messages-out`, `returns`, `returns-not-applied`. The demo day gains one settled payment with three returns (part credited, one too large, one for a payment nobody sent). |

## 2. Tests

`tests/order_38/` (35 cases in four files), written first. The full suite passes. One existing assumption mattered: an ORDER 31 test takes the demo day's last decision to be the held one, so the scripted returns run before the held payments.

## 3. Not done, said plainly

- The time cap relies on `fork` where the platform has it, and falls back to `spawn` (slower start) elsewhere. Only Linux CI has been run.
- `status_as_of` needs a time given. The CLI default is a fixed demo moment, 2027-03-03 12:30 UTC, because the demo desk runs on its own clock.
- A reason id still cannot be quoted for the ~15 computed texts (ORDER 34 section 4).
- Messages in other than returns (pain.001, pacs.002) have no view yet.
