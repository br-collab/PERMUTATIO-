# ORDER PERMUTATIO-1H: harden the payment lifecycle, v0.1

**Status:** ISSUED. Bill's direction, 2 Dec 2026 at 07:57 US Eastern: "Can we move into the next phases that we need to harden this?"
**Source:** two external reviews of PERMUTATIO (GPT-6.2 Astra, 2 Dec 2026), on commits 06c2011 and 51c603f. Claude checked every finding against the code before writing this order; all are confirmed.
**Builder:** Claude. **Merges:** automated once CI is green. **Governing document:** PERMUTATIO-POL-001 v0.12 (B1, B4, B18, B20, B22, B23), ORDER PERMUTATIO-1 v0.3, ADR-002.

## Acronyms

| Short form | Meaning |
|---|---|
| UETR | Unique end-to-end transaction reference |
| PvP | Payment versus payment |
| LMNC | Large multinational corporate |

## 1. Findings and fixes

| ID | Finding (confirmed) | Fix | Acceptance test |
|---|---|---|---|
| H1 | **Beneficiary integrity.** `send()` built the outbound creditor from a fixed test supplier, not from the client's instruction. | The payment carries the instructed creditor from instruction to dispatch. A trace function shows the creditor and amount at every stage. | Two otherwise identical instructions to two different beneficiaries: each outbound `pacs.008` pays its own instruction's creditor and account. |
| H2 | **Return amount integrity.** A return credited the client without checking the original amount less earlier returns. | Returns are capped at the amount still returnable. Any excess is held in suspense as an `EXCESS_RETURN` exception for investigation. | $1,000 settled, $600 returned, then a distinct $500 return: the $600 stays credited, the $500 goes to investigation. And $600 then $400 closes cleanly. |
| H3 | **Late rejection after silence.** A rejection arriving after the payment went UNRESOLVED was recorded and ignored. | The rejection is evidence, opened as a named investigation (`REJECTED_AFTER_TIMEOUT`, owner payments operations). The money is released only by two different people. The client sees the status and the owner. | Time out, deliver RJCT: an investigation opens with the evidence. One person cannot release; two can. |
| H4 | **Restart.** Live state (sent payments, early statuses, cancellations) was held in memory; only a fresh replay rebuilt a finished day. | The lab rebuilds its working state from the persisted event store when reopened. | Dispatch, stop, reopen the same store in a new lab, deliver late settlement: one outbound message, one settlement posting, exact movements on the client and settlement accounts. |
| H5 | **Explanations from records, not text.** ATRIUM quoted a typed-in USD 30.12m total. | Every decision records its measures (linked total, ceiling, window, group exposure, limit) as structured fields. The screens render sentences only from them. | The decision's measures equal the sum of the linked payments; no hard-coded amounts in the screens. |
| H6 | **Linked-payment window.** The 24-hour linked check read only active reservations, so a settled payment dropped out. | Two populations: outstanding exposure (active) for the group limit, and value authorized in the last 24 hours (any status except released or proven not executed) for linkage. Human-approved payments count in both. | The first linked payment settles before the second arrives: the second still needs a checker. Two genuinely independent invoices to one supplier, together under the ceiling: both reserved. |
| H7 | **Payment identity before dispatch.** A changed instruction under a reused request key got the cached result; one payment could be reserved twice under different keys. | A reused key with different content is refused (`IdempotencyConflict`). A payment identifier already held is refused (`REFUSED_DUPLICATE_PAYMENT`). | Safe retry returns the same decision; a changed instruction under the same key is refused; a second reservation for the same payment is refused; two legitimate invoices with the same amount and beneficiary both proceed. |
| H8 | **Client disclosure boundary.** ATRIUM loaded the bank's full snapshot and filtered in the browser. | Separate client and operator snapshots from the same events. ATRIUM loads only its client's file. | The client file contains no other group's records and no operator-only fields (liquidity, other groups' limits). |

## 2. Out of scope

Schema files for the six remaining message types (Bill downloads them at 10:30, 2 Dec 2026), version confirmation (M2), the usability study with a treasurer and an operations lead (the reviewer's third funding item; a protocol is proposed in the README roadmap), multi-currency message flows.

## 3. As built (2 Dec 2026)

All eight findings are fixed and each has its acceptance test in `tests/order_1h/test_hardening.py` (H1 to H4, H6, H7) or `tests/ux_0/test_ui.py` (H5, H8). The full suite passes.

Design choice worth recording: for H4 the lab no longer holds any working state in memory. Payments, sent messages, held statuses, cancellation cases, evidence, returns, exceptions and the clock are all read from the append-only store, and UETRs are derived from the instruction rather than from a random generator. A reopened lab therefore cannot disagree with the one that stopped.

Behaviour changes to note: the client group limit now counts all open exposure, including human-approved payments (H6); a rejection after a timeout no longer disappears silently but waits for two approvers (H3).
