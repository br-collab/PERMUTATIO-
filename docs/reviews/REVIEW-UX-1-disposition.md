# Review UX-1: disposition, v0.1

**SIMULATOR, NO REAL MONEY, NOT A BANK.**

**Review:** `REVIEW-UX-1-findings.md` (external AI reviewer, 2 Dec 2026). **Brief:** `BRIEF-UX-REVIEW-v0_1.md`.
**Dispositioned and fixed by:** Claude, 2 Dec 2026, under Bill's standing instruction to build. Every finding was checked against the code and the rendered screens before any change.

**Result:** all five ranked findings accepted and fixed; four of the eight answers carried smaller fixes, also made. One finding (UX-01) exposed a wording error in the engine itself, not only on the screen.

## Ranked findings

| ID | Verdict | Evidence checked | Fix | Where |
|---|---|---|---|---|
| UX-01 (blocker) | **Accepted. Root cause in the engine, not the page.** | `MessageLab.where()` told the client "Your payment has not reached the Federal Reserve" and told operations "so it never reached the Fed" whenever no Fed reference was recorded. A missing receipt is evidence, not proof: the acknowledgement can be late or lost. The engine already allowed for this (a Fed settlement after release goes to suspense, ORDER 2 P7), so the wording contradicted the engine's own controls. The panel's 19:01 scenario time was shown only in the subtitle, under a page stamped 09:00. | Location now reads "Last confirmed at our USD clearer (Ashgrove Clearing Bank); Fedwire settlement unconfirmed". The next step asks the clearer whether it released the payment and for the IMAD if it did. The client is told: "Your payment was last confirmed at our US dollar clearing bank. We have no confirmation from the Federal Reserve yet, and our payments team is tracing it. Your money is held, not lost, and will not be sent twice." The panel title carries its own "Scenario at 19:01 New York" label, and the subtitle says the rest of the page is as of 09:00. A test now fails if the client wording claims "never". The controls are unchanged: no resend, and resolution only on the clearer's written confirmation. | `permutatio/messages/lab.py`, `ui/praetorium.html`, `tests/order_2`, ORDER PERMUTATIO-2 section 1 amended, README |
| UX-02 (major) | **Accepted.** | The headline counted three payments against one cut-off. Only the EUR approval is due at 10:30. | Headline: "One approval due by 10:30 New York." Under it, three ordered steps built from engine data: approve EUR 14.0m by 10:30; release GBP 2.4m by 12:00; leave alone USD 15.0m, under investigation, do not resend. Payment rows follow the same order. On a phone, the steps and the payments come before the clock and the accounts. | `ui/atrium.html` |
| UX-03 (major) | **Accepted.** | The group bar carried an orange per-payment ceiling mark, mixing two different tests. "EUR goes by T2" read as a route already chosen. | The bar shows group exposure only, with a note that room here does not mean a payment can go. The held row shows "Linked payments USD 30.1m of a USD 20.0m per-payment ceiling" from the decision's recorded measures. The route caption now says T2 is open until 11:00 as an alternative and that no route is selected; the row says "no alternative route selected yet". | `ui/atrium.html` |
| UX-04 (major) | **Accepted. Also an engine wording fix.** | The engine's reason said "group outstanding 1092300.00 exceeds 1000000.00", which reads as a breach that has happened. It is prospective: the payment was refused before reservation. | Engine reason now: "this payment would bring group outstanding to X, above the limit Y". D1 shows in use now, this payment, projected if approved, and the limit side by side, states "No limit has been breached", and computes how much must settle before the payment fits. Option B is "Keep the limit and reassess when outstanding payments settle". Decision owner and decide-by sit above the options; the queue shows D1 as "Overdue, 4h past the 48-hour rule" instead of "Today". | `permutatio/reservations.py`, `ui/praetorium.html` |
| UX-05 (major) | **Accepted.** | "You keyed none of these, so you may check any of them" implied that not being the maker is enough authority. | Per-payment eligibility under the action: "You are an eligible checker: you did not enter this payment (sample entitlement). Independent confirmation on a second channel is also required before it is reserved." The button reads "Approve as checker, step 1 of 2". The table note says the entitlement model is sample data until Phase B. | `ui/atrium.html` |

## Smaller fixes from the eight answers

| Question | Verdict | Fix |
|---|---|---|
| 3, "Open case" sounds like creating one | Accepted | "View existing case", with "A case is already open. Do not resend." |
| 5, "Today" against "10:30 NY" is hard to compare | Accepted | D1's due cell is now "Overdue" with hours past the rule |
| 6, lead with the conclusion before the badges | Accepted | PRAETORIUM's panel puts "What we know" before "Hops confirmed". The Fed-settled row now reads "Settled at Fedwire; credit to the supplier unconfirmed" instead of naming a place |
| 8, phone reading order | Accepted | ATRIUM: steps, then payments, then context. PRAETORIUM: the escalated decision before the rest of the agenda |

## Not changed

* Known issue 2 in the brief (PASS beside INDETERMINATE on the USD row) was not raised by the reviewer and is left for Phase B, when ATRIUM shows the client wording from `where()` for that payment.
* The reviewer notes it had prior project context, so this was not a blind first-use review. Its suggested first usability prompt ("It is 09:00 in New York. What do you personally need to do first, and which payment must you leave alone?") is adopted for the usability study; with the new headline and steps, that answer should now be on the first screen.

## Checks

Full suite, mypy strict, ruff and the dash check pass. Both screens were rendered at laptop and phone width in light and dark themes and inspected; no horizontal scroll, no script errors.
