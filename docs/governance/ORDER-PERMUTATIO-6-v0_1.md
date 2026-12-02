# ORDER PERMUTATIO-6: the correspondent banking platform, v0.1

**Status:** ISSUED and built. Bill's direction, 2 Dec 2026 at 11:30 US Eastern: "You are approved to finish all programming in Python."
**Source:** charter PERMUTATIO-POL-001 v0.12, section 13 step 6 ("correspondent platform"), section 7 rules 1 to 9, section 11 (nostro reconciliation), rules B10, B28, B29; Annex C test 22; Annex F tests C48 and C52.
**Builder:** Claude. **Merges:** automated once CI is green.

## Acronyms

| Short form | Meaning |
|---|---|
| RMA | Relationship Management Application: which message types a correspondent may exchange |
| EDD | Enhanced due diligence |
| FATF | Financial Action Task Force |
| BIC | Business Identifier Code (test BICs only: eighth character 0) |

## 1. What is built

| ID | Requirement (charter section 7) | Where | Acceptance tests (`tests/order_6/test_correspondent.py`) |
|---|---|---|---|
| C1 | **One gate for every payment through a vostro**, returning PASS, HOLD or BLOCK with its reason and the checks it passed. | `admit` | Clean payment admitted |
| C2 | **Rule 1, approval.** Only senior management opens a relationship (FATF Recommendation 13); never an agent; a pending relationship and an unknown sender carry nothing. | `approve_relationship` | Three tests |
| C3 | **Rule 2 and B10, no shell banks,** even one marked approved; a shell bank cannot be approved. | `admit`, `approve_relationship` | One test |
| C4 | **Rule 3 and B29, nested banks.** An undeclared nested bank is HOLD (Annex C test 22); a declared nested bank that failed its indirect-use assessment is BLOCK despite its declaration (C52); one that passed is admitted. | `admit` | Two tests |
| C5 | **Rule 4, payable-through off by default.** | `admit` | One test |
| C6 | **Rule 5, the RMA governs messaging.** | `admit` | One test |
| C7 | **Rule 6, transparency.** Missing originator or beneficiary name, account, or address or identifier is HOLD, never guessed. | `admit` | Three cases |
| C8 | **Rule 7, daylight overdraft is hard**, per respondent and currency: exactly at the limit is allowed, one cent past is held. | `admit` | One test |
| C9 | **Rule 8, periodic review.** An overdue EDD refresh holds new payments; an agent drafts the refresh and a different person approves it. | `approve_edd` | One test |
| C10 | **B28, disabled products on every leg** (C48): a JPY or CHF leg anywhere blocks the route; a currency with no vostro is refused. | `admit` | Two tests |
| C11 | **Nostro reconciliation** to the correspondent's statement: the statement must foot, and its closing must equal our books; the difference is named. | `reconcile_nostro` | One test |
| C12 | **Test BICs only** for every respondent. | `data/respondents.json` | One test |
| C13 | **Command line.** `permutatio correspondent` shows ten cases through the gate with their outcomes and reasons. | `permutatio/cli.py` | One test |

## 2. Decisions taken in the build (overturn here if wrong)

| ID | Decision | Why |
|---|---|---|
| C-1 | **Transparency is checked on every payment, with no threshold.** | The EU Funds Transfer Regulation has no general threshold and the charter says missing information triggers a hold. Thresholds in other regimes (for example the US Travel Rule) can be added per corridor later. |
| C-2 | **An overdue EDD refresh holds new payments.** | The charter requires periodic review and human approval; holding is the conservative reading. Some banks restrict rather than hold; owner decision. |
| C-3 | **Senior management is a named list** (POLICY, one fictional person). | FATF Recommendation 13 calls for senior management approval; who counts is an internal choice. |
| C-4 | **Overdraft breaches are HOLD, not BLOCK.** | The limit is never exceeded either way; HOLD lets funding arrive and the payment proceed. |

## 3. Open items

* Vostro postings and the respondent's own statement (`camt.053` per vostro).
* Cover payments (`pacs.009 COV`) and the CORRESPONDENT_DEPENDENT finality class end to end.
* Sanctions screening by regime on the correspondent leg (B24), through the release engine.

## 4. As built (2 Dec 2026)

All thirteen requirements are built with their tests; the full suite, mypy strict, ruff and the dash check pass.
