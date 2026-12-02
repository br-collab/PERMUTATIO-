# PERMUTATIO

> **SIMULATOR, NO REAL MONEY, NOT A BANK.**
> Every entity, client, account and identifier in this repository is fictional. Nothing here connects to a payment system, a bank, a fund or a market data source.

PERMUTATIO is a G5 payments, liquidity and correspondent banking simulator. It models how one fictional banking group could serve retail customers, commercial companies, large multinational corporates (LMNC) and financial institutions on one platform: cash accounts, cross-currency payments, tokenized deposits, money market fund (MMF) sweeps in fiat and tokenized share classes, and a correspondent bank platform.

The design principle is **control by design**. Agents will do the work, a deterministic release engine will execute, and humans hold the authority. The controls are written as code and tested as code, not written into prompts.

## Why the name

The Romans had a word for moving money without moving coins. As quoted by the Federal Reserve Bank of New York's *Liberty Street Economics*:

> "Permutatio, the transfer of funds from place to place through paper transactions, was Rome's great contribution to ancient banking."
>
> Barlow, quoted in Del Negro and Tao, "Historical Echoes: Cash or Credit? Payments and Finance in Ancient Rome," *Liberty Street Economics*, 22 February 2013.

Two thousand years later the paper is ISO 20022 messages and the place to place is Fedwire, T2, CHAPS and CLS. The problem is the same: the money has to arrive, on time, once, in the right books.

## Status

Built in orders, each with must-fail tests. This README is the authoritative list of what exists.

| Order | Scope | Status |
|---|---|---|
| **PERMUTATIO-0** | The books, the accounts and the clock | **Built** (this branch) |
| PERMUTATIO-1 | Messages (`pain`, `pacs`, `camt`) | Not built |
| PERMUTATIO-UX-0 | ATRIUM (client portal) and PRAETORIUM (bank operating picture) | Phase A mock-ups built (`ui/`); Phase B not built |
| Later | Rails and the rail gate, screening, FX execution, sweeps and the forecasting model, agents and the release engine, the client portal, the correspondent platform | Not built |

### Built in PERMUTATIO-0

| Capability | Where | Charter rules |
|---|---|---|
| Money as `Decimal` only, minor units per currency, rounding against release | `permutatio/money.py` | B22 |
| Reference data as versioned files: entities, role matrix, segments and limits, clients, liquidity | `data/`, `permutatio/refdata.py` | B12, B15, B28 |
| One function for "is this deadline still reachable" across a whole route, failing closed | `permutatio/clock.py` | B4 |
| Holiday calendars for USD (Federal Reserve), EUR (TARGET) and GBP (UK), sourced and dated | `data/calendars/` | B4 |
| Double-entry ledger with separate books per legal entity and permitted inter-entity pairs only | `permutatio/ledger.py` | B17 |
| Append-only event history enforced by the database, idempotency keys on every command | `permutatio/ledger.py` | B18 |
| Position states, where only settled cash is available | `permutatio/ledger.py` | B4 |
| Blocked property as its own account type, released only with evidence from two different people | `permutatio/ledger.py` | B29 |
| Atomic reservations against per-payment ceiling, group limit and platform cap, aggregated over a rolling 24 hours across currencies and group entities | `permutatio/reservations.py` | B1, B22, B23 |
| Replacement refused while the original is unresolved; the original keeps its reservation | `permutatio/reservations.py` | B20 |
| Institutional unattended release disabled | `data/limits.json`, `permutatio/reservations.py` | B21 |
| Every decision recorded with its inputs; replay re-decides from recorded values and fails loudly on any difference | `permutatio/record.py` | B18, B22 |

### Not built yet (and therefore not claimed)

- No payment messages, no rails, no screening, no FX execution, no sweeps, no forecasting model.
- No agents and no language model. PERMUTATIO-0 is rules code only.
- No client portal and no correspondent platform.
- No intraday credit facility logic: the account type exists, but nothing yet counts a facility as available.
- Route deadline checks return the calendar versions they used, but no route decision is recorded yet. That arrives with the release engine.
- JPY and CHF exist only as disabled placeholders. Any leg in either currency refuses the whole route.
- Most rail cut-off times are labelled `SYNTHETIC` simulator assumptions, and EURO1 is `UNVERIFIED` (so it resolves to UNRESOLVED). They must be verified before anyone relies on them.

## Architecture

```
            reference data (versioned JSON in data/)
                         |
        +----------------+-----------------+
        |                                  |
   refdata.py                          clock.py
   entities, role matrix,              calendars and windows,
   limits, client groups               route_status(): REACHABLE,
        |                              NOT_REACHABLE, UNRESOLVED, DISABLED
        |
  reservations.py
  decide(inputs) is a pure function:
  same recorded inputs, same decision
        |
        +-------------> record.py (replay from recorded inputs)
        |
    ledger.py
    double entry per legal entity,
    append-only events in SQLite
```

