# ORDER PERMUTATIO-24: the call-back must be to a number on file, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Approved on your recommendations" (21:23 US Eastern).
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.7 ("after call-back verification on a number already on file"), Section 8.8 rule 3; ORDER PERMUTATIO-21 and 22.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. The gap

The call-back reference was a free string. A person could type any value, including a number lifted from the very email that asked for the change. That is the exact attack the call-back exists to stop.

## 2. What changed

| Item | Before | After |
|---|---|---|
| Numbers on file | None | `data/callback_numbers.json`: synthetic numbers per client, recorded at onboarding. One test requires every client in `clients.json` to have at least one |
| `release.CallbackNumbers` | None | Loads the register. `on_file(principal, number)` and `first(principal)`. The engine has no method to add a number |
| `ReleaseEngine.callback_numbers` | None | When set, `verify_beneficiary` refuses a reference that is not on file for that principal (a number from the email, or another client's number) |
| The message lab | Placeholder reference `SIM-CALLBACK-ON-FILE-...` | The register is on. The default reference is a number on file |

An engine built without a register keeps the old behaviour, so existing direct-engine tests are unchanged. This is recorded as an open item, as is the setting for `require_verified_beneficiary`.

## 3. Tests

`tests/order_24/test_callback_register.py` (9 tests), written first. One order 22 assertion was updated: it checked the old placeholder string, which this order replaces.

## 4. Still open

- A person with access to the register file can still change it. Who may change a number on file, under maker-checker, is not modelled.
- The register is not versioned per payment: the audit records the reference, not the register version.
- A verified beneficiary still cannot be revoked.
