# Review brief: secure code review of PERMUTATIO, v0.1

**SIMULATOR, NO REAL MONEY, NOT A BANK.** Every bank, client, account and identifier is fictional. Nothing connects to a payment system.

**Authorization:** the owner of this repository (br-collab/PERMUTATIO-, MIT licence) requests this review of his own code. It runs offline on a copy of the source. No external system is in scope.

**Already done by the builder (not independent):** see `SECURITY-SELF-CHECK-2026-12-02.md`. Please check those fixes too.

## Prompt (paste this first)

> Please do a secure code review of my own open-source Python project, PERMUTATIO, a payments simulator for an academic project. I wrote it and I am asking for a defensive review so I can fix weaknesses before publishing it. Review only the attached source, offline. For each area in section 1, tell me whether the code follows common secure coding practice, and where it does not, give the file and line, the risk, and the fix. Where you can, include a small pytest test that shows the weakness and would pass once fixed. Prioritize by risk. Do not contact any external system.

## 1. Review areas

1. **XML parsing.** Inbound ISO 20022 messages are parsed (`permutatio/messages/model.py` `parse`, `schema.py` `schema_errors`). Check that the parser settings follow safe practice for untrusted XML (external entities, entity expansion, very large documents) and that schema validation cannot be skipped.
2. **Input handling.** Parameterized queries in the event store (`permutatio/ledger.py`), safe handling of user inputs in the GitHub Actions workflows (the `live-demo` workflow takes inputs), output escaping in the screens (`ui/*.html`, `ui/common.js` `esc`), and safe export of any data.
3. **Dependencies.** `pyproject.toml` and `uv.lock`; GitHub Actions pinned by tag rather than commit SHA; recommended pinning and update practice.
4. **CI and repository settings.** Workflow permissions, `workflow_dispatch` inputs, artifact uploads, confirmation that no secrets are used, and branch protections you would recommend.
5. **Secrets and data.** Any credential, token, real identifier, real BIC (eighth character not `0`), or path to a real system anywhere in the history.
6. **Robustness.** Inputs that could make the engine, the rail gate, the sweep planner or the tests hang or use unbounded memory.
7. **The published screens.** The pages run in a browser from a static snapshot. Check that snapshot data is always escaped before display and list anything the pages load from outside.

## 2. How to run it

Python 3.12 or later and [uv](https://docs.astral.sh/uv/):

```bash
uv sync
uv run pytest -q                    # the full suite
uv run mypy && uv run ruff check .  # types and lint
uv run permutatio release           # the release engine's controls, tried one by one
uv run permutatio correspondent     # the correspondent gate
uv run permutatio route --currency USD --amount 25000000 --value-date 2027-03-03
uv run permutatio live --beneficiary "Corbel Packaging" --amount 75000 --break-at clearer
```

Governing documents are in `docs/governance/`: the charter `PERMUTATIO-POL-001-v0_12.md` (rules B1 to B33, Annex C tests) and one ORDER file per build, each listing the decisions taken and the open items.

## 3. Format for findings

| ID | Severity (high, medium, low) | Area (section 1 number) | Risk | Evidence (file and line, test or command) | Recommended fix | Confidence (high, moderate, low) |
