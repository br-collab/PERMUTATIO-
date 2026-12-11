# ORDER PERMUTATIO-OTEL: an OpenTelemetry tracing prototype, v0.1

**Status:** PROTOTYPE, for review. **Recommendation: drop. Do not merge.**
**Source:** Bill's direction, 10 Dec 2026: "Let's see if it is worth it or not since a lot of it is synthetic data it shouldn't be too hard."
**Builder:** Cursor agent. This is not a numbered build order. ORDER 14 stays free for the proposed escrow hold.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## Acronyms

| Short form | Meaning |
|---|---|
| OpenTelemetry (OTel) | The tracing and metrics toolkit used here |
| SDK | The OpenTelemetry software development kit |
| UETR | Unique End-to-end Transaction Reference |
| OTLP | OpenTelemetry Protocol, the export format a collector such as Jaeger accepts |

## 1. What the prototype does

Tracing is off unless `permutatio.telemetry.enable()` is called. The engine modules are not edited. `enable()` wraps the functions below and `reset()` puts the originals back. The wrappers read results the engine has already produced. They do not write the event store, and a failure inside a wrapper cannot replace a payment's result.

Span start and end times are the simulated clock (the `now` passed into release, or the message lab's clock). Wall-clock duration is the attribute `permutatio.wall_ns`. Nothing in the engine reads it.

If the OpenTelemetry packages are not installed, `enable()` returns false and changes nothing. Importing the module does not import those packages.

| What is traced | Where the wrapper sits | What a span carries |
|---|---|---|
| One trace per payment, opened at `instruct_and_reserve` | `MessageLab.instruct_and_reserve` | `permutatio.uetr`, `permutatio.end_to_end_id` |
| Screening, at reserve time | `screen_order`, `Watchlist.check`, `ReleaseEngine.screen` | one span per party, with the result |
| Release | `ReleaseEngine.release` and `ReleaseEngine._screening` | `permutatio.release.code`, `permutatio.rail`, the checks list as events, and `RELEASE_INTENT` when a new intent is committed |
| Rail hops | `MessageLab._hop` | `permutatio.hop`, and `permutatio.replayed` when the store already has that hop |
| Correspondent gate | `correspondent.admit` | its own trace. The gate is not on the message-lab path, so it is not a child of a payment |
| Reconciliation | `recon.reconcile_all` and `run_day` | its own trace, one child per account |
| Intraday plan | `intraday.plan` | headroom before the 15:00 redemption, in cents |

Metrics, all observational: screening match latency, screening re-read latency, simulated seconds from instruction to beneficiary credited, holds whose latest traced answer was HOLD, and the intraday headroom gauge.

Run it: `uv run python scripts/otel_demo.py`. A Jaeger compose file is at `docker-compose.otel.yml`. The demo does not need it. The tree is printed from memory.

Tests: `tests/order_otel/test_tracing.py`.

## 2. What it measured (synthetic data, 10 Dec 2026)

`uv run python scripts/otel_demo.py` on this branch.

| Finding | Figure |
|---|---|
| Books with tracing off and on | Identical: same event keys, payloads and posting lines |
| Hop time on the trace against the ledger clock | Match, for the clearer accept, Fed settlement (including the payload `at`) and beneficiary credit |
| Replayed clearer hop | One. Fed settlement calls the hop again. The store keeps a single HOP row. The span is marked replayed |
| Screening re-reads on a clean release | 2 spans. The RELEASE_DECISION row stores one screening line |
| Watch-list hold (Voskar Trading FZE) | HOLD, code SCRN, no RELEASE_INTENT, nothing sent. Screening ran under instruct, before release |
| Screening match, wall clock | 6 observations, 0.000001s to 0.000014s |
| Screening re-read, wall clock | 3 observations, about 0.000031s |
| Trigger to beneficiary credited | 7,200 simulated seconds, because the script advanced the lab clock two hours. The metric is that subtraction |
| Intraday headroom before 15:00 | -63,400,000 cents, which is the plan's low of -634,000 at 13:00. Action KEEP_OVERNIGHT. First negative hour 11:00. Same figures as ORDER 13 |
| Reconciliation | 9 accounts, 10 end-of-day breaks, each break already on the `reconcile_all` result |
| Five settled payments | 0.041s with tracing off, 0.046s with tracing on |
| This order's tests | 14 tests, about 2 seconds, including two intraday runs and two full reconciliations |

The existing suite does not call `enable()`, so it does not pay the "tracing on" figure.

## 3. Verdict

**Drop it. Do not merge.**

The trace is a picture of records the engine already writes.

* Screening results are SCREENING events, written when the payment is reserved.
* The checks, the rail and the code are the `checks` list on RELEASE_DECISION.
* The point of irrevocability is the RELEASE_INTENT row. The span event is that row, copied.
* Each hop's simulated time is the latest CLOCK event before that HOP row, or the lab's opening instant when the clock has not moved. The demo printed both and they matched. Fedwire's own `at` matched as well.
* Holds outstanding are the HOLD decisions.
* The headroom gauge is `min(low path before 15:00)` from `intraday.plan`, in cents. ORDER 13 already says the 3 March plan keeps 634,000 overnight because the low path goes negative at 11:00 and a same-day redemption credits at 15:00.
* Reconciliation spans list the breaks `reconcile_all` already returns, with the same owner per account.

Two calls show up on the trace and are collapsed in the store. Both are visible in the source, and neither is a new fact about a payment:

1. On a clean release, `_after_approval` reads screening evidence twice, once before the lock and once inside the commit (the F09 recheck). The trace shows two `release.screening_check` spans. The decision row stores one screening line. The F09 tests already make the second read change an outcome.
2. `_apply_fed_settled` calls the clearer hop again. The idempotency key keeps one HOP row. The trace shows a second span marked `replayed`. Without that flag the picture would say the clearer accepted twice.

The prototype also showed a way a trace can be wrong while the books stay right. Order ids are per lab. Two fresh labs both number a payment `PAY-SIM-E2E-00002`. A process-global registry filed the second lab's watch-list hit on the first lab's trace. Each lab's own store cannot do that, because the stores are separate. `test_two_labs_keep_separate_traces` now keeps the traces apart. The hazard is a reason to drop the registry.

Screening latency of a few microseconds is the cost of an exact match against three fictional names. It is not a queue, and it will not move with volume until a real screening service exists. Trigger-to-spendable on the scripted street is zero unless the scenario moves the lab clock, and when it does, the CLOCK event is the measurement.

**Where a picture still helps, and where it does not.**

| Question | What already answers it |
|---|---|
| Where screening sits | It runs inside reserve (`_stage`), before anyone approves. The SCREENING events are earlier in the log than APPROVAL and RELEASE_INTENT. The tree draws that. The log order is the same fact. |
| Hold and release timing | RELEASE_DECISION and RELEASE_INTENT carry `now`. A Voskar hold has a decision and no intent. |
| Trigger to spendable cash | Subtract the lab clock at instruction from the lab clock at the beneficiary-credit hop. The demo's 7,200 seconds is a two-hour `advance_to`. |
| Intraday buffer against 15:00 | `DayPlan.action`, `first_negative` and `needed`. The gauge repeats them. |
| A future escrow hold (the proposed ORDER 14) | It would be a HOLD decision and, later, a release, each with `now` on the row. A span would connect the two rows. The rows are the evidence. Tracing does not need to land first. |

**Footprint.** `permutatio/telemetry.py` is 1,122 lines. The tests, the demo and the compose file are 718 lines, and this order is the rest of the write-up. The lockfile grows by 335 lines for the OpenTelemetry packages (API, SDK, and the optional OTLP exporter, which brings in protobuf and requests). They are an optional extra and are also in the dev group so the tests can run. The release engine, message lab, screening, correspondent gate, reconciliation and intraday plan had no lines changed. The wrappers are installed only while tracing is on. That install path is where the cross-lab mix-up lived.

**Determinism and runtime.** Business outputs match with tracing on and off. Span timestamps follow the simulated clock. Wall-clock duration is an attribute and is not an input. The new tests add about two seconds. Five payments were 0.041s off and 0.046s on. The rest of the suite does not enable tracing.

A walkthrough that printed the event store as a tree would be a different, smaller change. This prototype does not justify keeping the SDK, the wrapper registry or the metrics.

## 4. Decisions taken in the prototype (overturn here if wrong)

| ID | Decision | Why |
|---|---|---|
| T-1 | **Drop the prototype. Do not merge.** | Section 3. The ledger already gives the same insight. |
| T-2 | **Off unless `enable()` is called. No-op when the packages are missing.** | The suite and the demos must behave as they do today. |
| T-3 | **Span times are the simulated clock. Wall time is an attribute.** | A trace that used the wall clock would move between runs. The engine must not read it. |
| T-4 | **Wrap, and do not edit the engine.** | The commit point stays the one function it is. The cost is a registry that can join on the wrong key, which T-1 refuses to keep. |
| T-5 | **Correspondent, reconciliation and the intraday plan are their own traces.** | They are not steps of a message-lab payment. Inventing a parent would be a false join. |
| T-6 | **This file is not ORDER 14.** | The escrow hold, if it is built, should keep that number. |

## 5. Still not built, and not recommended

* Shipping OpenTelemetry in the default install.
* A Jaeger service in continuous integration. The compose file is documentation. The demo's evidence is the in-memory tree.
* Tracing as a feed into the store, the screens, or any release decision.
* An escrow-hold scenario. There is no escrow hold in the engine yet.
