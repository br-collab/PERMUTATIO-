# Review CTRL-1: disposition, v0.1

**SIMULATOR, NO REAL MONEY, NOT A BANK.**

**Review:** `REVIEW-CTRL-1-findings.md` (OpenAI Daybreak, external AI reviewer, 2 Dec 2026). **Briefs:** `BRIEF-CONTROLS-REVIEW-v0_2.md`, `BRIEF-SECURE-CODE-REVIEW-v0_1.md`.
**Dispositioned and fixed by:** Claude, 2 Dec 2026, under Bill's standing instruction to build. Every finding was checked against the code before any change; the reviewer's two failing tests were reproduced first.

**Result:** all fifteen findings accepted. Twelve are fixed in full. Three (F09, F11, F14) are fixed in part, with the remainder stated below and carried as open work. The reviewer's three tests are now permanent (`tests/review/test_f01_late_settlement.py` and `test_f03_spendable_cash.py`) and pass. Thirty-four further regression checks, one or more per finding, are in `tests/review/test_ctrl_1_regressions.py`. The suite went from 218 to 260 tests, all passing; ruff, strict mypy and bandit (medium and above) are clean.

**What the review got right that matters most.** Its summary sentence: "The weakest design assumption is that separately supplied descriptions of a transaction agree." Every High finding is an instance. The fixes below follow one rule: each decision takes its facts from one authoritative source at the point of use (the Fed receipt for execution, the order for the parties to screen, the directory for people, the ledger for spendable cash, the mandate for its currency), and a contradiction becomes an exception for a person, never a silent choice.

## Ranked findings

| ID | Verdict | Evidence checked | Fix | Where |
|---|---|---|---|---|
| F01 (High) | **Accepted. Reproduced** (`fed=None` while the last hop was FED_SETTLED). | `where()` took the "proven not executed" branch whenever the case was RESOLVED, even with a Fed receipt on file. A late Fed settlement after release went to suspense, but nothing stopped or flagged a replacement. | The Fed receipt is authoritative. `where()` reports "proven not executed" only when there is no Fed reference. A Fed settlement after resolution moves the held cash to SETTLED and raises RESOLUTION_CONTRADICTED; after release it goes to suspense and raises POSSIBLE_DUPLICATE_PAYOUT for any replacement already sent. A replacement is refused at reservation (REFUSED_ORIGINAL_EXECUTED) and again at send once the original has a Fed reference. The ORDER 2 P4 test now expects REFUSED_ORIGINAL_EXECUTED. | `messages/lab.py`, `reservations.py`, `tests/order_2` |
| F02 (High) | **Accepted.** | The parties to screen came from a caller-supplied list that could omit the beneficiary; a clearance's source was a label the caller set. | `Order.required_parties()` always includes the principal, the account owner and the beneficiary account, plus any listed. `screen()` records the issuer, and a result is authoritative only from a registered screener (`Directory.screeners`). The release gate checks every required party against an authoritative, digest-bound result. | `release.py`, `cli.py`, `tests/order_5` |
| F03 (High) | **Accepted. Reproduced** (as-of funding showed 200000.00 against 199750.00 undated). | `available(as_of)` deducted an outflow only from its value date. | One rule in both views: committed outflows are unavailable from commitment, credits only from maturity. | `ledger.py` |
| F04 (High) | **Accepted.** | Zero, negative and non-finite amounts reached reservation, rails, correspondent and release arithmetic. | Each public decision boundary refuses an amount that is not finite and positive: reservation (REFUSED_INVALID_AMOUNT), rails (BLOCK; funding INDETERMINATE), correspondent (BLOCK; an unreadable vostro is INDETERMINATE) and release (refused at staging; the order must also have two decimals and non-empty names). A non-finite or non-positive FX rate is treated as stale. Posting lines keep signed amounts. | `reservations.py`, `rails.py`, `correspondent.py`, `release.py` |
| F05 (High) | **Accepted.** | A release retry re-ran the gates and could hit the daily limit with its own intent; ledger and inbound message keys answered a retry without comparing content. | At the commit point an existing intent with the same digest returns the committed PASS and sequence; a different digest is blocked. A ledger key reused with different lines or value date, and an inbound message ID reused with different XML, raise IdempotencyKeyReused. | `release.py`, `ledger.py`, `messages/lab.py`, `errors.py` |
| F06 (High) | **Accepted.** | A return was matched on UETR and amount only. | A return in a currency other than the original books nothing and raises RETURN_CURRENCY_MISMATCH for investigation. | `messages/lab.py` |
| F07 (High) | **Accepted.** | Resolution and sweep approvals compared login strings, so two logins of one person passed. | Resolution resolves both people through the directory: unknown or the same person is refused. The release second channel must come from an eligible checker. Sweep signers and fund-list approvers resolve through a people register (`SWEEP_PEOPLE`); an alias of the maker or an unregistered login is refused. | `messages/lab.py`, `release.py`, `sweeps.py` |
| F08 (High) | **Accepted.** | The daily total summed nominal amounts across currencies. | A mandate has a currency (default USD). An order in another currency is blocked, never converted silently. The daily total is per currency and each intent records its currency. | `release.py` |
| F09 (High) | **Accepted. Fixed in part.** | Halt, screening and restaged digest were read before the write transaction; the duplicate UETR check preceded the outbound write. | Under the write lock the commit rechecks the halt, the latest digest and screening, and the send rechecks the UETR. **Open:** no test with two independent writers yet (SQLite BEGIN IMMEDIATE serialises them, but that is the design claim, not an observation), and UETR uniqueness is enforced by the recheck rather than a storage constraint. | `release.py`, `messages/lab.py` |
| F10 (Medium) | **Accepted.** | Cancellation was recorded without schema validation; the validator accepted any number of parts; inbound parsing skipped the schemas; the schema cache grew on any version asked for. | Every outbound type passes the same schema boundary. An envelope must hold exactly one AppHdr and one Document, and the header's message definition must match the document. `parse()` validates before building any object. Only the bundled schema versions can be loaded or cached. | `messages/schema.py`, `messages/model.py`, `messages/lab.py` |
| F11 (Medium) | **Accepted. Fixed in part.** | Release decisions lacked the mandate and reference-data versions; there is no release replay verifier. | Each release decision now records the mandate ID and the rail-register and calendar versions. **Open:** a release replay verifier that resolves those versions and compares every outcome, and a written threat model for tamper detection (the append-only triggers detect edits through the API, not an attacker with the database file). | `release.py` |
| F12 (Medium) | **Accepted.** | An unrecognised audience string received the full reason. | Unknown audiences get the minimal view (order ID and status); the full view needs `person`. | `release.py` |
| F13 (Medium) | **Accepted.** | Route ownership came from the first word of a group's display name. | Each route carries its owning group ID from creation; the client view filters by exact ID. Snapshots regenerated. | `scripts/export_snapshot.py`, `ui/data` |
| F14 (Medium) | **Accepted. Fixed in part.** | lxml was a development dependency only. | lxml is a declared runtime dependency. **Open:** schemas and reference data still live outside the package, so an installed wheel without the checkout cannot run; packaging them as resources and an installed-wheel CI run are carried forward. The simulator is run from a checkout today (ADR-001). | `pyproject.toml`, `uv.lock` |
| F15 (Low) | **Accepted.** | Actions were referenced by movable tags. | checkout, setup-uv and upload-artifact are pinned to full commit IDs, with the tag kept as a comment. | `.github/workflows/*.yml` |

