# ORDER PERMUTATIO-31: a register of the release engine's rules, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Build the register and push" (22:06 US Eastern), after the recommendation to register the release engine's rules and their texts.
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.5 item 3 ("the model never explains a rule; it quotes the rule's own text"), Section 8.6; ORDER PERMUTATIO-16 (tier 2 terms) and 30.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. What it is

`data/rules.json` holds the nine decision codes the release engine returns (`AUTH`, `MAND`, `SHAPE`, `NOORD`, `HALT`, `BENE`, `SCRN`, `RAIL`, `ACCP`). Each has the dispositions it can carry, a statement of the rule in plain words, and the charter reference the code itself cites. `release.RuleRegister.load()` reads it.

These are tier 2 terms (ORDER 16): defined by this repository, not by an outside standard. Where the code cites no charter section, the register says so instead of supplying one. `NOORD` cites none, and `MAND` cites only F08 for currency.

## 2. What it is tied to

| Tie | How |
|---|---|
| The code, both ways | A test parses `release.py` and requires every code passed to `done(...)` to be in the register, every registered code to be emitted (`SCRN` and `RAIL` take their disposition from a gate, so they are exempt from the static scan), and every static disposition to be in the code's registered list |
| The charter's four answers | Every registered disposition is PASS, HOLD, BLOCK or INDETERMINATE |
| The model-call check (ORDER 30) | A statement may carry a `rule_code`. Its text must equal the register's text for that code, and every record it cites must be a decision where that rule applied. A model's own paraphrase of a rule is removed |
| The query layer (ORDER 29) | A `rules` table in the snapshot, the view `v_decisions_with_rules`, and the example `decision-rules`: which rule produced each decision, in the rule's own words |

## 3. Tests

`tests/order_31/test_rule_register.py` (13 tests), written first. They cover the file's source and dashes, the two-way drift scan, the dispositions, the lookup and an unknown code, a rule quoted exactly and kept, a paraphrase removed, an unknown rule code removed, a rule cited against a decision where it did not apply, the join in the query layer, and every decision on the demo day having a rule.

## 4. Still open

- The register holds the rule as a statement. The engine's reasons are still written in code, many with the order's own values in them (a party, a limit). Making the engine read its fixed reasons from the register is a larger change to the engine and was not done.
- The rail gate's own reasons (`rails.py`) and the KYA decisions are not in this register.
- A check that a statement of a rule matches what the code does is by reading. The drift scan checks codes and dispositions only, not the logic behind them.
