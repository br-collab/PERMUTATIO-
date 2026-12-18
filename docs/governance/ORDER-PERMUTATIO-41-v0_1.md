# ORDER PERMUTATIO-41: bank staff are assigned to clients, v0.1

**Status:** ISSUED and built. Bill's direction, 18 Dec 2026 (05:28 US Eastern): "Go on Tier 3".
**Source:** Charter 8.7 (maker-checker: "a different human, after call-back verification on a number already on file"), ORDERS 24 and 25.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. The gap

A bank person entitled for any principal (`approve_for: ["*"]`) could make the call-back for, or change the numbers on file of, any client. Charter 8.7 says the checker must be a different human. It does not say which humans may act for which client, so this order adds that as an **internal policy choice (category P)**, not a charter requirement.

## 2. What changed

| Item | Detail |
|---|---|
| Register | `data/staff_assignments.json`: client to the bank staff assigned. Loader `StaffAssignments.load()` in `permutatio/release.py` refuses any client with fewer than two people, so a maker and a different checker always exist |
| Enforcement | `verify_beneficiary`, `propose_callback_change` and `approve_callback_change` refuse a bank person not assigned to the client ("not assigned to"), after the existing bank-staff and entitlement checks |
| Left open | `revoke_beneficiary`: revoking only reduces risk, so any bank person may still do it |
| Off switch | `ReleaseEngine.staff_assignments = None` restores the earlier behaviour, as `callback_numbers` does |
| Data | Alice, Bob and Cara are assigned to every client. Henrik Sato (head of transaction banking) is deliberately assigned to none, which gives the tests a bank person who is entitled but not assigned |

## 3. Not done

Assignments are not in the SQL views or the RDF graph, and there is no time limit or rotation on an assignment. Both are small follow-ups. Who may change the register is not modelled: it is data, changed by a reviewed pull request.

## 4. Tests

`tests/order_41/` (10 cases): two people per client and a refusal at load for fewer; every assigned person is registered bank staff; an unassigned person is refused for call-back, proposal and approval; an assigned person succeeds; the proposer still cannot approve (maker-checker kept); revoke stays open; the off switch works.

Confidence: high that the behaviour matches the tests; moderate that the data (who covers whom) is what you want, since it is a synthetic choice.
