# ORDER PERMUTATIO-9: one official record per fund, v0.1

**Status:** ISSUED and built. Bill's direction, 5 Dec 2026 at 11:27 US Eastern: "Begin with PR-9."
**Source:** the Coutts and Franklin Templeton tokenised money market fund (MMF) proof of concept, NatWest Group press release of 4 December 2026, recorded in `docs/history/TAAS-HISTORY-AND-HANDOFF-v0_1.md`, Annex B; charter PERMUTATIO-POL-001 v0.12, section 5 and rules B4, B6 and B28; the CTRL-1 lesson (one authoritative source per fact, checked at the point of action).
**Builder:** Claude. **Merges:** automated once CI is green.

## Acronyms

| Short form | Meaning |
|---|---|
| MMF | Money market fund |
| TA | Transfer agent: keeps a fund's official register of who owns its shares |
| PoC | Proof of concept |

## 1. The problem

The simulator already had a fund with a tokenized share class, an on-us tokenized deposit rail and a tokenized deposit product gated by rule B28. Two things were missing.

1. **Nothing said which record was official.** In the BNY and Goldman Sachs model (July 2025) the tokens mirror shares and BNY keeps the official books. In the Coutts model (December 2026) the fund is described as native on a chain and is paid for with deposit tokens. Those need opposite evidence. A token movement proves nothing for a mirrored fund; a transfer agent's statement proves nothing for a register that lives on a chain. The sweep engine settled every redemption on the clock alone, with no evidence at all.
2. **Two agreed controls were not enforced.** The sweep agreement had a `tokenized_allowed` field and funds had a `tokenized_class` field, but no code read either. Found while scoping this order.

## 2. What PERMUTATIO-9 does

| Rule | What it means | Where | Tests (`tests/order_9/test_official_record.py`) |
|---|---|---|---|
| Every fund states its official record | `ownership_record` is TRANSFER_AGENT, MIRRORED_TOKEN or NATIVE_ONCHAIN, with the register named; a fund that does not say is not eligible (unknown means no) | `data/funds.json`, `fund_check` | N1, N2 |
| Every fund states its settlement hours | DEALING_WINDOW, or CONTINUOUS only where the fund's own terms say so; continuous with a settlement lag is refused as not a stated term | `dealing_settlement` | N3, N7 |
| A fund native on a chain needs the client's signed consent | The two-signer sweep agreement must allow tokenized funds | `fund_check` | N4 |
| A deposit token pays only as a verified deposit claim | The role matrix must enable TOKENIZED_DEPOSIT for the currency and segment, the token must be a claim on the entity holding the account, and booking and redemption terms must be on record (rule B28) | `deposit_token_problem`, `data/role_matrix.json` | N5 |
| The token leg travels on the token rail | A deposit-token leg is released at the one commit point over ON_US_TOKEN; a cash leg over ON_US_BOOK | `SweepBook._order` | N6 |
| Only the official record settles shares | Redemptions settle only on evidence from the fund's official record: the transfer agent for a TA or mirrored fund; the chain, at its finality threshold, for a native fund. Evidence needs a reference and is recorded as an event | `evidence_problem`, `settle_redemption` | N8, N10, N11 |
| A subscription on a chain is not a holding until final | Shares in a native fund sit as a token transfer until the chain confirms; they cannot be redeemed, but they do count against the per-fund limit | `confirm_subscription`, `pending`, `plan(pending=...)` | N8, N9 |
| Retries are safe | The same evidence twice changes nothing; different evidence for a settled leg is refused | `_record_evidence` | N8 |

Run it: `uv run permutatio token-sweep`. A Saturday sweep into the fictional Talvane On-Chain Government Fund, paid in deposit tokens, refused on a transfer agent statement and on 5 confirmations, final at 12.

## 3. Controls, and the evidence that each one works

Each control was disabled in turn and the order 4, 7 and 9 suites rerun. Every one was caught.

| Control disabled | Caught by |
|---|---|
| Fund must state its official record | N2 |
| Fund must state its settlement hours | N3 |
| Agreement must allow tokenized funds | N4 |
| Deposit token check applied to the fund | N5 |
| Deposit token terms verified | N5 |
| Deposit token is a claim on the account's entity | N5 |
| Continuous settlement needs no lag | N7 |
| Evidence only from the official record | N8, N10 |
| Chain finality threshold | N8, N11 |
| Evidence needs a reference | N8 |
| Native shares pending until final | N8, N9 |
| Pending subscriptions use the fund limit | N9 |
| Token leg on the token rail | N6 |

## 4. Decisions taken in the build (overturn here if wrong)

| ID | Decision | Why |
|---|---|---|
| P9-1 | **The existing tokenized fund (TGMF) is MIRRORED_TOKEN**, with Talvane Fund Services as the official register. | It matches the BNY and Goldman Sachs structure the thesis started from; the tokenized class is a copy of the register, not the register. |
| P9-2 | **The new fund (TOCF) is fictional and native on a fictional chain**, settles only in deposit tokens, continuously, final at 12 confirmations. | Modelled on the public structure of the Coutts PoC. The release does not name the chain, the register or the hours, so every term here is synthetic. |
| P9-3 | **A fund that takes cash pays in cash**; a deposit token is used only where the fund takes nothing else. | One settlement asset per leg, chosen by rule, not by preference. |
| P9-4 | **Our books keep a record of a native fund's shares, labelled as awaiting the chain until final.** The chain stays the official register; our record follows it. | The bank still needs to know what its client holds; it must not treat its own copy as the register. |
| P9-5 | **Settlement evidence is now required for every redemption**, including funds on the transfer agent's register. | Before this order a redemption settled on the date alone. One authoritative source per fact applies to funds too. |
| P9-6 | **Twelve confirmations** is a synthetic finality threshold. | Finality on a public chain is a property of that chain and must be set per chain with its operator's terms; to verify before any reliance. |

## 5. Not built (carried forward)

- A live chain, wallets, keys or smart contracts: the chain is a named source with a reference and a confirmation count.
- Subscriptions and redemptions in a fund that takes both cash and deposit tokens, choosing between them by cost or timing.
- Reorganisation of a chain after a transfer was treated as final.
- Use of fund tokens as collateral (the TaaS thesis's next step).
- A screen for tokenized holdings; the snapshot and the screens show the role matrix version only.
- Legal analysis of a tokenized deposit's status or a tokenized fund's register under current SEC, transfer agent or UK rules: verify with counsel before any reliance.
