# Contributing to PERMUTATIO

Thank you for looking. PERMUTATIO is built in **orders**: each one is a written scope with must-fail tests, kept in `docs/governance/`, and the tests for each live in their own folder under `tests/`. A change is welcome when it fits that pattern.

## Ground rules

1. **Synthetic data only.** Every identifier starts with `SIM-`; banks use test BICs (eighth character `0`); every name is fictional. A real name, account or BIC is a defect (see `SECURITY.md`).
2. **No network.** Nothing in the code may call a payment system, bank, fund or market data source.
3. **The marker stays.** Every message, statement, screen and output carries "SIMULATOR, NO REAL MONEY, NOT A BANK."
4. **Controls are code, and code is tested.** A new control arrives with a test that fails without it. A change to money movement asserts exact amounts on the intended accounts, not just "no error".
5. **Money is `Decimal`.** Never `float`.
6. **House writing style:** no en or em dashes anywhere (a check enforces it); spell out an acronym in full on first use.

## Before you open a pull request

Requires Python 3.12 or later and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest -q
uv run python scripts/check_no_dashes.py
```

These are exactly what CI runs. All five must pass.

## Using PERMUTATIO for your own project

Fork it. In your fork, open the **Actions** tab and enable workflows; then **demo-day** and **live-demo** run under your account. The MIT License lets you adapt it; the ISO 20022 schema files in `schemas/iso20022/` keep their own notice (`NOTICE.md`). Please keep the simulator marker on anything you show, and keep the non-affiliation statement if you keep the Columbia palette.
