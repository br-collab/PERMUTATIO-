# ORDER PERMUTATIO-UX-0: ATRIUM and PRAETORIUM, the two faces of the platform, v0.2

**Status:** ISSUED. Bill approved decisions UX1 to UX4 as recommended on 1 Dec 2026, 23:05 US Eastern.
**Version history:** v0.1 draft 1 Dec 2026, 23:00. v0.2 issued 1 Dec 2026, 23:05, with Phase A mock-ups built.
**Drafted:** 012300R DEC 26 (Tue 1 Dec 2026, 23:00 US Eastern).
**Author:** Claude. **Builder:** Claude. **Merges:** automated once CI is green (standing instruction from Bill, 1 Dec 2026, 23:05). **Verifies:** Claude.
**Governing document:** PERMUTATIO-POL-001 v0.12, especially rules B14 (simulator marker), B18 (decision record), B21 (institutional unattended release disabled), B26 (FX transparency) and the maker-checker and XAI disposition rules.
**Depends on:** PERMUTATIO-0 (books, accounts, clock). Screens that show messages, rails, sweeps or release decisions show labelled synthetic fixtures until PERMUTATIO-1 and later orders supply live simulator data.

## Acronyms

| Short form | Meaning |
|---|---|
| COP | Common operating picture (one shared view of the situation, from military command practice) |
| GTB | Global transaction banking |
| UI | User interface |
| UAT | User acceptance testing |
| WCAG | Web Content Accessibility Guidelines |
| XAI | Explainable artificial intelligence (every disposition shows its reasons) |
| KYC, KYB, KYA | Know your customer, know your business, know your agent |
| FX | Foreign exchange |
| SLA | Service level agreement |

## 1. What this order builds

Two web surfaces over the same books:

1. **ATRIUM**, the client portal. What a treasurer, an operator or an approver at a client sees: balances, payments, approvals, service requests, and an assistant.
2. **PRAETORIUM**, the bank's operating picture. What the platform's leadership and operations see: the decision queue first, then liquidity, exceptions, readiness and the gaps the picture cannot see. It carries forward the method of Bill's GTB Common Operating Picture v0.8.2 (decision queue as the agenda, frozen figures on stale sources, escalation clock, "what this picture cannot see"), applied to the simulator's own data.

## 2. Names (for approval)

| Surface | Name | Why |
|---|---|---|
| Client portal | **ATRIUM** | In a Roman house the atrium was where clients were received by their patron each morning. The client relationship lives here. |
| Bank operating picture | **PRAETORIUM** | The commander's headquarters in a Roman camp, where the picture was held and the decisions were made. It keeps the COP's military lineage without the acronym. |

Alternates if either does not land: SPECULA (watchtower) for the bank view; FORUM for the client portal.

## 3. Design reference (patterns, not copies)

Leading bank portals (for example the CashPro screens Bill captured on 1 Dec 2026) share proven patterns. ATRIUM adopts the **patterns** below and redraws them in its own visual language. Nothing is traced, copied or named after another bank's product.

| Pattern observed in market | ATRIUM screen | What PERMUTATIO adds |
|---|---|---|
| Home with task tiles counted by type (payment, file, ACH approvals, positive pay exceptions) | **Today**: tasks by type, reminders, quick actions | Each tile shows its oldest item age and the cut-off it is racing (from `route_status()`) |
| Favourite account balances with refresh time | **Accounts**: balances by entity and currency | Position states shown separately: settled cash, reserved, in flight, unresolved, tokenized, redemption pending. Only settled cash is labelled available |
| Payment input and templates | **Pay**: new payment, templates, batch upload | Funding disposition before submit (FUNDED, WILL_QUEUE, WILL_FAIL, CAP_BREACH, SWEEP_PENDING, INDETERMINATE) and FX total landed cost with an independent benchmark (B26) |
| Approvals queue | **Approve**: maker and checker queue | Checker cannot be the maker; above-ceiling and linked payments show why a second channel is required |
| Find transaction with filter chips and "report a problem" | **Search**: filter chips, export | Every row shows payment identity and obligation identity (B20) |
| Service request timeline (submitted, reviewed, processed, completed) | **Cases**: request tracker with timestamped steps | Each step names who or what acted (person, agent, rule) and the evidence it produced |
| Service dashboard and to-do list | **Cases** home | SLA clock per case, escalation shown |
| Administration: users, entitlements, administration approvals | **Admin**: users, roles, limits | KYC, KYB and KYA status per user and per agent; dual control on entitlement changes |
| Chat assistant that discloses it is not a person | **Ask** panel | States what it can and cannot do. Read only in this order: it explains, finds and drafts, and it never approves, releases or changes an entitlement |
| Alert preferences (email, mobile, text) | **Alerts** | Alerts carry the disposition and reason code, not just "action required" |

PRAETORIUM screens, in this order: **Decisions** (agenda first), **Liquidity** (per currency against the platform cap), **Exceptions** (HOLD, BLOCK, INDETERMINATE, UNRESOLVED by age), **Clock** (every rail and cut-off, REACHABLE, NOT_REACHABLE, UNRESOLVED), **Clients** (segment, limits used), **Readiness**, **Sources and controls** (stale sources, gaps with no owner, gaps with no number), **Dictionary**.

## 4. Palette (Columbia University visual identity)

Source: Columbia University visual identity guide, color page (visualidentity.columbia.edu/content/color), read 1 Dec 2026.

