# ORDER PERMUTATIO-44: notices on a separate channel, v0.1

**Status:** ISSUED and built. Bill's direction, 18 Dec 2026 (08:22 US Eastern): "Separate-channel notification".
**Source:** Charter 8.8 rule 1 (BLOCK, logged, principal notified through a separate channel), 8.9 section 4, ORDER 43 (alerts and their routes), ORDER 41 (bank staff).
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. The gap

A mandate breach wrote a `KYA_NOTICE` record, and an ORDER 43 alert named a `route`, but nothing showed that a person was told, nothing could be late, and nothing could be listed.

## 2. What changed

| Item | Detail |
|---|---|
| Notice board | `permutatio/notices.py` rebuilds every notice from the events: a mandate breach (to the principal, CRITICAL) and every policy alert (to its route). It does not send anything: this is a simulator |
| Acknowledgement | `acknowledge(...)` lets a registered bank person record that the notice reached a person. Event `KYA_NOTICE_ACK`, once per notice, a second try is refused. It does not disable any agent |
| Overdue | `acknowledge_within_seconds` in `data/alert_policy.json`: CRITICAL 15 minutes, HIGH 1 hour, WARN 4 hours. Judgement, labelled as such. `overdue(now)` lists open notices past due, worst first |
| Views | `v_notices` and the example `notices-open` |
| Demo day | The bank's alert is acknowledged by P-ALICE, and the principal's notice is left open |

## 3. Why the channel is separate

1. No other module imports the notice board (a test reads every source file). An agent has no path to read or acknowledge a notice.
2. Only registered bank staff may acknowledge, and an agent is not bank staff.
3. A notice names rules and counts, never a secret, and the agent still hears only HOLD.

## 4. Not done

- Nothing leaves the simulator. A real channel (a call, a secure message) is outside it.
- The older ORDER 17 threshold alert has no severity and is not a notice.
- Acknowledging does not check ORDER 41 assignment, because a notice to a principal is not tied to a client id yet.
- An overdue notice is listed, not escalated to anyone.

## 5. Tests

`tests/order_44/` (9 cases). Confidence: high on behaviour, low on the acknowledgement times until they meet real desk practice.
