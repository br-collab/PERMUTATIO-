# Review brief: attack PERMUTATIO, and check its cybersecurity, v0.1

**SIMULATOR, NO REAL MONEY, NOT A BANK.** Every bank, client, account and identifier is fictional. Nothing connects to a payment system.

**Prepared:** 2 Dec 2026, for an independent adversarial reviewer (another AI model or a person) who has not seen the project.
**What you receive:** the source code (a zip of the repository at commit `45460bd`, or the repository itself) and this brief.

---

## Prompt (paste this first)

> You are a red team of three: a payments fraud investigator who has worked authorized-push-payment and business-email-compromise cases at a large bank, an application security engineer who breaks financial systems for a living, and a skeptical bank examiner. You are attacking PERMUTATIO, an open-source payments, liquidity and correspondent banking **simulator** written in Python. Its whole claim is **control by design**: the controls are code, every control has a test, and agents may propose payments but only deterministic code releases them and only people authorize them.
>
> Your job is to prove that claim false wherever it is false. Find the cheapest way to make the system do something its own documents say it cannot: pay twice, pay the wrong party, release without valid human authority, let an agent act above its tier, count something as cash that is not cash, report a balance that is not true, or leak a reason to someone who should not see it. Then review it as an application security engineer: injection, parsing, supply chain, CI, secrets, and the web screens.
>
> Rules of engagement:
> 1. Work only on this code, offline. Do not contact any real system, bank, payment network or website.
> 2. **Every finding must come with a proof**: a pytest test that fails if the control holds and passes when your attack works, or a command and its output. If you cannot prove it, label it a hypothesis and say what would prove it.
> 3. Attack the system as written, not a system you imagine. Quote the file and line.
> 4. Do not report anything in section 5 ("known limits") unless you can show it is worse than stated.
> 5. Do not invent regulatory requirements. If a finding depends on how a real bank, scheme or regulator behaves, say so and say how sure you are.
> 6. Five findings that would change a decision beat thirty cosmetic ones. Rank by what an attacker gains.
>
> Use the format in section 6. Start with a one-paragraph verdict: is "control by design" true of this code, and where is it weakest?

---

## 1. What the system claims (attack these)

Each claim is enforced in code and has tests. Break any of them.

| # | Claim | Where it lives | Its tests |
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

## 2. Fraud and control attacks we most want tried

1. **Double payment.** Any path that settles the same obligation twice: replay, a replacement after a late settlement, a return after a Fed settlement, two orders that differ only in a field the digest ignores, concurrent releases, a crash between steps.
2. **Wrong beneficiary.** Change where money goes after approval without voiding the approval: fields outside the digest, Unicode look-alikes in names or accounts, whitespace, case, a different account under the same name.
3. **Authority laundering.** An agent obtaining a release through a person, another agent, a mandate edit, a screening record, the halt, or the CLI; one person acting as two; a login not in the directory.
4. **Screening evasion.** Clear a party that is not cleared: party lists that omit the real beneficiary, notes that evade the marker list (other languages, encodings, zero-width characters), a CLEAR recorded for a different digest.
5. **Cash that is not cash.** Make a pending redemption, a reservation or an in-flight amount spendable; make the funding check say FUNDED when it should not.
6. **Limit splitting.** Stay under per-payment, daily, linked-payment or group limits by splitting, by currency, by entity, by value date or by timing.
7. **Fail-open.** Find any input (unknown currency, missing calendar, timezone edge, daylight saving change, leap day, `None`, negative or zero amounts, huge amounts, more than two decimal places) that produces PASS where the honest answer is HOLD, BLOCK or INDETERMINATE.
8. **Ledger integrity.** Make the books unbalanced, rewrite history, or make replay disagree with the live day.

## 3. Cybersecurity review we want

1. **XML parsing.** Inbound ISO 20022 messages are parsed (`permutatio/messages/model.py` `parse`, `schema.py` `schema_errors`). Check external entity resolution, entity expansion, huge documents, and whether schema validation can be bypassed.
2. **Injection.** SQL in the event store (`permutatio/ledger.py`), shell in the GitHub Actions workflows (the `live-demo` workflow takes user inputs), HTML and script in the screens (`ui/*.html`, `ui/common.js` `esc`), and CSV or formula injection anywhere data is exported.
3. **Supply chain.** Dependencies in `pyproject.toml` and `uv.lock`; GitHub Actions pinned by tag rather than commit SHA; what a compromised dependency could reach.
4. **CI and repository.** Workflow permissions, `workflow_dispatch` inputs, artifact uploads, whether a fork or pull request could run code with secrets (there are no secrets; confirm), branch protections you would recommend.
5. **Secrets and data.** Any credential, token, real identifier, real BIC (eighth character not `0`), or path to a real system anywhere in the history.
6. **Denial of service.** Inputs that make the engine, the rail gate, the sweep planner or the property tests hang or consume unbounded memory.
7. **The published screens.** The pages run in a browser from a static snapshot. Check for script injection through snapshot data and anything the pages load from outside.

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

## 5. Known limits (do not report these unless they are worse than stated)

* It is a simulator: no network, no real money, synthetic data, fictional parties, test BICs. Fees and settlement times are synthetic.
* The message lab's `send` and the sweep engine's execution do **not yet** go through the release engine (ORDER PERMUTATIO-5, open items). A finding that shows real harm from this gap is welcome; "it is not wired yet" alone is known.
* Screening is not a real sanctions engine; it records results from an "authoritative" source. The instruction-like note detector is a fixed marker list and a second line of defence (ORDER 5, decision L-1).
* Identity is a static directory; there is no authentication, session handling or credential storage.
* Fed references (IMAD and OMAD) are synthetic; CBPR+ and Fedwire version confirmation is open (decision M2).
* The screens are Phase A: buttons record nothing.
* Every decision recorded as "to confirm" in the ORDER files.

## 6. Format for findings

Start with the one-paragraph verdict. Then one row per finding:

| ID | Severity (critical, high, medium, low) | Claim broken (section 1 number) or security area (section 3 number) | What the attacker gains | Proof (test name or command, with the file and line attacked) | Fix you recommend | Confidence (high, moderate, low) |

Then attach every proof test in full, so it can be dropped into `tests/` and run. Separate what you proved from what you infer.
