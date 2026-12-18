# ORDER PERMUTATIO-17: the Know Your Agent gaps, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Let's fix the KYA gaps" (20:16 US Eastern), under the standing instruction that green pull requests merge automatically.
**Source:** charter PERMUTATIO-POL-001 v0.12, Sections 8.6 (dispositions), 8.8 (Know Your Agent), 8.9 (refusals); ORDER PERMUTATIO-16, finding 2.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## Acronyms

| Short form | Meaning |
|---|---|
| KYA | Know Your Agent, charter Section 8.8 |
| HMAC | Hash-based Message Authentication Code, a keyed hash with one shared secret |
| CI | Continuous integration, the automated checks that run on every pull request |
| PASS, HOLD, BLOCK, INDETERMINATE | The four dispositions of charter Section 8.6 (`rails.Disposition`) |

## 1. Before and after, against charter 8.8

| Charter item | Before | After |
|---|---|---|
| Register: Operator | No field | `Identity.operator` |
| Register: Model | Only `version` | `model_version`, `prompt_version` and `validation_status` added |
| Register: Revocation | Behaviour only, no record of who | `Registry.disable(..., by=)` is required, `disabled_by()` returns the person, revocation is terminal |
| Rule 2: an agent cannot widen a mandate | Not covered for revocation | An agent cannot disable an agent: `by` must be a person, never a registered instance |
| Rule 1: out of mandate is BLOCK, logged, principal told on a separate channel | HOLD, no notice | BLOCK, logged, one notice to the principal on the channel `separate from the agent channel` |
| Charter 8.9: no reason returned to the agent | Held | Still held: the agent sees only `Refused("HOLD")` |
| Evidence | Audit list, editable | Each record carries its disposition and a seal chained to the one before. Edits, a deleted middle record and a truncated tail are all detected |
| Rule 6: monitor behaviour, alert on a spike in refusals | None | `behaviour()` counts requests, completions and refusals per authenticated agent. An alert mechanism exists and is off until the owner sets a threshold |

## 2. The behaviour change to red-team first

The draft orchestration order held everything. This order splits it. **Out of mandate is now BLOCK** (charter 8.8 rule 1). **Expired, suspended and revoked stay HOLD**, with a human fallback owner, because those are state problems, not an attempt to act beyond authority. `tests/test_kya.py::test_scope_principal_and_task` now expects `blocked` and four notices. This is a deliberate change, not a side effect.

## 3. Limits, stated plainly

1. **The seal is an HMAC, not a signature.** It proves the audit was not changed by anyone without the key. It does not give a third party proof, because the same key signs and verifies. The key is generated per run and never written into the audit.
2. **The alert has no threshold.** The test `test_no_threshold_is_invented` requires `alert_after` to be `None` by default. Any number would be made up.
3. **Unauthenticated attempts are not counted.** Counting them against a claimed instance would let an attacker inflate a victim's refusals. The test names this.
4. `tests/test_signed_payment.py` has four more positional arguments in two `Identity(...)` calls. It needs `ssh-keygen`, which the authoring sandbox lacks, so only CI runs it. The two identities were built by hand in the sandbox and enroll.

## 4. Owner decisions (proposed)

| Id | Question | This order's default |
|---|---|---|
| D22 | The refusal-alert threshold and window | Off. Set by you |
| D23 | An asymmetric signing key for internal agents. The standard library has no ed25519. Options: the `cryptography` package, or `ssh-keygen` as `signed_payment.py` does | Mechanism built in ORDER PERMUTATIO-18 with `ssh-keygen`. The seal stays an HMAC |

## 5. Still open, not fixed here

- The mandate is a hardcoded `routes` table. `Identity.mandate` is a string that nothing enforces.
- The charter 8.9 metric of unvalidated handoffs was not counted. ORDER PERMUTATIO-20 counts it.
- Whether `release.Directory` and `kya.Registry` should be one registry is recorded, not judged.
- Charter 8.8 rule 4 (cryptographic authentication) holds for client agents through `signed_payment.py`, and not yet for internal agents, which use bearer tokens (D23).

## 6. Tests

`tests/order_17/test_kya_register.py` was written first and failed against the old code (register fields, `by=`, the notice, the seal, the alert window, the authentication case). All pass now, with the existing `tests/test_kya.py` and the order 16 tests.
