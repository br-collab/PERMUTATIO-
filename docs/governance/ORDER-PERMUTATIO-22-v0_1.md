# ORDER PERMUTATIO-22: the message lab requires the call-back, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Approved for next steps" (21:06 US Eastern), after the proposal to turn the ORDER PERMUTATIO-21 control on in the message lab and the live demo.
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.7 (New beneficiary row), Section 8.8 rule 3; ORDER PERMUTATIO-21, section 3.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## Acronyms

| Short form | Meaning |
|---|---|
| BEC | Business email compromise, the fraud where a payment is diverted by a forged change of bank details |
| CI | Continuous integration, the automated checks run on every pull request |

## 1. What changed

| Item | Before | After |
|---|---|---|
| The message lab's release engine | Paid any creditor on one client approval | `require_verified_beneficiary=True`. A creditor the lab has not verified is HOLD with code `BENE` |
| `MessageLab.verify_beneficiary(pay, by="ops.a")` | None | The intake agent proposes the creditor, a different human (bank payments operations) records the call-back with a reference. Nothing happens if the creditor is already verified |
| The scenario helper `approve_as_client` | Authorize only | Verify, then authorize. This is the happy path the whole simulator uses |
| The live demo (`permutatio live`) | The treasurer approves | One added step: the bank calls the client back on a number already on file, then the treasurer approves |
| Order of gates in the release engine | Beneficiary check before approval | After the approval gates, so AUTH and the second-channel hold keep their own tests and reasons. Still a HOLD either way |

## 2. How the 85 breaking tests went down to zero without seeding

Switching the setting on for the lab broke 71 tests. Putting the call-back into the one shared helper cut it to 14. Moving the beneficiary gate after the approval gates removed most of those. The last few call `lab.authorize` directly, so each got an explicit `lab.verify_beneficiary(pay)` before it. The snapshot exporter's morning scenario got the same step for the three payments it releases or screens. The committed UI snapshot did not change.

No fixture lists a payee as already known. Every payment still passes through the call-back step, and three new tests prove that skipping it stops the payment.

## 3. What is still off

`ReleaseEngine.require_verified_beneficiary` is still **off by default**, and the strict expected failure in `tests/order_21` still records that. Engines built directly stay as they were: the order 5 unit tests, the fuzzed ones with random names, and the sweep and escrow demos. The lab, which is the intake path, is on. Flipping the default means giving each of those direct engines the same call-back step or an explicit opt-out. That is a smaller job than it was, and it is listed rather than done.

## 4. Limits

1. **Call-back reference is still a string.** No register of numbers on file exists to check it against.
2. **The helper verifies for you.** `approve_as_client` performs the call-back as part of the happy path, as the scenario helper performs every other step. A test that wants to prove a hold must skip it, as the new tests do.
3. **No revocation of a verified beneficiary**, and the live demo does not show a held payment. A demo of the BENE hold, paying a diverted account, would be the best single picture of the control, and it is not built.

## 5. Tests

`tests/order_22/test_lab_beneficiary.py`: the lab setting, a new supplier held until the call-back and then sent, a second payment needing no new call-back, the same name on a different account held, the record naming agent proposer and human verifier, and an agent refused as the call-back maker. Three of the six fail with the lab setting off. The existing suite passes with the step added where payments were made.

## Finding caught by continuous integration

The replay of a recorded day (`replay_from_message_log`) copies people's recorded facts into a twin lab. It did not copy the two beneficiary event kinds, so a replayed day forgot the call-back and held with BENE. The pull request's continuous integration caught it on `tests/test_signed_payment.py`, which needs `ssh-keygen` and cannot run in the build sandbox. Fixed by copying both kinds, with a regression test in `tests/order_22`.
