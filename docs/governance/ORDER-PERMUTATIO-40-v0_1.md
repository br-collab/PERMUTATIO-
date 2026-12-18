# ORDER PERMUTATIO-40: control plane decisions have rule and reason ids, v0.1

**Status:** ISSUED and built. Bill's direction, 18 Dec 2026 (05:28 US Eastern): "Go on Tier 3".
**Source:** ORDER PERMUTATIO-31 and 34 (the release engine's rule and reason registers), 36 (KYA events), charter 8.8 and 8.9 as cited in `kya.py` and ORDERS 17 to 20.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. The gap

A release decision says why it was made: a rule code (ORDER 31) and a registered reason (ORDER 34). A control plane decision (assign a task, accept a result, refuse) said only "assigned", "held" or "blocked". Nothing recorded which rule applied, and the decisions were not in the rule register or the RDF graph.

## 2. What changed

| Item | What now holds |
|---|---|
| Six rules, family `kya` | KYAM (mandate, 8.8 rule 1, BLOCK), KYAS (signature, 8.8 rule 4, HOLD), KYAA (agent not active, 8.8 and 8.6, HOLD), KYAV (source check, 8.9 item 3, HOLD), KYAT (wrong, unknown or closed task, 8.8 rule 5, HOLD), KYAP (assigned or accepted, PASS). Release rules keep family `release`. |
| Eleven reasons | KYAM-01 to 03 (scope, route, tool), KYAS-01 and 02 (request, result), KYAA-01 and 02, KYAV-01, KYAT-01, KYAP-01 and 02. |
| `Handoff` | The mandate check is split into three named checks so the reason says which one failed. Every audit row and every refusal event carries `rule_code` and `reason_id`. The order of precedence is unchanged. |
| The agent | Still told only "HOLD" (charter 8.9). The reason goes to the record for people. |
| Query layer | `v_agent_handoffs` and `v_agent_refusals` gain the two columns. New view `v_agent_handoffs_with_reasons`. New examples `agent-decisions` and the defect finder `agent-decisions-without-reason`. The `rules` table gains `family`. |
| RDF graph | Every rule has `perm:family`. New SPARQL example `kya-rules` (twelve in all). The KYA reasons are in the graph through the existing reason export. |

## 3. Where the rule text comes from

**Correction (18 Dec 2026, same day).** This section first said the charter text was not in the repository, and the six statements were written from the code. That was wrong. The charter is `docs/governance/PERMUTATIO-POL-001-v0_12.md`, and an early search of mine was cut short and missed it. The statements were corrected the same day to the charter's own sentences:

| Rule | Charter source | Statement |
|---|---|---|
| KYAM | 8.8 rule 1 | The charter's sentences, word for word |
| KYAS | 8.8 rule 4 | The charter's sentences, word for word |
| KYAA | 8.8 introduction, with the Mandate (expiry) and Revocation rows | The charter's sentence, word for word |
| KYAV | 8.9 item 3 | The charter's sentence, word for word |
| KYAT | 8.8 rule 5 | The charter's sentences, word for word |
| KYAP | 8.8 rules 1, 4 and 5 (the rules it passes) | The charter states the refusals, not the pass, so this sentence is written from `kya.py` |

A test now requires each statement (except KYAP) to appear in the charter text, whitespace aside, so a statement cannot drift from the charter. The eleven reasons describe what the code does and are written from `kya.py`. Where the code goes beyond the charter (a *suspended* agent, which the charter does not name, and the signature check applied to keyed internal agents, which ORDER 18 added), the reason says what the code does and the rule quotes the nearest charter sentence. Confidence: high that the quotes are exact (checked by the test), moderate that each is the right charter sentence for its rule.

## 4. Tests

`tests/order_40/` (29 cases). Every KYA reason id appearing in `kya.py` is registered, and every registered one appears in `kya.py` (parsed, both ways). Each decision path is driven and its recorded reason checked: assigned, three mandate blocks, an unsigned request, a suspended agent, an accepted result, a failed source check, a suspended worker at completion (status wins over the source check), an unsigned result, a wrong agent and a closed task. The seal still verifies. The agent still gets "HOLD". No key or token reaches an event. The views, the defect finder, the graph.

Two older tests that tied the whole register to `release.py` were scoped to the release family. The KYA family is tied to `kya.py` by the new test.

## 5. Not done, said plainly

- A failed login (unknown instance or bad token) raises "HOLD" before any agent is known, and records nothing. There is no instance to attach a refusal to. It is the one control plane refusal without a reason id.
- A KYA reason cannot yet be quoted by the model-call check (ORDER 38). That check reads release decisions only.
- The demo day shows decisions for only some reasons (assigned, accepted, an out of scope request). The others are driven by tests.
- The D22 alert threshold is still unset, so alerts still fire only when a desk is built with a threshold.
