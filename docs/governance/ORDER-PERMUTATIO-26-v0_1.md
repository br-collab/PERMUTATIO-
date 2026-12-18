# ORDER PERMUTATIO-26: the beneficiary and call-back controls are on by default, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Approved" (21:32 US Eastern), covering the flip of the engine defaults after the register change control.
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.7, Section 8.8 rule 3; ORDERS PERMUTATIO-21, 22, 24 and 25.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. What changed

| Item | Before | After |
|---|---|---|
| `ReleaseEngine.require_verified_beneficiary` | `False`, so a directly built engine paid any beneficiary | `True`. A new beneficiary, or changed bank details, is HOLD (`BENE`) until a different human verifies it |
| `ReleaseEngine.callback_numbers` | `None`, so a call-back reference was any string | The register of numbers on file is loaded. A reference must be a number on file |
| `tests/order_21`: `test_the_control_is_on_by_default` | A strict expected failure | Passing, and it also checks the register is loaded |
| `tests/order_21` and `tests/order_5` | Free-string references, or no call-back | A number on file, and a shared `call_back` helper |
| `permutatio release` (narrated) | No call-back step | A call-back step before the approvals |

## 2. Effect

Earlier the flip broke about 85 tests. After ORDERS 22 to 25 only 22 failed, all in two files that build engines directly, and the fix was the call-back step each real path already takes. Nothing was skipped, disabled or relaxed. One test that checks the setting off now sets it off explicitly.

## 3. Still open

- A person can build an engine with the settings off. That is deliberate for tests, and the lab and the CLI never do.
- A verified beneficiary still cannot be revoked.
- Who counts as bank-side for the register checker is not modelled.
