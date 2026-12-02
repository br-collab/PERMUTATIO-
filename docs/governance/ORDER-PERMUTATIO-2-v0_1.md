# ORDER PERMUTATIO-2: where did it stop, v0.1

**Status:** ISSUED and built. Bill's direction, 2 Dec 2026 at 08:41 US Eastern: "Approved on the next build that you recommended."
**Source:** a real incident Bill worked at Computershare, in his words: "We didn't get a FEDWIRE number and that is when we realized that the issue was with the USD clearer."
**Builder:** Claude. **Merges:** automated once CI is green. **Governing documents:** PERMUTATIO-POL-001 v0.12 (B20 and Annex G3 on resolving unknown outcomes), ORDER PERMUTATIO-1 v0.3, ORDER PERMUTATIO-1H v0.1, RAIL-HOURS.

## Acronyms

| Short form | Meaning |
|---|---|
| IMAD | Input Message Accountability Data: Fedwire's reference for a message it accepted from the sender |
| OMAD | Output Message Accountability Data: Fedwire's reference for the message it delivered to the receiver |
| RTGS | Real-time gross settlement |
| UETR | Unique end-to-end transaction reference |

## 1. The problem

Until this order, PERMUTATIO treated "the street" as one black box. When a payment went silent past Fedwire's cut-off, it said *that* the payment was silent (UNRESOLVED), never *where*. Bill's incident shows the location is the whole diagnosis:

* Fedwire Funds is an RTGS system: a payment the Fed accepts is settled between the banks, and that settlement is final. Its receipt is the IMAD and OMAD.
* **No Fed reference** means there is no evidence the payment reached the Fed. Most likely it stopped at an earlier hop, here the USD clearer, and the right action is to chase the clearer. It is evidence, not proof: the receipt can be late or lost, which is why P7 exists. (Amended 2 Dec 2026 after review UX-1, finding UX-01: the screens and the client wording now say only what is confirmed.)
* **A Fed reference** with no credit to the supplier means the money left finally. The problem is at the beneficiary's bank; a resend would pay twice, and calling the payment "not executed" would be false.

The two cases need opposite actions, so the system must tell them apart from evidence, not from a person's memory.

## 2. Work packages and acceptance tests

All tests are in `tests/order_2/test_where_did_it_stop.py`.

| ID | Requirement | Acceptance test |
|---|---|---|
| P1 | **Hops.** Talvane Bank reaches Fedwire through a USD clearing bank (Ashgrove Clearing Bank, fictional; renamed from "Kestrel" so it cannot be confused with the client's supplier Kestrel Marine Components). A payment's proven hops are recorded in order: SENT, CLEARER_ACCEPTED, FED_SETTLED, BENEFICIARY_CREDITED. No hop can see a payment that was never sent. | Hops appear in order; the clearer refuses a payment that was never sent. |
| P2 | **No Fed reference, silent.** The payment goes UNRESOLVED. The location says it is before the Fed, at the clearer; the next step is to chase the clearer and not resend; the client is told the payment has not reached the Federal Reserve and the money is held, not lost. | Exact location, next step, client wording; a resend is refused. |
| P3 | **Only the clearer's written confirmation is evidence.** Silence is not evidence. With the clearer's confirmation that it never released the payment, two different people resolve it and the cash returns; only then is a resend accepted. | Resolution without evidence refused; one person refused; two people release the cash; the replacement is reserved. |
| P4 | **A Fed reference settles, finally.** The reservation moves to SETTLED on the Fed's receipt, value-dated on the New York date. Silence afterwards does not make it UNRESOLVED. The location names the beneficiary's bank and the IMAD; a resend and a not-executed resolution are both refused, even when other evidence says "not executed". Recording the Fed's receipt twice settles once. | Exact movements on the client and settlement accounts; location and wording; both refusals; one posting and one Fed hop on a repeat. |
| P5 | **Rejection after Fed settlement.** A rejection cannot undo a Fed-settled payment. It opens a named exception (REJECTED_AFTER_FED_SETTLEMENT); recovery is a return (pacs.004). | Status stays SETTLED, exception raised, no evidence recorded. |
| P6 | **Contradictory evidence.** If the clearer says it never released a payment that carries a Fed reference, the Fed's receipt stands and a CONTRADICTORY_EVIDENCE exception opens. | No not-executed evidence is recorded; exception raised. |
| P7 | **Fed settlement after the cash was returned.** The client is never debited twice. Talvane carries the amount in suspense as FED_SETTLED_AFTER_RESOLUTION, owned by payments operations, to recover from the beneficiary. The books still balance. | Client available cash unchanged; settlement account down by the amount; suspense up by the amount; exception names the IMAD; trial balances zero. |
| P8 | **Restart and replay.** Hops and Fed references are events. A lab reopened on the same store, and a replay from the message log, reproduce them exactly. | Reopened lab and replay match the live day. |
| P9 | **Live demo.** `permutatio live --break-at clearer` or `--break-at beneficiary-bank` (and the same choice in the live-demo workflow) shows the room where the payment stopped and why the two cases differ. Wherever it breaks, the chosen supplier is paid exactly once and the books reconcile. | Property test over random amounts and both break points; the two break points stop in different places; an unknown break point is refused. |

## 3. Decisions and open items

| ID | Item | State |
|---|---|---|
| P6-M | **Real IMAD and OMAD layout, and the message that carries them.** The Federal Reserve says it publishes guidance on carrying IMAD and OMAD in the business application header and group header of ISO 20022 messages, and that a rejected message's admi.002 returns the original IMAD. The field layout is in the Fedwire Funds Service ISO 20022 Quick Reference Guide on MyStandards, which Claude has not seen. Until it is pinned, the simulator uses visibly synthetic references (`SIM-IMAD-...`, `SIM-OMAD-...`) and records the clearer's and the Fed's acknowledgements as actions rather than as XML messages. | Open: Bill downloads the Quick Reference Guide with the schema files. |
| S1 | **Settlement account.** Talvane's settlement account (`SIM-CB-NA-USD`) stands for its USD settlement position. Whether that is a Federal Reserve master account or a nostro at the clearer is not yet modelled separately; with a clearer in the path it would ordinarily be a nostro. | Open: decide before the Rails order models scheme membership. |
| UX | **Screens.** ATRIUM shows the client's location wording and PRAETORIUM shows the hops, owner and next step. | Follow-up for UX-0 Phase B. |

## 4. Out of scope

Real message formats for clearer and Fed acknowledgements (see P6-M), CHIPS and other USD clearing routes, recall messages (camt.056 sent after Fed settlement), cut-off extensions, and any other rail.

## 5. Sources

* Federal Reserve Financial Services, [Fedwire Funds Service ISO 20022 Format FAQ](https://www.frbservices.org/resources/financial-services/wires/faq/iso-20022/format) (IMAD and OMAD in the business application header and group header; admi.002 returns the original IMAD; pacs.002 pending status resolved to settled or rejected by close of business).
* Federal Reserve Financial Services, [Fedwire Funds Service ISO 20022 Implementation FAQ](https://frbservices.org/resources/financial-services/wires/faq/iso-20022/overview-implementation-details).
* `docs/reference/RAIL-HOURS.md` for Fedwire's 19:00 New York customer cut-off.

## 6. As built (2 Dec 2026)

All nine work packages are built and their tests pass, with the full suite, mypy strict and ruff clean. Design choice worth recording: the location is computed from recorded hops every time it is asked for (`MessageLab.where`), never stored, so the client's wording, the operator's next step and the refusals all come from the same evidence and cannot disagree. `next_action` now reads from it.
