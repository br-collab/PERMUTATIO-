# ORDER PERMUTATIO-19: the mandate is enforced, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Let's continue to take care of the gaps. As those are good long-term goals." (20:40 US Eastern).
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.8 rules 1 and 2 and the Mandate row of the register, Section 8.9 item 1; ORDER PERMUTATIO-17, open gap "the mandate is a hardcoded table".
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## Acronyms

| Short form | Meaning |
|---|---|
| KYA | Know Your Agent, charter Section 8.8 |
| A0 to A4 | The five authority tiers of charter Section 8.9 item 1 (`release.Tier`) |
| CI | Continuous integration, the automated checks run on every pull request |

## 1. Before and after

| Charter item | Before | After |
|---|---|---|
| Register, Mandate: tools and autonomy level | `Identity.mandate` was free text that nothing read | `AgentMandate(tools, autonomy)` is held by the registry and read on every request |
| Rule 1: no mandate, no action | The route table decided alone | A task must also be in the sender's tools, else BLOCK with a notice to the principal. An empty mandate blocks everything |
| Rule 2: an agent cannot widen a mandate, mandate changes are maker-checker by humans | No way to change a mandate, so nothing to test | `Registry.change_mandate(maker=, checker=)`: two different people, neither a registered agent, never for a revoked agent. Every change is kept with both names and the old and new mandate |
| Section 8.9 item 1: A4 not used in v0.1 | Not represented | `AUTONOMY_LEVELS` is A0 to A3. A test ties it to `release.Tier` |
| Evidence | The audit named the agent | Each audit record carries the tools and autonomy in force at that moment |

`enroll` now requires a mandate, so an agent cannot exist without a statement of what it may do.

## 2. A name collision found and avoided

`release.Mandate` already exists and means a client's signed standing payment instruction, which is a different thing. The order 16 drift test refused the first version of this change, because the new class made `Mandate` a homonym with no declaration. The class is named `AgentMandate` instead, and no homonym was added.

## 3. Limits

1. **The route table still exists.** It says which role may ask which role, by principal. The mandate adds what each agent may ask for. Moving the routes into the register is a separate increment.
2. **Limits are not modelled.** The charter lists limits in the internal Mandate row and gives no numbers. They are yours to set, and I invented none.
3. **Maker-checker names are strings.** The registry checks that they are two different non-agent names. It does not check that they are the people entitled to approve. The release engine has an entitled-checker rule in `release.Directory`, and joining the two is the same open question as whether the registries should be one.
4. **The demo mandates are fixtures** (`MANDATES` in `orchestration_demo.py`), not policy.

## 4. Tests

`tests/order_19/test_kya_mandate.py`, written first and failing on import against the old code. It covers the autonomy ceiling tied to the charter tiers, a task outside the mandate being BLOCK on a valid route, an empty mandate, the maker-checker rules (same person, agent as maker, agent as checker, blank names, revoked agent), the change history, and the mandate recorded in the audit. Every earlier test was updated to enroll with a mandate.
