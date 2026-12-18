# ORDER PERMUTATIO-21: new beneficiaries and changed bank details, v0.1

**Status:** ISSUED, first increment built. Bill's direction, 17 Dec 2026: "Continue with next steps" (20:54 US Eastern), after the proposal to audit charter 8.8 rule 3.
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.7 (maker-checker, the New beneficiary row), Section 8.8 rule 3; `permutatio/release.py`.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## Acronyms

| Short form | Meaning |
|---|---|
| BEC | Business email compromise, the fraud where a payment is diverted by a forged change of bank details |
| KYA | Know Your Agent, charter Section 8.8 |
| CI | Continuous integration, the automated checks run on every pull request |

## 1. The audit: where can a beneficiary enter the release path?

Charter 8.8 rule 3: "New beneficiaries are never added by an agent alone." Charter 8.7 names the check: "A different human, after call-back verification on a number already on file", and calls it "the main defence against BEC fraud and agent-mediated payment diversion".

| Path | What the code does | Verdict |
|---|---|---|
| Agent approves its own staged order | `ACTION_TIER` makes `approve` A4, human only, so an agent is refused | **Holds** |
| Agent authorizes a standing instruction (which lists its beneficiaries) | `authorize_standing` requires `approve`, so humans only, and two different people | **Holds** |
| Agent changes or revokes a mandate, clears screening | All A4 | **Holds** |
| Agent stages an order to an account never seen before | Staging is allowed for A2 agents. One entitled human then approves the exact digest | **Gap.** No record of which beneficiaries are known, no call-back, no separate step. A diverted account is released on one approval |
| Changed bank details for a known name | Indistinguishable from any other order | **Gap**, same reason |
| Standing instruction beneficiaries | Two people sign, and at least one must be entitled for the principal | **Holds**, and the order's own wording says the listed accounts are the approval |

## 2. What was built

| Item | Behaviour |
|---|---|
| `propose_beneficiary(actor, principal, account, name)` | A person or an agent (A2) proposes. Nothing is usable yet |
| `verify_beneficiary(actor, principal, account, name, callback_reference)` | A human only (A4), entitled for the principal, and a different person from the proposer. A blank call-back reference, or a verification with no proposal, is refused. The record keeps proposer, verifier and the call-back reference |
| `beneficiary_verified`, `beneficiaries` | A beneficiary is verified only for the exact principal, account and name. Changing the account or the name makes it new |
| Release | With the setting on, a non-standing order to an unverified beneficiary is HOLD with code `BENE`, before the approval step. Standing-instruction orders are unaffected |
| `ReleaseEngine.require_verified_beneficiary` | The setting. **Off by default** |

## 3. Why it is off by default, stated as the gap it is

Switching it on for every engine broke 85 existing tests. They pay brand-new beneficiaries by design: hypothesis-generated names, and a message lab that derives a creditor account from the creditor's name. I did not seed fixtures to silence them, because a fixture that pre-verifies every payee defeats the control it is meant to exercise. The default-on test is a **strict expected failure** (`test_the_control_is_on_by_default`), so the gap stays visible, and CI turns red the day the default is flipped without removing its marker.

The next increment: turn it on in the message lab and the CLI, and add the call-back step to the live demo, where it belongs, since paying a new supplier is exactly the story. The fuzz tests keep the setting off, on purpose.

## 4. Limits

1. **The call-back reference is a string.** There is no register of numbers on file to check it against, so the code proves a different human recorded a call-back and cannot prove the call was made.
2. **No revocation.** A verified beneficiary stays verified. Removing one is a later increment.
3. **Verifier entitlement uses the existing rule** (`approve_for`). Whether a bank coverage person should verify a client's payee, and who calls back, is a policy choice I did not make.
4. **Release-time only.** Staging an order to an unverified beneficiary is still allowed, as it is for any order. The hold is at release.

## 5. Tests

`tests/order_21/test_beneficiary_register.py`, written first and failing against the old code. It covers a held order to an unverified beneficiary, the full agent-proposes and human-verifies path, an agent alone, a proposal without verification, the verifier being a different person, a verification with no proposal, a blank call-back reference, a verifier not entitled for the principal, changed account, changed name, another principal, the kept record, the setting being off, and the strict expected failure for the default.
