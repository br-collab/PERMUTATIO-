# Review brief: PERMUTATIO screens (UX), v0.1

**SIMULATOR, NO REAL MONEY, NOT A BANK.** Every bank, client, account and identifier is fictional.

**Prepared:** 2 Dec 2026, for an independent reviewer (another AI model or a person) who has not seen the project.
**What you receive:** six full-page screenshots (ATRIUM and PRAETORIUM, each at laptop width, phone width and laptop width in dark mode) and this brief. If you have repository access, the pages are `ui/atrium.html` and `ui/praetorium.html` and open directly in a browser.

## 1. What PERMUTATIO is

A payments, liquidity and correspondent banking simulator built as independent work alongside an M.S. in Technology Management. One fictional banking group (Talvane) serves retail, commercial, large multinational corporate (LMNC) and institutional clients. The design position is **control by design**: the controls are code and are tested as code; agents may do the work, but a deterministic engine executes and named humans hold authority. The second position is **trust through honesty when things go wrong**: when the bank does not know what happened to a payment, it says so, says where the payment stopped, and refuses actions that could pay twice.

## 2. The two screens

| Screen | Who uses it | Job to be done |
|---|---|---|
| **ATRIUM** (client portal) | A group treasury approver at Orvane Industries, a fictional large multinational with entities in the US, Germany and the UK | See what needs me today, before which cut-off; know what is available to spend (settled cash only); approve, release, or understand why something is held; ask the assistant why |
| **PRAETORIUM** (bank operating picture) | Talvane's head of payments and the operations and risk leads | See the decisions waiting on people and how long they have; liquidity committed against the cap; client group limits; exceptions; silent payments and where each one stopped; what the picture cannot see |

Both read a snapshot produced by the real engine (`ui/data/snapshot.js` for the bank, `ui/data/client-orvane.js` for the client, which holds only that client's records). Numbers on screen are computed by the engine, not typed into the page; a test enforces this.

## 3. State of the build (so you review the right thing)

* **Built, on engine data:** balances by position state, dispositions and their reasons, routes and cut-offs, group limits, liquidity against the cap, the silent-payment panel in PRAETORIUM (hops through a USD clearer and Fedwire, the Fed's reference, the owner and next step, the client's wording).
* **Mock-up only (Phase A):** buttons record nothing; navigation links other than the current page go nowhere; user names, decision ages, case notes and the escalated decision's options and recommendation are sample text and are labelled as such in the footers.
* **Already tested:** contrast meets WCAG (Web Content Accessibility Guidelines) 2.2 AA for text and 3:1 for status marks in both themes; colours come only from tokens (Columbia University's published palette, used as a nod, with a non-affiliation statement); no horizontal scroll at 390 pixels; the simulator marker and non-affiliation statement on every page; the assistant panel offers no approve, release or cancel action.
* **Not yet tested:** keyboard-only use, screen readers, real users. No usability study has been run.

## 4. Known issues (do not spend findings on these; do tell us if you think we have them wrong)

1. ATRIUM's "Outcome unknown" payment (Kestrel Marine Components, USD 15m) does not yet say *where* it stopped. PRAETORIUM does this for two lab payments; ATRIUM will get the client wording in Phase B.
2. The USD payment shows disposition **PASS** next to status **INDETERMINATE**. Both are true (it was reserved within authority, then went silent), but the pairing may read as a contradiction.
3. Fed references shown in PRAETORIUM are synthetic (`SIM-IMAD-...`) until the real layout is confirmed.
4. Dead navigation links and buttons, as above.

## 5. What we want from you

Review as a senior product designer who has worked on corporate treasury portals and bank operations consoles. Be specific and blunt. We prefer five findings that would change a decision over thirty cosmetic ones.

Answer these first:

1. **Five-second test, ATRIUM:** after five seconds, what does a treasurer believe they must do, and by when? Is that the right belief?
2. **Available versus held:** is it unmistakable that only settled cash can be spent, and that reserved, tokenized-in-transfer and fund-redemption-pending amounts cannot? Where could a treasurer overspend because of the screen?
3. **Unknown outcomes:** when a payment's outcome is unknown, does the client screen produce the right behaviour (do not resend, wait for the case) without causing panic? Compare with the client wording in PRAETORIUM's silent-payment panel.
4. **Authority boundaries:** is it clear what the assistant can and cannot do, and that a person who entered a payment cannot approve it?
5. **PRAETORIUM in two minutes:** can a head of payments, opening this at 09:00, name the one decision to make first and the one risk to watch? What is in the way?
6. **Silent-payment panel:** does the hop ladder (Talvane, USD clearer, Fedwire, beneficiary's bank) make the "which side of the Fed" distinction obvious to someone who is not a payments specialist?
7. **Honesty under failure:** where does either screen overstate certainty, hide a gap, or use language a regulator or auditor would challenge?
8. **Phone:** what breaks or becomes unusable at phone width?

Then anything else that matters.

## 6. Format for findings

One row per finding:

| ID | Screen and area | Severity (blocker, major, minor) | What you observed (cite the screenshot and the text on screen) | Why it matters to the user | Recommendation | Confidence (high, moderate, low) |

Separate what you saw from what you infer. If a finding depends on how a real bank or regulator behaves, say so and say how sure you are. Do not invent regulatory requirements.

## 7. Out of scope

Visual taste that does not affect a decision; the choice of palette (fixed by the owner); features not yet built (Phase B: cases, search, live actions); the engine's logic, except where the screen misrepresents it.
