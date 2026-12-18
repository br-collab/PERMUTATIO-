# ORDER PERMUTATIO-27: the call-back is the bank's, not the client's, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Approved" (21:45 US Eastern), on the recommendation to make the register checker bank-side.
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.7 ("a different human, after call-back verification on a number already on file"); ORDERS PERMUTATIO-21, 24 and 25.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. The gap

A call-back proves something only if the person who makes it is independent of the party being verified. Until now any human entitled for the client could verify a beneficiary or change the numbers on file, including the client's own treasurer. A client's treasurer plus one colleague could change their own call-back number.

## 2. What changed

| Item | Rule |
|---|---|
| `Directory.is_bank_staff(person)` | True when the person's organisation in `data/people.json` is `release.BANK_ORG` ("Talvane Bank"). A test requires that organisation to exist in the register |
| `verify_beneficiary` | The verifier must be bank staff, as well as a different human and entitled for the client |
| `propose_callback_change`, `approve_callback_change` | Both people must be bank staff, different people, and entitled for the client |
| Client approval of a payment | Unchanged. A client's treasurer still approves the payment itself |

## 3. Tests

`tests/order_27/test_bank_side.py` (6 tests), written first. One order 25 test used a retail client to test the entitlement rule. That person is now refused earlier as non-bank, so the test uses a bank person with no entitlements instead, which still tests the same rule.

## 4. Still open

- "Bank staff" is one organisation field. A real bank would also hold the person's role and segregation of duties between coverage and operations.
- Bank staff entitled for every client (`*`) can verify for any client. Per-client assignment of bank staff is not modelled.
