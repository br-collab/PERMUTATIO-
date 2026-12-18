# ORDER PERMUTATIO-18: cryptographic authentication for internal agents, v0.1

**Status:** ISSUED and built (mechanism only). Bill's direction, 17 Dec 2026: "Approved for next steps." (20:30 US Eastern), following the proposal to take decision D23 first.
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.8 rule 4; ORDER PERMUTATIO-17, decision D23.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## Acronyms

| Short form | Meaning |
|---|---|
| KYA | Know Your Agent, charter Section 8.8 |
| ed25519 | The Edwards-curve digital signature algorithm over Curve25519 |
| CI | Continuous integration, the automated checks run on every pull request |

## 1. Decision taken, and why

D23 asked how an internal agent should sign. **Default taken: `ssh-keygen` with ed25519, the tool `signed_payment.py` already uses.** Reasons: no new dependency (the repo has one runtime dependency), no network, and one signing method to review instead of two. The alternative, the `cryptography` package, stays open. Say so and it is a replacement of `ssh_verify` alone.

## 2. What was built

| Item | Behaviour |
|---|---|
| `Registry.enroll(identity, public_key=...)` | Optional public key. A blank key, or a key already enrolled for another instance, is refused |
| `handoff_signing_bytes(...)` | The exact bytes signed. Binds namespace `permutatio-kya-handoff-v1`, sender, recipient, case reference, task and the digest of the evidence. Change any one and the signature fails |
| `Handoff.assign(..., signature=)` | A keyed sender must sign every request. A bearer token alone is not enough, which is the point of rule 4 |
| `Handoff(signed_only=True)` | Refuses any sender with no key. Off by default |
| Failure | HOLD, logged and counted as a refusal. The agent learns no reason (charter 8.9). Out of mandate stays BLOCK whatever the signature says |
| Verifier | Injected into the `Registry`, default `ssh_verify` |

## 3. Limits

1. **The demo desk is not keyed.** `orchestration_demo.Desk` still enrolls agents without keys, because generating them needs `ssh-keygen` and a decision on where private keys live. Rule 4 therefore holds for any agent enrolled with a key, and not yet for the demo agents.
2. **Key custody is not designed.** Who holds the private key, how it rotates and how a lost key is revoked are owner decisions (D24, below). Revoking the agent in the registry is the only revocation here.
3. **Only `assign` is signed.** `complete` still authenticates the worker by token. Signing the result is the next increment, and it matters, since a result is what a human relies on.
4. **The sandbox lacked `ssh-keygen`.** The logic tests run with a stand-in verifier. The real end-to-end test is skipped on a machine without the tool and is required in CI.

## 4. Owner decisions (proposed)

| Id | Question | This order's default |
|---|---|---|
| D23 | Signing method for internal agents | `ssh-keygen` ed25519, as above |
| D24 | Key custody and rotation for internal agents | Not designed |

## 5. Tests

`tests/order_18/test_kya_signing.py`, written first and failing on import against the old code. It covers a good signature, a missing one, a changed task, case reference and evidence, another agent's key, a stolen token without the key, `signed_only`, BLOCK taking precedence, key reuse and blank keys, a revoked agent with a valid signature, and the real `ssh-keygen` round trip.
