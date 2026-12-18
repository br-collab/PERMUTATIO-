# ORDER PERMUTATIO-43: the refusal alert policy (decision D22), v0.1

**Status:** ISSUED and built. Bill's instruction, 18 Dec 2026 (06:09 US Eastern): set D22 "as realistic as possible, like a transaction banking operator or a treasurer".
**Source:** Charter 8.8 rule 6 and rule 1, charter 8.9 items 2, 3 and 4 and section 4, PCI DSS (Payment Card Industry Data Security Standard) v4.0 requirement 8.3.4.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. Correction to an earlier report

The alert mechanism already existed (ORDER 17 and 36). It was switched off only because no numbers were set. This order is the numbers, as a register, plus a per-rule alert so the numbers can differ by cause.

## 2. The register (`data/alert_policy.json`)

| Alert | Counts | Trips at | Re-arms | Severity | Why this number |
|---|---|---|---|---|---|
| ALERT-MANDATE | KYAM | 1 in 24 hours | every time | CRITICAL | Charter 8.9: any action outside a mandate halts that agent |
| ALERT-SIGNATURE | KYAS | 3 in 10 minutes | after the window | HIGH | One failure happens (a deployment, a clock). Three is a probe or a broken key. PCI DSS 8.3.4 caps invalid attempts at 10, so this is well inside it |
| ALERT-NO-HANDOFF | KYAT | 3 in 10 minutes | after the window | HIGH | Charter 8.8 rule 5: agent-to-agent requests carry no authority |
| ALERT-INACTIVE | KYAA | 5 in 15 minutes | after the window | WARN | A disabled agent retrying is usually an unswitched scheduler. Five is a loop (charter 8.9 item 6) |
| ALERT-SOURCE-CHECK | KYAV | 3 in 60 minutes | after the window | HIGH | Charter 8.9 item 3: drift. The unvalidated handoff limit is zero |
| ALERT-SPIKE | any | 5 in 10 minutes | after the window | HIGH | Charter 8.8 rule 6 itself |

Only the first and last rows rest on charter wording. The other numbers are **judgement**, labelled so in the register's `basis` field. I found no published standard for how many refused agent requests make a spike, so I did not invent a citation for one. Confidence: moderate on the structure, low on the exact numbers until they meet real traffic. They are yours to change, and each is one line of data.

## 3. What an alert is and is not

- It is a record (event `KYA_ALERT`) with the alert id, severity, route (who is told), the rule codes counted and the window. It is in the view `v_agent_alerts` and the example `agent-alerts`.
- It goes to people and the case record, never to the agent, which still hears only HOLD (charter 8.9).
- It **never disables an agent**. Charter 8.8 says only a person may. A CRITICAL alert tells that person.
- Counting is per agent. One agent's refusals never count against another.

## 4. Not done

- Nobody is actually notified: `route` names who should be, and the separate channel (charter 8.8 rule 1) is still not modelled.
- A failed login records no reason id, so it is not counted.
- The desk used by the demo day has the policy on. A desk built without a policy still has alerts off, as before.

## 5. Tests

`tests/order_43/` (13 cases).
