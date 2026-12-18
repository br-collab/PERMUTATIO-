# ORDER PERMUTATIO-28: a verified beneficiary can be revoked, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Approved" (21:45 US Eastern), on the recommendation to add revocation of a verified beneficiary.
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.7 and Section 8.8 rule 3; ORDERS PERMUTATIO-21 and 27.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. The gap

A beneficiary, once verified, stayed payable for ever. A supplier found to be a fraud, or an account found to be compromised, could not be stopped, and a payment already approved would still be sent.

## 2. What changed

| Item | Rule |
|---|---|
| `revoke_beneficiary(actor, principal, account, name, reason)` | One bank human (the `revoke_mandate` action tier, so never an agent), with a reason. Refused if the beneficiary is not verified. Revoking reduces risk, so it needs one person, like the emergency halt |
| `beneficiaries()` and `beneficiary_verified()` | A verification counts only if no later revocation of that beneficiary exists |
| Payments already approved | Held at release with code `BENE`, not sent |
| Reinstating | A revocation needs a new proposal made after it, and a new call-back, before the beneficiary is payable again |
| Audit | `BENEFICIARY_REVOKED` names the person and the reason. The replay of a day copies it |

## 3. Tests

`tests/order_28/test_revoke_beneficiary.py` (8 tests), written first and failing on the old code.

## 4. Still open

- Revocation applies to the exact principal, account and name. Revoking every payee on a compromised account at once is not modelled.
- Whether a revocation should notify the client on a separate channel (as KYA rule 1 does for blocked agent actions) is not decided.
