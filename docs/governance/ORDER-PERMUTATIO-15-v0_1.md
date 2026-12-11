# ORDER PERMUTATIO-15: a conditional hold that keeps earning, v0.1

**Status:** ISSUED and built. Bill's direction, 11 Dec 2026 at 09:26 US Eastern: "Do the weekend extension first and then do the escrow hold."
**Source:** the x402 and tokenized deposits paper, Annex A (9 Dec 2026), section A3 and the proposed ORDER 14 there (renumbered 15, because the weekend build took 14). Rule B28 (deposit tokens), the screening list, the decision register.
**Builder:** Claude. **Merges:** automated once CI is green.

## Acronyms

| Short form | Meaning |
|---|---|
| ACT/360, ACT/365 | Day counts: actual days held, over a 360 or 365 day year |
| OFAC | Office of Foreign Assets Control, US Treasury |
| x402 | An HTTP payment protocol whose auth-capture scheme holds stablecoin in escrow |

## 1. What PERMUTATIO-15 does

| # | Build | Where | Tests (`tests/order_15/test_escrow.py`) |
|---|---|---|---|
| 1.1 | **One record per hold, event-sourced.** States HELD, DISPUTED, RELEASED, REFUNDED, BLOCKED, replayed from the append-only store; one hold id is one hold. | `escrow.EscrowBook` | E13, E16 |
| 1.2 | **Opening**: only the payer's own treasurer commits its money; both parties screened; an uninsured amount above the client's own limit needs that treasurer's acknowledgement. | `EscrowBook.open` | E5, E11, E12 |
| 1.3 | **Attestation**: only the named attestor, for the named condition, with an evidence digest, between funding and expiry, while the hold is held. | `EscrowBook.attest` | E1, E2, E16 |
| 1.4 | **Release, the single commit point**: after attestation, or a two-person override with a reason (the escrow officer first, a second bank person who is not the payer's own); never after expiry; never while disputed. | `EscrowBook.release` | E1, E6, E8, E9, E15 |
| 1.5 | **Re-screening at release and at refund**: a party designated while the money is held turns the hold BLOCKED. Nothing moves and nothing is returned; a decision goes to the sanctions officer with a reporting date ten US business days out (synthetic default; 31 CFR 501.603 is the usual reference, to verify). Overrides are screened like any release. | `EscrowBook._hits`, `_block` | E3, E4, E7 |
| 1.6 | **Disputes freeze the hold** until two bank people resume, release or refund it. | `dispute`, `resolve` | E8, E16 |
| 1.7 | **Expiry**: only the escrow officer refunds, only after expiry, screened. | `refund` | E4, E9 |
| 1.8 | **Interest** on the held balance on the stated day count (ACT/360 or ACT/365, nothing else), paid where the agreement says. | `escrow.interest` | E10 |
| 1.9 | **The comparison**: the same amount for the same days held four ways (x402-style escrow, a tokenized money market fund on chain, a traditional bank escrow account, the tokenized deposit hold), with interest and insured amounts. | `escrow.compare`, `data/escrow_orvane.json` | E14 |
| 1.10 | **PRAETORIUM**: the hold, its blocked twin and the comparison in the Client models panel. | `ui/praetorium.html`, `scripts/export_snapshot.py` | C1 and the UI snapshot test |

Run it: `uv run permutatio escrow`.

## 2. What it shows (synthetic data)

| Finding | Figure |
|---|---|
| Hold | USD 10 million from Orvane to Halden Land Partners until a deed is recorded |
| Released on a Saturday, 45 days in | USD 10 million to the payee; USD 45,000 of interest to the payer (3.60%, ACT/360); USD 44,383.56 on ACT/365 |
| Insured and uninsured | USD 250,000 insured; USD 9.75 million uninsured, above the client's USD 5 million limit, acknowledged at opening |
| Payee designated during the hold | Release BLOCKED after attestation; nothing moves; decision to the sanctions officer, report due in ten business days |
| Four ways, 45 days | x402-style escrow 0; tokenized money market fund USD 48,125; traditional escrow account USD 31,250; tokenized deposit hold USD 45,000 |

**The honest reading of the comparison.** On these synthetic rates the tokenized money market fund earns more than the deposit hold. The hold's advantage over the fund is not yield. It is cash that is a deposit, not fund shares whose price can move, a release at any hour that only happens after attestation and re-screening, and deposit insurance, though that covers only USD 250,000 of USD 10 million. Above the cap, the hold is an unsecured claim on one bank, which is the credit point in Annex A2 of the paper.

## 3. Controls, and the evidence that each one works

Each control was disabled in turn and the order 15 suite rerun. All 23 were caught. Three survived the first pass (a finished or blocked hold refusing a late attestation, a new dispute or a refund); E16 was added.

| Control disabled | Caught by |
|---|---|
| Only the payer's own treasurer opens | E12 |
| One hold id is one hold | E13 |
| Screening at opening | E5 |
| Uninsured above the client's limit needs acknowledgement | E11 |
| Only the named attestor | E1 |
| The condition id must match | E1 |
| An evidence digest | E1 |
| Attest only while held | E16 |
| Attest within the hold's life | E2 |
| Dispute only a held hold | E16 |
| Two different people | E6, E8 |
| The first approver is the escrow officer | E6 |
| The second approver is not the payer's own | E6 |
| Release only a held hold (a dispute freezes it) | E8 |
| No release after expiry | E9 |
| No attestation, no release | E1, E6 |
| An override needs a reason | E6 |
| Re-screening at release | E3, E7 |
| Interest where the agreement says | E10 |
| Only the escrow officer refunds | E9 |
| Refund only a held hold | E16 |
| No refund before expiry | E9 |
| Re-screening at refund | E4 |

## 4. Decisions taken in the build (overturn here if wrong)

| ID | Decision | Why |
|---|---|---|
| P15-1 | **A blocked hold stays blocked in the simulator**; its only path out is the sanctions officer's decision. | Blocked property is not the hold's to release or return. |
| P15-2 | **Insurance is simplified to one depositor of record** (the payer) and one ownership category; no pass-through coverage. | Pass-through rules depend on records the simulator does not keep; stated on every screen. |
| P15-3 | **The release moves on the on-us tokenized deposit rail** and is recorded as one event; it does not pass through the payment release engine, which handles payments leaving the bank. | Both accounts are at Talvane; the hold's own commit point carries the controls. |
| P15-4 | **Ten US business days to report**, as a synthetic default. | To verify against the current rule before anyone relies on it. |
| P15-5 | **The rates in the comparison are synthetic inputs**, including a tokenized fund that out-earns the deposit hold. | The comparison is about structure; the rates are there to be changed. |

## 5. Still not built

- The bank's liquidity treatment of a hold (whether a deposit locked for more than 30 days counts as stable funding, and whether a release on an event undoes that), Annex A3 point 4.
- Tax reporting of the interest (who receives the 1099-INT).
- Escrow for an agent's micropayments (scenarios 2 and 3 of the paper): a paying agent, an approved payee list, an irreversible push rail.
