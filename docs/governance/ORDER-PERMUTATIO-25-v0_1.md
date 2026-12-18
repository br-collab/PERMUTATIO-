# ORDER PERMUTATIO-25: a change to the numbers on file is maker-checker, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Approved" (21:32 US Eastern), on the recommendation to put the register of call-back numbers under maker-checker.
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.7, Section 8.8 rule 2 (an agent cannot widen authority); ORDER PERMUTATIO-24, section 4.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. The gap

ORDER 24 checks the call-back against a register. Whoever can change the register can defeat the check by adding their own number first.

## 2. What changed

| Item | Rule |
|---|---|
| `propose_callback_change(actor, principal, number, change, reason)` | `change` is `add` or `remove`. A human only (the A4 action tier), entitled for the client. A reason is required. Adding a number already on file, or removing one not on file, is refused. The last number on file cannot be removed |
| `approve_callback_change(actor, principal, number, change)` | A different human, entitled for the client, never an agent. A proposal is approved once |
| `numbers_on_file(principal)` | The file's numbers plus approved additions minus approved removals. `verify_beneficiary` checks against this |
| Audit | `CALLBACK_NUMBER_PROPOSED` and `CALLBACK_NUMBER_CHANGED` events name both people and the reason. The replay of a day copies both |

## 3. Tests

`tests/order_25/test_callback_change.py` (12 tests), written first and failing on the old code.

## 4. Still open

- Maker and checker are people entitled for the client. Whether the checker must be bank-side, not the client's own staff, is not modelled.
- The file `data/callback_numbers.json` is still the starting register. A change to the file itself goes through code review, not this control.
