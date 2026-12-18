# ORDER PERMUTATIO-35: the query layer reads payments, v0.1

**Status:** ISSUED and built. Bill's direction, 18 Dec 2026: "Next" (04:43 US Eastern). I read it as approval to take the other candidate I named after ORDER 34: payments in the query layer.
**Source:** ORDER PERMUTATIO-29 (the read only query layer); your stated need to query and output the data with examples.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 0. The finding to read first

I planned to add the KYA (Know Your Agent) register as well. It cannot be queried today. The KYA registry and the handoff audit (`Handoff.audit`) are Python objects held in memory. They are not written to the event store, so there is nothing for a view to select from. Making them queryable means persisting them as events first. That is a separate order, and it touches D24 (key custody for internal agents), which still needs your decision. Not built here.

## 1. What changed

Five views over the event store, each a select with no added fact:

| View | Shows |
|---|---|
| `v_orders` | Each staged order: payer, amount, currency, beneficiary, maker, whether an agent staged it, digest |
| `v_screenings` | Who was screened for which payment, the result and its source |
| `v_reservations` | Each reservation of funds with its latest status |
| `v_postings` | One row per posting line: account, amount, state, memo |
| `v_payment_trail` | One payment's steps in order: staged, screened, approved, decided, released |

Eight worked examples: `payment-trail`, `orders`, `agent-staged-orders`, `screenings`, `reservations`, `postings`, `account-movement`, `unbalanced-postings`. The last is a defect finder: it lists any posting that does not net to zero, or whose amount is not in whole cents. No rows is the healthy answer. `Example` gains `expect_empty` to say so.

## 2. Money stays text

Amounts are text (`"12000.00"`) so no float touches them. SQL cannot add text exactly, so the views add `amount_cents`, an integer read from the text by a small exact function, `cents(amount)`, which is also callable in your own query. It is filled only for an amount with exactly two decimals and is NULL for anything else, never a rounded guess. Sum `amount_cents`, never `amount`. The defect finder also flags a NULL.

## 3. Tests

`tests/order_35/` (14 cases): every view is compared with the raw events read a second way in Python; `amount_cents` equals the Decimal value times 100 and is an integer while `amount` stays text; reservations show the latest status; the trail is ordered and a held payment's trail ends in a hold; the defect finder is empty on the demo day and does find a posting that is a cent out; account movement matches an independent sum; the `cents` function is exact and refuses any other shape; the new views refuse writes. ORDER 29's example test now allows an example to expect no rows.

## 4. Not done

- KYA records and the handoff audit (section 0).
- Messages out (`MESSAGE_OUT`) and returns are not viewed. The trail stops at the release decision and intent.
- The query layer still runs only on the synthetic demo day, not on a store you choose.
- The SPARQL graph (ORDER 33) holds the ontology and rules, not these records.
