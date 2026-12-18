# ORDER PERMUTATIO-45: key custody and rotation (decision D24), v0.1

**Status:** ISSUED and built. Bill's decision, 18 Dec 2026 (08:29 US Eastern): separated key custody, rotation every 30 days, "I like the automated rotation".
**Source:** Charter 8.8 (identity: signing key and version; rule 4, authentication is cryptographic), PCI DSS (Payment Card Industry Data Security Standard) v4.0.1 requirements 3.7.4 and 3.7.6, NIST (National Institute of Standards and Technology) SP 800-57 Part 1 Rev. 5.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. The decision

| Part | What | Basis |
|---|---|---|
| Custody | Split: the key service that generates a key and the vault that holds the private half are different parties, and neither is the agent. No person ever sees a private key | PCI DSS 3.7.6 asks for split knowledge and dual control for manual key operations. Here keys are never manual, so the split is between machines |
| Rotation | Automated, every 30 days | Owner's choice. Tighter than NIST's 1 to 3 years for private signature keys, and PCI DSS 3.7.4 only asks for a defined cryptoperiod. Workable because it is automated |
| Overlap | After a scheduled rotation the old key is accepted for 15 minutes | Judgement: requests in flight are not refused |
| Event rotation | Suspected compromise, personnel change, weakened algorithm. Two different people, never an agent. No overlap, the old key stops at once | PCI DSS 3.7.4 cites such events. Dual control from 3.7.6 |

## 2. What was built

- `data/key_policy.json` and `permutatio/key_policy.py`: the policy, loaded and checked, and the `Rotator`, which finds keys at 30 days and rotates them with no person. A key of unknown age counts as due.
- `Registry.rotate_key(...)` in `permutatio/kya.py`: enforces split custody, the two people for an event, a new key that was never used before, and writes `KYA_KEY_ROTATED` with the old and new key **digests only**.
- **Fail safe.** With a key policy, `signature_ok` refuses a key older than 30 days plus the overlap. If the automation breaks, the agent's requests are refused and held, not accepted on a stale key.
- **Replica** (ORDER 42) follows rotations: key version, key start and rotation count.
- **Alert** (ORDER 43): a scheduled rotation causes a few signature refusals, so ALERT-SIGNATURE does not count refusals in the 10 minutes after one. The any-reason spike still counts them. After an event rotation nothing is quiet.
- `v_key_rotations` and the example `key-rotations`. The demo day shows one automated rotation of a keyed pricing agent.

## 3. Not done

- No real keys: the simulator uses stand-in strings. The generator is an injected function, and the real one would call a key service and a hardware security module.
- The enrolment time of a key is optional, so an old registry that never recorded it treats keys as due.
- Rotation does not retire the old key from any external system.
- Event rotations are supported by the registry but nothing yet decides that an event has happened: that is a person's call.

## 4. Tests

`tests/order_45/` (15 cases). Confidence: high on behaviour. The 15 minute overlap and 10 minute quiet window are judgement, labelled as such in the policy.