| Token | Columbia name | HEX | Use in PERMUTATIO |
|---|---|---|---|
| `--brand-light` | Columbia Blue (Pantone 290C) | #B9D9EB | Selected states, highlights, header band. **Black text only; never white on it** (guide rule) |
| `--brand` | Primary Blue (7686C) | #1D4F91 | Navigation, primary buttons, headings |
| `--brand-deep` | Secondary Blue 1 (287C) | #003087 | PRAETORIUM header, focus outline |
| `--brand-mid` | Secondary Blue 2 (3005C) | #0077C8 | Links |
| `--brand-soft` | Secondary Blue 3 (284C) | #6CACE4 | Charts, second series |
| `--accent` | Accent 1 (718C) | #C75000 | WATCH status and rules only (guide: accent at most 30%) |
| `--ink` | Neutral 1 | #222222 | Body text |
| `--ink-2` | Neutral 2, Cool Gray 11C | #53565A | Secondary text, FROZEN status |
| `--line` | Neutral 3, Cool Gray 2C | #D0D0CE | Rules, borders |
| `--paper` | Neutral 4 | #F0F0F0 | Page background |
| `--ok` | Transactional 1 | #228848 | PASS, ON TRACK, settled. Status use only. The guide's RGB for this color does not match its HEX; HEX is used and must pass the contrast test |
| `--stop` | Transactional 2 | #DC2A2A | BLOCK, AT RISK, refused. Status use only |

Rules from the guide that become tests: primary colors at least 60% of color use; one accent; transactional colors only for status; WCAG 2.2 AA on every foreground and background pair. Status is never carried by color alone: every status chip also carries its word (PASS, HOLD, BLOCK, INDETERMINATE).

Dark mode uses the same tokens with Neutral 1 as the page and Columbia Blue as text accent, re-tested for contrast.

## 5. Build approach

1. One static web application per surface, no server: it reads simulator snapshots exported as JSON by PERMUTATIO, each stamped with the simulator marker and the event sequence it was taken at.
2. A design-token file holds the palette; no color is written anywhere else.
3. Hosted as private Claude artifacts for review, and in the repository under `ui/atrium/` and `ui/praetorium/`.
4. Phase A (this order): clickable screens on synthetic fixtures plus live ledger balances, reservations and route clock from PERMUTATIO-0. Phase B (after PERMUTATIO-1 and the release engine): live payments, cases and decisions.

## 6. Guardrails

1. **No other bank's name, logo, product name, screens or trade dress.** "CashPro" and "Bank of America" never appear in code or UI; a CI check fails the build if they do.
2. **No Columbia name, crown or logo as branding.** Colors only, plus the non-affiliation statement in the footer: "Not affiliated with or endorsed by Columbia University."
3. **Simulator marker on every screen and export:** "SIMULATOR, NO REAL MONEY, NOT A BANK."
4. **Synthetic data only**, `SIM-` identifiers, fictional Talvane entities and clients.
5. **The assistant has no authority.** In this order it cannot approve, release, cancel or change entitlements, by construction (no such calls exist in its toolset), not by prompt.
6. No dashes (en or em) in any UI string or document; acronyms spelled out on first use, including in the UI (tooltips and the Dictionary screen).

## 7. Tests that must fail on a naive build (and pass here)

1. A screen or export without the simulator marker fails the test.
2. A checker who is also the maker cannot approve; the button is absent and the attempt is refused with a reason.
3. A balance tile shows "available" only for settled cash; reserved, in-flight, unresolved, tokenized and redemption positions are shown and labelled separately.
4. A payment whose route is UNRESOLVED or NOT_REACHABLE cannot be submitted as on time; the reason and the leg that failed are shown.
5. In PRAETORIUM, a decision whose source is stale shows FIGURES FROZEN and its decide action is disabled.
6. An open decision older than 48 hours shows ESCALATED.
7. Every status chip carries a word, not only a color.
8. Every foreground and background token pair used passes WCAG 2.2 AA; white on Columbia Blue fails the build.
9. The strings "CashPro" and "Bank of America" anywhere in `ui/` fail the build.
10. The assistant panel exposes no approve, release, cancel or entitlement action.
11. FX quotes show rate, spread, fees and total landed cost against the benchmark, or the quote is not shown.
12. Institutional standing payments show DISABLED_UNATTENDED and route to human approval.

## 8. Decisions for Bill

| ID | Decision | Recommendation |
|---|---|---|
| UX1 | Names ATRIUM and PRAETORIUM | Approve |
| UX2 | Columbia palette as tokens above, with the non-affiliation footer | Approve |
| UX3 | Build Phase A now on synthetic fixtures, before PERMUTATIO-1 | Approve: it gives the demo a face early and exposes UI requirements the message layer must meet |
| UX4 | First screen to build | ATRIUM **Today** plus PRAETORIUM **Decisions** |

## 9. Phase A as built (v0.2)

| Item | Where |
|---|---|
| Design tokens, Columbia palette | `ui/tokens.css` |
| ATRIUM Today, signed in as Orvane Industries Group (LMNC) | `ui/atrium.html` |
| PRAETORIUM Decisions | `ui/praetorium.html` |
| Engine snapshot driving both screens | `scripts/export_snapshot.py` writes `ui/data/snapshot.js` |
| Tests 1, 7, 8, 9 and 10 of Section 7, plus snapshot drift | `tests/test_ui.py` |

Tests 2 to 6, 11 and 12 need a browser and live actions; they arrive with Phase B. Every balance, disposition, reason and cut-off on screen comes from the PERMUTATIO-0 engine; user names, decision ages, owners, options and case notes are sample data and are labelled so on screen.
