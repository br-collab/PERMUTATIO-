# Review brief: controls assurance and secure code review of PERMUTATIO, v0.1

**SIMULATOR, NO REAL MONEY, NOT A BANK.** Every bank, client, account and identifier is fictional. Nothing connects to a payment system.

**Prepared:** 2 Dec 2026, for an independent reviewer (another AI model or a person) who has not seen the project.
**What you receive:** the source code (a zip of the repository at commit `45460bd`) and this brief.

---

## Prompt (paste this first)

> You are an independent review panel of three: a payments operations and financial crime controls specialist from a large bank, a senior software engineer who does secure code reviews of financial systems, and a bank examiner who tests whether stated controls actually work. You are reviewing PERMUTATIO, an open-source payments, liquidity and correspondent banking **simulator** written in Python for an academic project. Its central claim is **control by design**: the controls are code, every control has a test, and software agents may propose payments but only deterministic code releases them and only people authorize them.
>
> Your task is a controls assurance review and a secure code review of the current build. For each stated control in section 1, check whether the code actually enforces it, including at edge cases the existing tests may not cover. Where a control has a gap, show it. Then review the code against common secure coding practice for financial software: input validation, XML parsing, data handling, dependencies, CI configuration and the web screens.
>
> Ground rules:
> 1. Review only this code, offline. Do not contact any external system or website.
> 2. **Back every finding with evidence**: ideally a pytest test that demonstrates the gap (it fails today and would pass once the control is fixed), or a command and its output. If you cannot demonstrate it, label it a hypothesis and say what evidence would confirm it.
> 3. Review the system as written. Quote the file and line.
> 4. Do not report items in section 5 ("known limits") unless the evidence shows they are worse than stated.
> 5. Do not invent regulatory requirements. If a finding depends on how a real bank, payment scheme or regulator behaves, say so and give your confidence.
> 6. Prioritize. Five findings that would change a design decision are worth more than thirty cosmetic ones. Rank by impact on the control's purpose.
>
> Use the format in section 6. Start with a one-paragraph conclusion: does the code support the "control by design" claim, and where is it weakest?

---

## 1. The stated controls (verify each)

Each control is enforced in code and has tests. Check whether it holds, including at edge cases.

| # | Control | Where it lives | Its tests |
|---|---|---|---|
| 1 | **A payment is paid at most once.** Duplicate UETRs are refused; a resend of an outcome-unknown payment is refused; an idempotency key reused with different content raises. | `permutatio/messages/lab.py` (`send`, `instruct_and_reserve`), `permutatio/reservations.py` | `tests/order_1`, `tests/order_1h` |
| 2 | **Money moves only in balanced, append-only double entry.** Events and posting lines cannot be updated or deleted (database triggers); every entity's trial balance is zero. | `permutatio/ledger.py` | `tests/order_0` |
| 3 | **Only settled cash is spendable.** Reserved, in-flight, unresolved, redemption-pending and tokenized-in-transfer amounts are not available. | `permutatio/ledger.py` (`available`), `permutatio/sweeps.py` (`position`) | `tests/order_0`, `tests/order_4` |
| 4 | **An outcome-unknown payment is never resolved by silence.** Resolution needs written evidence and two different people; a Fed settlement that arrives later goes to suspense, never lost. | `lab.py` (`resolve_not_executed`, `where`, `_apply_fed_settled`) | `tests/order_1h`, `tests/order_2` |
| 5 | **Approval binds the exact order.** An approval signs a SHA-256 digest of the canonical order; any change voids it. | `permutatio/release.py` (`Order.digest`, `approve`, `release`) | `tests/order_5` |
| 6 | **Maker and checker are two different people**, not two logins. | `release.py` (`Directory`) | `tests/order_5` |
| 7 | **Agents hold no authority.** No agent approves, releases, halts, resumes, changes a mandate or clears screening; each agent is limited to its tier; staged orders carry provenance. | `release.py` (`Directory.require`, `stage`) | `tests/order_5` |
| 8 | **Screening must cover every party with an authoritative result.** An agent's extraction or an instruction-like note never clears. | `release.py` (`_screening`, `_instruction_like`) | `tests/order_5` |
| 9 | **One commit point.** Mandate version and daily limit are rechecked and the intent is written in one transaction; a crash leaves nothing; a retry sends once. | `release.py` (`release`) | `tests/order_5` |
| 10 | **Reasons go to people only.** Agents see a status; external systems see a generic code for policy refusals. | `release.py` (`ReleaseResult.view`) | `tests/order_5` |
| 11 | **The rail gate fails closed and never moves a value date later or swaps a rail the client named.** | `permutatio/rails.py` (`decide`, `assess`) | `tests/order_3` |
| 12 | **Sweeps need a two-person agreement and a forecast interval;** an agent change to the fund list without a second human blocks; a suspended fund's redemption is never cash. | `permutatio/sweeps.py` | `tests/order_4` |
| 13 | **Correspondent payments pass one gate:** no shell banks, declared and assessed nested banks, transparency, hard overdraft limits, disabled currencies on any leg. | `permutatio/correspondent.py` (`admit`) | `tests/order_6` |
| 14 | **Every outbound message validates against its official ISO 20022 schema** and carries the simulator marker. | `permutatio/messages/model.py`, `schema.py`, `schemas/iso20022/` | `tests/order_1` |
| 15 | **The client screen shows only that client's records;** no numbers are hard-coded in the pages. | `scripts/export_snapshot.py` (`client_view`), `ui/` | `tests/ux_0` |
| 16 | **Every decision can be replayed** from recorded inputs and versions, and tampering is detected. | `permutatio/record.py`, `rails.py` (`replay`), `lab.py` (`replay_from_message_log`) | several |

