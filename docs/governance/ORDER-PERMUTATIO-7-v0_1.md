# ORDER PERMUTATIO-7: one release path, and the registers behind the screens, v0.1

**Status:** ISSUED and built. Bill's direction, 2 Dec 2026 at 16:10 US Eastern: "Build the thin parts and route message-lab payments and sweeps through the release engine."
**Source:** charter PERMUTATIO-POL-001 v0.12, section 8 (agent boundary), rules B1, B3, B5, B6, B7, B22; the external controls review CTRL-1 (whose central finding was that separately supplied descriptions of a transaction were trusted to agree); review UX-1.
**Builder:** Claude. **Merges:** automated once CI is green.

## Acronyms

| Short form | Meaning |
|---|---|
| UETR | Unique End-to-end Transaction Reference |
| MMF | Money market fund |
| LMNC | Large multinational corporate |
| CBPR+ | Cross-border payments and reporting (Swift's ISO 20022 usage guidelines) |

## 1. What is built

### One release path

| ID | Requirement | Where | Acceptance tests (`tests/order_7/test_one_release_path.py`) |
|---|---|---|---|
| R1 | **No message-lab payment leaves without a committed release intent** for its exact staged order. `send` asks the release engine; a HOLD or BLOCK raises `NotReleased` and nothing is sent. `_apply_send` rechecks the intent under the write lock. | `messages/lab.py` | R1, R8 |
| R2 | **The intake agent stages; it never authorizes.** A reserved instruction is staged by `agent.intake` (A2) with provenance (the SHA-256 of the instruction). | `MessageLab._stage` | R2 |
| R3 | **A checker must be entitled for the principal.** The people register lists who may approve for whom; a person with no entry approves for nobody (fail closed). | `release.Directory.entitled`, `data/people.json` | R3 |
| R4 | **Above the mandate's threshold, a second channel is required**, and a confirmation added after the first approval counts. | `release.py` (approval key includes the second channel) | R4 |
| R5 | **The emergency halt stops every send**, including a payment committed before the halt came on. Only a person sets or lifts it. | `MessageLab.send`, `release.halt` | R5 |
| R6 | **Every party is screened by the screening service** against a fictional list (identifier, or normalized name). A hit holds the order for a person. | `permutatio/screening.py`, `data/watchlist.json` | R6, R12 |
| R7 | **Each client has a mandate**; a revoked mandate blocks the send. A missing mandate is a recorded BLOCK, not an exception. | `MANDATES`, `release.release` | R7 |
| R8 | **Authorizations survive a restart and replay carries the same intents.** | `MessageLab.open`, `replay_from_message_log` | R9, R11 |
| R9 | **Sweeps release under a standing instruction.** The signed two-person agreement becomes a standing instruction bound to its principal, accounts, eligible funds and maximum; a person sets the sweep mandate. Each leg is staged by `agent.sweep`, screened and released inside the same transaction as its postings: every leg or none. A book with no release engine executes nothing. | `sweeps.SweepBook.register`, `execute` | S1 to S7 |
| R10 | **A committed release is a fact.** A retry of the same order returns it before any gate runs again, so a retry cannot be refused by gates its own release changed (cash moved, daily total used). | `release.release` | S6 |

### The registers behind the screens

| ID | Requirement | Where | Acceptance tests (`tests/order_7/test_registers.py`) |
|---|---|---|---|
| G1 | **One people register.** Every login resolves to one person; agents and screeners are listed with their tiers. The lab, sweeps, release engine and screens all read it. | `data/people.json`, `Directory.load` | G7 |
| G2 | **Decision register.** A decision record names who raised it, who owns it, when, the evidence, options and any recommendation with its author. Status is computed: FROZEN on an unverified source, DECIDED once recorded, ESCALATED after 48 hours (policy) or at half the time to cut-off (payment), otherwise OPEN. | `permutatio/decisions.py` | G1 to G3, G6 |
| G3 | **An agent recommends but never decides**; only the owner or senior management records a decision. | `DecisionRegister.decide` | G4, G5 |
| G4 | **Dictionary.** Every status word and message type the screens use is defined, acronyms spelled out. Operator-only terms stay out of the client file. | `data/dictionary.json` | G8, G9 |
| G5 | **Readiness gaps have owners from the register**, and the unsourced windows are read from the clock at export. | `data/readiness.json` | G11 |
| G6 | **Screens.** PRAETORIUM: decision queue and escalated decision from the register, a release engine panel, readiness owners, a Dictionary page. ATRIUM: the signed-in person, eligibility computed from entitlements and who entered each payment, Cases, Search and Admin pages. No "(sample" text and no dead tabs remain. | `ui/`, `scripts/export_snapshot.py` | G10, G12 |

## 2. Decisions taken in the build (overturn here if wrong)

| ID | Decision | Why |
|---|---|---|
| P7-1 | **A lab payment needs a person's approval every time, even under the mandate.** The client's own authorizer is the checker; the intake agent is the maker. | Matches the client portal's maker and checker. Straight-through release within a mandate without a checker is a policy choice for the owner, not a default. |
| P7-2 | **A standing instruction needs at least one signer entitled for the principal.** The bank's signer agrees the service; the client's signer authorizes the money. | Requiring both to be entitled for the client's money would give the bank's coverage banker payment authority it should not have. |
| P7-3 | **The sweep mandate's daily limit is twice the per-fund maximum times the number of eligible funds.** | A placeholder that allows an invest and a redeem per fund per day. Owner decision. |
| P7-4 | **Screening is exact match only, and a hit is a HOLD.** | Honest about what is built. Fuzzy matching and a person's disposition of hits are later work (README, readiness register). |
| P7-5 | **Scenario inputs are labelled as inputs, not as sample data.** Who entered an instruction and when, and the options written on a decision, are inputs recorded with their author. Everything derived from them is computed. | The distinction a reviewer needs: what a person or agent said, against what the engine decided. |
| P7-6 | **The release panel runs the message lab's own clients**, separately from the reservation scenario. | The lab models one entity (TB-NA, USD). One engine run for every screen waits for multi-entity messages. Stated on the page and in the README. |

## 3. Not built (carried forward)

- Fuzzy and alias screening, and a person's disposition of each hit.
- The buttons on both screens still record nothing (Phase B).
- One engine run for the reservation scenario and the release panel.
- Sweep execution on the message lab's clock and calendar (sweeps use their own clock today).
