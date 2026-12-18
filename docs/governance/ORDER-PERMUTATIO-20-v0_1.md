# ORDER PERMUTATIO-20: signed results and the unvalidated-handoff metric, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Let's continue to take care of the gaps. As those are good long-term goals." (20:40 US Eastern).
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.8 rule 4, Section 8.9 items 2 and 3; ORDER PERMUTATIO-17 and 18, open gaps.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## Acronyms

| Short form | Meaning |
|---|---|
| KYA | Know Your Agent, charter Section 8.8 |
| CI | Continuous integration, the automated checks run on every pull request |

## 1. Before and after

| Charter item | Before | After |
|---|---|---|
| Rule 4: authentication is cryptographic | Only the request was signed (ORDER 18). A result used the bearer token | A keyed worker signs its result over task, worker, sender, case and the result digest. Missing or wrong signature is HOLD, counted, and leaves the task open so the real worker can still finish |
| Replay across purposes | Not applicable | Request and result signatures carry a `purpose`, so one cannot be replayed as the other |
| 8.9 item 3: was the output checked against its source before the next agent used it | Not recorded | Every completion records `checked_against_source`. The host passes `source_check`. It is sealed with the rest of the audit record |
| 8.9 risk appetite: unvalidated handoffs, zero, any one is an incident | Not counted | An accepted result with no check is accepted and appended to `Handoff.incidents`. `unvalidated_handoffs()` counts them |
| A result that fails its check | Not possible | HOLD with the human fallback owner, counted as a refusal, the task closed. Not an incident, because it was caught |

## 2. Decisions taken inside the order

1. **An unchecked result is accepted and flagged, not refused.** The charter calls it an incident, not a block. Refusing would stop the desk and hide the count. Tighten it by passing a check, or ask for a refusal mode.
2. **A forged completion does not burn the assignment.** If the signature fails, the task stays open. Otherwise anyone holding a stolen token could use up the real worker's turn.

## 3. A finding

**`fx_negotiation.negotiate` produces unvalidated handoffs.** It computes the quote and then hands it back in the same function, so there is no independent source to check against. By this definition each quote is an incident. I did not add a check that always passes, because that would make the metric lie. The demo desk is different: its investigation is re-derived from the case evidence, and its referral is compared with the one text the desk issues. The referral check is weak, and is only exact because the demo agents are rules, not models.

## 4. Limits

1. **The demo desk is still unkeyed**, so its results are checked but not signed. Keying needs key custody (D24).
2. **The check belongs to the host.** An agent cannot choose it. A model-backed agent needs a real checker for citations, which is the model-call record in a later order.
3. **The metric counts accepted audit rows.** The daily roll-up and its alert are not built, and the alert threshold is still D22.

## 5. Tests

`tests/order_20/test_kya_results.py`, written first and failing on import against the old code. Signed results, missing and forged signatures, a request signature replayed as a result, `signed_only`, unkeyed workers, validated, unchecked and failing results, the seal covering the flag, and the demo desk showing zero unvalidated handoffs for all three evidence cases.