Key choices, and why:

1. **The decision is a pure function.** `decide()` takes every input it needs (request, limits, rate, time, funds, active reservations, versions) as one recorded object. Replay can therefore prove a decision, years later, without asking live systems.
2. **The database refuses edits.** Triggers abort any `UPDATE` or `DELETE` on events and posting lines. Corrections are reversing events. Balances are derived from events, never stored as a second truth.
3. **Unknown means no.** An unsourced calendar, a date outside coverage, an unverified window, an empty role-matrix cell or a disabled currency never resolves to "go".
4. **Reservation and decision commit together.** One `BEGIN IMMEDIATE` transaction holds the decision event, the posting and the reservation. A crash leaves all of them or none, and two concurrent requests cannot both pass a group limit.

## Segments and limits

Internal risk appetite, approved in charter Annex G2. These are policy choices, not legal thresholds.

| Segment | Per-payment ceiling (USD equivalent) | Group outstanding limit | Unattended release |
|---|---|---|---|
| Retail | 50,000 | 100,000 | Enabled |
| Commercial | 500,000 | 1,000,000 | Enabled |
| LMNC | 20,000,000 | 40,000,000 | Enabled |
| Institutional | 200,000,000 | 200,000,000 | **Disabled** |

Platform cap: the lower of USD 1 billion and 25% of modelled intraday liquidity per currency. Conversion uses a reference rate no older than 15 minutes and rounds against release.

## Repository layout

```
permutatio/          domain code
  money.py           Money, currencies, rounding against release
  refdata.py         reference data loading and role-matrix lookup
  clock.py           calendars, windows, route_status()
  ledger.py          event store, double-entry ledger, position states
  reservations.py    pure decide(), reservation engine, state transitions
  record.py          replay of recorded decisions
data/                versioned reference data (fictional, sourced or labelled)
tests/               must-fail tests and property tests
ui/                  ATRIUM and PRAETORIUM mock-ups, Columbia palette tokens
docs/governance/     charter and build orders
scripts/             house-rule checks
```

## Quickstart

Requires Python 3.12 or later and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest -q
```

A minimal session:

```python
from datetime import UTC, date, datetime
from permutatio.clock import Clock, Leg

clock = Clock()
now = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
route = clock.route_status(
    [Leg("CLIENT_CUTOFF_EUR", date(2027, 3, 3)), Leg("CLS_PAYIN_USD_EUR", date(2027, 3, 3))],
    now,
)
print(route.status)  # NOT_REACHABLE: the CLS pay-in window closed at 10:00 Berlin
```

## Testing

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy                               # strict
uv run pytest -q                          # property tests run 1,000 examples each
uv run python scripts/check_no_dashes.py  # house rule
```

`tests/test_order_0.py` holds the seventeen tests from Section 5 of the build order. Each one would fail on a naive build, and each asserts side effects (postings, reservations, events, state after restart), not only the response. `tests/test_properties.py` checks the reservation invariants over random sequences of requests and releases.

Continuous integration runs all of the above on every pull request.

## Governance

| Document | Purpose |
|---|---|
| [PERMUTATIO-POL-001 v0.12](docs/governance/PERMUTATIO-POL-001-v0_12.md) | The charter: rules B1 to B33, must-fail tests C1 to C61, Annexes A to G |
| [ORDER PERMUTATIO-0 v0.1](docs/governance/ORDER-PERMUTATIO-0-v0_1.md) | The build order for this release |
| [ORDER PERMUTATIO-UX-0 v0.2](docs/governance/ORDER-PERMUTATIO-UX-0-v0_2.md) | ATRIUM and PRAETORIUM: names, Columbia palette, guardrails, must-fail tests |

Changes go through a branch and a pull request, and merge automatically once CI is green (standing instruction from the project owner). Nothing is pushed to `main` directly.

## Academic context

PERMUTATIO is built by Guillermo (Bill) Ravelo as independent work alongside his M.S. in Technology Management at Columbia University School of Professional Studies. It applies the program's themes (technology strategy, operating models, governance of AI and agentic systems) to transaction banking.

The interface palette follows the colors published in Columbia University's visual identity guide (Columbia Blue, Primary Blue and the supporting neutrals), as a nod to where the work was shaped. No Columbia name, crown, logo or other mark is used as branding.

**This project is not affiliated with, sponsored by or endorsed by Columbia University.** Views and design choices are the author's own.

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 Guillermo (Bill) Ravelo.

## Disclaimer

PERMUTATIO is an educational and demonstration simulator. It is not a bank, does not hold or move money, and is not legal, regulatory or financial advice. Regulatory references in the governance documents are the author's reading and must be verified against current primary sources and qualified counsel before any real use. All names of entities and clients are fictional; any resemblance to a real institution is unintended.