## Notes in the coverage table, also fixed

| Control | Note | Fix |
|---|---|---|
| 11, rail and value date | A missing calendar in the lead-day calculation could raise. | It returns an unknown submission day, which the rail assessment reports as unresolved (INDETERMINATE), never a guessed date. |
| 12, sweeps | Freshness bounded age in one direction only; the confidence level was checked for presence, not range. | A forecast dated after now is held as a clock error; a level outside (0, 1) or any non-numeric figure is refused. |

## Not changed in this pass, carried forward

These come from the reviewer's secure-coding section. None was observed to fail; each is recorded so it is not lost.

1. **Growth.** Event reads load whole result sets and some decisions scan histories. Acceptable at simulator scale; index by business identity and paginate before longer runs.
2. **Crash between record and apply** (`messages/lab.py`, actions recorded before applying). The reviewer's hypothesis, unconfirmed. Needs a fault-injection test at that boundary.
3. **Sweep execution binding.** Bind execution and redemption settlement to the recorded agreement, account and holdings at commit.
4. **Fonts.** The screens request Google Fonts. A self-hosted font removes the external request if the pages are ever served beyond a demo.
5. **Branch protection.** Required CI and independent review for workflow, policy, schema and control changes: a repository setting for Bill.

## Reviewer's note on control 15

The reviewer is right that the brief's wording, "no numbers are hard-coded in the pages", is too strong: ATRIUM shows a hard-coded age of 47 minutes, labelled as sample. The brief stays as sent, as the record of what was claimed. The accurate claim, for future briefs and the README, is: "every engine figure on the screens comes from the engine export; any other value is labelled as sample".
