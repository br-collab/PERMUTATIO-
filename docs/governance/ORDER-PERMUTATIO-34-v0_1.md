# ORDER PERMUTATIO-34: every reason the release engine gives is in the register, v0.1

**Status:** ISSUED and built. Bill's direction, 18 Dec 2026: "Next" (04:37 US Eastern). I read it as approval to take the next open item on my own list, the first of the two candidates I named after ORDER 33.
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.5 item 3 (the model quotes a rule's own text), Section 8.6; ORDERS PERMUTATIO-29, 30 and 31.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. The gap

ORDER 31 registered the nine decision codes. Under each code the engine gives a reason, the sentence a person reads. Thirty-two distinct reasons were inline strings, tied to nothing. A reason could be reworded, added or dropped without any test noticing, and a recorded decision could not be traced to the reason behind it.

## 2. What changed

| Item | Where |
|---|---|
| 32 reasons registered, each with an id (`AUTH-01`, `MAND-04`), its code, its disposition where the engine fixes one, and either its fixed text (`{}` where a value is filled in) or the expression the engine computes elsewhere | `reasons` in `data/rules.json` |
| `Reason`, `RuleRegister.reasons` and `RuleRegister.reason_id(code, text)`: a recorded text resolves to its entry. Fixed text wins. A computed entry is used only when no fixed text under the code matches and exactly one computed entry exists. Two fixed matches, or none, resolve to nothing (fail closed) | `permutatio/release.py` |
| Five reasons are computed elsewhere and registered as such with their origin: the order's own checks (`Order.problems`, SHAPE), the standing instruction's gap (`StandingInstruction.covers`, AUTH), the screening gate (`ReleaseEngine._screening`, SCRN), the rail gate (`rails.assess`, RAIL) and the signed payment check (`signed_payment.refusal`, MAND). The texts those functions produce are not registered one by one yet | same |
| The view `v_decisions_with_reasons`, the tables `reasons` and `decision_reasons`, and the example `decision-reasons` | `permutatio/query.py` |

The engine is unchanged. The register is tied to it by a test that parses `release.py`.

## 3. Tests

`tests/order_34/` (15 cases): every `done(...)` call in the engine has a registered entry and every entry has a call (both ways); ids are unique and belong to their code; a static disposition is one the code may carry; each entry is fixed text or computed, never both or neither; no fixed text is claimed by two entries; a recorded text resolves to its entry and not under another code; every decision on the demo day resolves; the query view and example work; each computed entry names an origin function that exists.

## 4. Not done

- The texts the five computed origins produce (about 15 more sentences, most in `StandingInstruction.covers` and `rails.assess`) are not registered individually. They resolve to the computed entry, which is honest but coarse.
- The RDF export (ORDER 33) does not yet carry the reasons.
- The model-call check (ORDER 30) still takes a rule code, not a reason id. A model can quote a rule's text but cannot yet cite the registered reason.
- KYA decisions (`Refused`, "HOLD") are not in this register.
