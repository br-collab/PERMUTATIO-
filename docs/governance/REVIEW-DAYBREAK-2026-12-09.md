# REVIEW: Daybreak scan and remediation, 9 December 2026

**Status:** Closed. Five findings fixed in pull request 45 (merge commit `7a51d18`), one test gap closed in the follow-up that adds this record.
**Source:** Bill's report "PERMUTATIO Review and remediation report, 9 December 2026" (PDF, kept outside the repository), the OpenAI Daybreak repeat scan of the same five files as the 8 December scan, and a code review of selected changes across a 49-file comparison.
**Independent check:** Claude, after the merge. GitHub shows pull request 45 merged at 15:24 UTC, the post-merge checks and the GitHub Pages deployment succeeded, and 439 tests passed on main.

## 1. Findings and fixes

| # | Finding | Fix in pull request 45 | Where |
|---|---|---|---|
| 1 | **Reconciliation:** two expected entries with the same reference could each match the one bank entry, so a match rate could exceed 100% (200% during the day, 133.33% at the end of the day in the reviewer's case). | A repeated expected reference is now a DUPLICATE break and is never matched; entries without a reference are not treated as duplicates of each other. The case now gives one match and one break: 100% during the day, 66.67% at the end of the day. | `recon.reconcile` |
| 2 | **Model approval:** a validator's signature covered the written specification but not the calculation code, so the code could change under a signed model. | Each model's fingerprint now covers its specification and the source of every module it calculates with. Changing a shared module changes the fingerprint of every model that uses it. The three model records moved to new versions: FX 1.2.1, daily 1.0.1, hourly 1.0.1, and earlier signatures do not carry over. | `forecast.implementation_digest`, `data/model_inventory.json` |
| 3 | **Model reinstatement:** a stopped unit could be reinstated on clean deadlines that came from before the stop, from the future, from another unit or from another build. | Reinstatement now needs 20 distinct, consecutive, completed clean deadlines for the same unit and the approved build, after both the stop and the validation. | `ModelRisk._shadow_run`, `ModelRisk.reinstate` |
| 4 | **Missing data feeds:** a required feed left out of the inputs altogether was skipped, not treated as missing. | An omitted required feed now stops the model and raises one decision to its owner, however often it is rechecked. | `ModelRisk.status` |
| 5 | **Simulator warning (medium):** the "SIMULATOR, NO REAL MONEY, NOT A BANK" line could scroll out of view. | The line stays fixed at the top of both dashboards; checked at 1280 by 800 and 390 by 844 pixels. | `ui/common.css`, `ui/common.js` |

The 8 December finding on unlabelled command-line exports was already fixed (pull request 39) and was confirmed in both export modes.

## 2. Independent verification after merge

Each fix was undone in turn and the relevant tests rerun, to prove a test guards it:

| Fix undone | Result |
|---|---|
| Repeated expected reference treated as a match | Caught |
| A signature accepted for a different version with the same fingerprint | **Survived**, closed by `test_a_signature_binds_the_version_as_well_as_the_fingerprint` (now caught) |
| Reinstatement on any clean run, not the shadow run | Caught |
| An omitted feed skipped instead of treated as missing | Caught |
| Fingerprint built from the specification only | Caught |
| The warning line allowed to scroll | Caught |

Test count after the follow-up: 440.

## 3. Residual observations (not defects; for a later order)

- **Every edit to a governed module needs a new validation**, including a comment or formatting change, because the fingerprint reads the source text. This is the stricter reading of finding 2 and is deliberate; it makes routine refactoring a model-change event.
- **Line endings change the fingerprint.** A Windows checkout with automatic line-ending conversion would compute different fingerprints from CI. Harmless while CI runs on Linux; worth normalising before any Windows build.
- **The monthly cadence is keyed on the model id** (`SIM-MDL-FXF-001`) inside `_shadow_run`. A cadence field on the model record would keep the rule correct when a second monthly model is added.
- **`model_risk.py` now imports the holiday calendar from `daily.py`.** A shared calendar module would keep the control independent of one model's code.
