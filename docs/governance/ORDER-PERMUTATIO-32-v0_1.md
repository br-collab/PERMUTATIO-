# ORDER PERMUTATIO-32: the FX quote is checked against its source, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Approved next steps" (22:15 US Eastern), covering the recommendation to validate the FX negotiation next.
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.9 (unvalidated handoffs: zero, any one is an incident; trajectory trace item 3); ORDER PERMUTATIO-20 (KYA, Know Your Agent, result checks).
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. The gap

`fx_negotiation.negotiate` built a quote and handed it back to the control layer with no check. ORDER 20 counts such a handoff as unvalidated, and the charter allows none.

## 2. The change

`check_terms(terms, reference, amount, bank_ceiling)` is a host side check. It parses the quote text strictly (the whole text must match, so an added instruction or trailing text fails) and recomputes it. It accepts only if the reference and the amount are the ones requested, the euros equal the amount times the rate to the cent, the rate is positive and not above the bank's ceiling, and the fee is zero. Text it cannot read is refused. `negotiate` passes it as `source_check` on every completion, so a bad quote raises `Refused` and the audit records the hold.

The quote text and the audit outcomes of the existing signed payment test are unchanged.

## 3. Tests

`tests/order_32/` (15 cases): the negotiation leaves zero unvalidated handoffs; genuine terms pass; eleven wrong or malformed terms fail; a non-numeric rate fails closed; a result that fails the check is refused by the host.

## 4. Not done

The check proves the quote is internally correct and within the ceiling. It does not prove the rate is a fair market rate, and the client floor is still applied only by the negotiation loop.