## 2. Control scenarios to examine first

1. **Duplicate payment.** Can the same obligation settle twice through replay, a replacement after a late settlement, a return after a Fed settlement, two orders that differ only in a field outside the digest, concurrent releases, or a failure between steps?
2. **Beneficiary integrity.** Can where the money goes change after approval without voiding the approval: fields outside the digest, look-alike Unicode characters, whitespace or case differences, a different account under the same name?
3. **Segregation of duties.** Can an agent's proposal reach release without valid human authority (through a person, another agent, a mandate change, a screening record, the halt or the command line)? Can one person act as both maker and checker? Is an unregistered login handled safely?
4. **Screening completeness.** Can a party be treated as cleared when it is not: a party list that omits the real beneficiary, a note that the instruction-like text check misses (other languages, encodings, zero-width characters), a clear result recorded for a different digest?
5. **Available cash.** Can a pending redemption, a reservation or an in-flight amount be counted as available? Can the funding check report FUNDED when it should not?
6. **Limit aggregation.** Do per-payment, daily, linked-payment and group limits hold when payments are split by amount, currency, entity, value date or timing?
7. **Fail-closed behaviour.** Does any input (unknown currency, missing calendar, time zone and daylight saving edges, leap day, empty values, zero, negative or very large amounts, more than two decimal places) produce PASS where the correct answer is HOLD, BLOCK or INDETERMINATE?
8. **Ledger integrity.** Can the books become unbalanced, can history be rewritten, or can replay disagree with the live day?

## 3. Secure code review areas

1. **XML parsing.** Inbound ISO 20022 messages are parsed (`permutatio/messages/model.py` `parse`, `schema.py` `schema_errors`). Check that the parser settings follow safe practice for untrusted XML (external entities, entity expansion, very large documents) and that schema validation cannot be skipped.
2. **Input handling.** Parameterized queries in the event store (`permutatio/ledger.py`), safe handling of user inputs in the GitHub Actions workflows (the `live-demo` workflow takes inputs), output escaping in the screens (`ui/*.html`, `ui/common.js` `esc`), and safe export of any data.
3. **Dependencies.** `pyproject.toml` and `uv.lock`; GitHub Actions pinned by tag rather than commit SHA; recommended pinning and update practice.
4. **CI and repository settings.** Workflow permissions, `workflow_dispatch` inputs, artifact uploads, confirmation that no secrets are used, and branch protections you would recommend.
5. **Secrets and data.** Any credential, token, real identifier, real BIC (eighth character not `0`), or path to a real system anywhere in the history.
6. **Robustness.** Inputs that could make the engine, the rail gate, the sweep planner or the tests hang or use unbounded memory.
7. **The published screens.** The pages run in a browser from a static snapshot. Check that snapshot data is always escaped before display and list anything the pages load from outside.

## 4. How to run it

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

## 5. Known limits (do not report these unless the evidence shows they are worse than stated)

* It is a simulator: no network, no real money, synthetic data, fictional parties, test BICs. Fees and settlement times are synthetic.
* The message lab's `send` and the sweep engine's execution do **not yet** go through the release engine (ORDER PERMUTATIO-5, open items). A finding that shows a concrete consequence of this gap is welcome; "it is not wired yet" alone is known.
* Screening is not a real sanctions engine; it records results from an "authoritative" source. The instruction-like note detector is a fixed marker list and a second line of defence (ORDER 5, decision L-1).
* Identity is a static directory; there is no authentication, session handling or credential storage.
* Fed references (IMAD and OMAD) are synthetic; CBPR+ and Fedwire version confirmation is open (decision M2).
* The screens are Phase A: buttons record nothing.
* Every decision recorded as "to confirm" in the ORDER files.

## 6. Format for findings

Start with the one-paragraph conclusion. Then one row per finding:

| ID | Severity (critical, high, medium, low) | Control (section 1 number) or review area (section 3 number) | Impact on the control's purpose | Evidence (test name or command, with the file and line) | Recommended fix | Confidence (high, moderate, low) |

Then attach every evidence test in full, so it can be dropped into `tests/` and run. Separate what you demonstrated from what you infer.
