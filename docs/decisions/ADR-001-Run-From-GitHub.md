# ADR-001: PERMUTATIO runs from GitHub; builds happen outside it

**Status:** ACCEPTED. Decided by Bill on 1 Dec 2026, 23:25 US Eastern.
**Context link:** charter PERMUTATIO-POL-001 v0.12, open decision D17 (public access). This record decides where the simulator runs, not whether it is public.

## Acronyms

| Short form | Meaning |
|---|---|
| ADR | Architecture decision record |
| CI | Continuous integration |
| JSONL | JSON Lines: one JSON record per line, appended, never rewritten |

## Decision

1. **GitHub is the runtime.** The simulator runs as GitHub Actions jobs, on a schedule (a simulated business day, reconciliation, snapshots) and on manual dispatch. This follows the pattern already proven in Shortening of the Way and planned for Physics of Discretion.
2. **Builds happen outside the runtime.** Code is written in build sessions (Claude), lands through pull requests, and merges automatically once CI is green. Runtime jobs never change code; they only run it and record results.
3. **No separate hosting platform** (Vercel, Railway or similar) for now.

## Why

- One place for code, history, results and audit trail: every run, input and output is visible in the repository and its run history.
- No servers to keep alive, no credentials to hold, and nothing reachable from outside, which suits a synthetic simulator with no network access.
- The engine is deterministic: a run is "replay this day from these inputs", which is exactly what a scheduled job does well.

## Consequences and the rules they create

| Consequence | Rule |
|---|---|
| Actions is a batch runner, not a server: no always-on API and no live clicks | Phase B human actions (checker approval, release, case resolution) run as manually dispatched workflows whose inputs are the decision. The GitHub account that dispatches is the recorded actor |
| The two-person rule needs two different people | A resolution or release needing two people requires dispatches from **two different GitHub accounts**. One account alone can never satisfy it. **Open question for Bill:** who holds the second account (Decision R1 below) |
| Committing a binary SQLite file every run bloats the repository and cannot be read in a diff | The append-only event log is committed as JSONL text. The SQLite store is rebuilt from it at the start of each run, and replay must match |
| GitHub can drop scheduled runs (seen in Shortening of the Way, 19 to 20 Nov 2026) | Every scheduled job has a backup timer and a guard that skips if a run already did real work |
| A failing command piped through `tee` can hide (Shortening of the Way lesson L16) | Workflows run with explicit `bash` so every step fails on error |
| Silent failure is the worst failure | A daily reconciliation job proves trial balances per entity, replays every recorded decision, and turns the run red on any finding or anything unverified |
| Runtime commits must not trigger build CI loops | The runtime commits as a bot with `[skip ci]`, only to data paths, never to code |
| GitHub skips every workflow for a push whose head commit message contains the skip marker anywhere, even in prose. It happened on this ADR's own first commit (1 Dec 2026), so CI never ran | Build commit messages never contain the skip marker. Only the runtime bot uses it, and only on data commits |
| Private repositories on the free plan have a monthly Actions minutes budget, and GitHub Pages for private repositories needs a paid plan | Jobs are time-boxed. Screens are published as private Claude artifacts and attached to each run as workflow artifacts, not on Pages, unless the plan changes |

## Decisions still open

| ID | Question | Recommendation |
|---|---|---|
| R1 | Which second GitHub account acts as the second person for two-person actions? | A separate account held by a real second person (for example a reviewer Bill trusts). A second account held by Bill would be one person with two keys, which defeats the rule |
| R2 | Daily schedule for the simulated business day | 02:17 and 08:47 backup, New York time, matching Shortening of the Way, once PERMUTATIO-1 can settle payments |
