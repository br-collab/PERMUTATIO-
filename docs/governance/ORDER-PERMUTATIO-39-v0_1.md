# ORDER PERMUTATIO-39: the sentences behind each computed reason, v0.1

**Status:** ISSUED and built. Bill's direction, 18 Dec 2026 (05:28 US Eastern): "Go on Tier 3".
**Source:** ORDER PERMUTATIO-34 section 4 ("the texts the five computed origins produce are not registered individually").
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. What changed

ORDER 34 left five reasons "computed elsewhere". Each is made of fixed sentences. I estimated about 15. The source holds **49**, so the estimate was wrong by a factor of three. They are now registered, one entry each, as **parts** of their computed parent (`part_of` in `data/rules.json`):

| Parent | Origin | Parts |
|---|---|---|
| SHAPE-01 | `Order.problems` | 3 |
| AUTH-04 | `StandingInstruction.covers` | 6 |
| SCRN-01 | `ReleaseEngine._screening` | 5 |
| RAIL-01 | `rails.assess`, `rails.decide`, `rails.funding` | 32 |
| MAND-06 | `signed_payment.refusal` | 3 |

- `RuleRegister.part_ids(code, text)` returns the sentences a computed reason is made of, in order. It splits at the parent's `joiner` (a semicolon and a space for SHAPE-01 and RAIL-01), takes the shortest run of chunks that fits a part (a sentence may itself hold a semicolon), and picks the most specific part. A piece that fits nothing, or two parts equally, resolves the whole text to nothing. It fails closed.
- `reason_id` is unchanged for whole reasons. Parts never answer it.
- The loader refuses a part whose parent is not a computed reason under the same code.
- Query layer: table `decision_reason_parts`, view `v_decision_reason_parts`, example `decision-reason-parts`.
- RDF graph: `perm:partOf` and `perm:joiner`. SPARQL example `reason-parts` (eleven in all).

## 2. Tests

`tests/order_39/` (17 cases). The core test parses each origin function and requires its sentences to equal the registered parts **in both directions**, so a sentence cannot be added, changed or dropped unseen. Others: every part resolves to itself from its own text; joined sentences resolve in order; a sentence holding the joiner stays one part; an unknown sentence fails closed; a whole fixed reason has no parts; a bad part is refused at load; the view, the example and the graph.

Two ORDER 34 tests were scoped to whole reasons, because a part is not a `done(...)` call. A part with a wildcard (`{}: {}`) is claimed by many texts, so specificity decides, not exclusivity. The ORDER 34 rules still hold for whole reasons.

## 3. Not done, said plainly

- The demo day has no decision with a computed reason (a shape fault cannot be staged, and the day has no screening or standing-instruction fault), so the example `decision-reason-parts` is a defect finder that returns nothing there. A test proves the view on hand-made decisions.
- Rail window reasons come from the clock as free text and are registered as one wildcard part (`{}: {}`), not sentence by sentence.
- A nested join (the named-rail sentence holds its own semicolon list) resolves to one extra part for the inner sentence.
- The model-call check can quote a whole reason id (ORDER 38). It cannot yet quote a part.
