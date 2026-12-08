import unittest

from permutatio.orchestration_demo import Case, Desk, Evidence


class OrchestrationTests(unittest.TestCase):
    def test_handoffs(self):
        outcomes = {
            Evidence.CLEARER_RECEIPT_MISSING: "request written evidence from clearer",
            Evidence.FED_ACCEPTANCE_CONFIRMED: "request trace from beneficiary bank",
            Evidence.CONFLICTING: "escalate conflicting evidence to payments operations",
        }
        for evidence, recommendation in outcomes.items():
            with self.subTest(evidence=evidence):
                desk = Desk("commercial")
                case = Case("SIM-1", desk.scope, evidence)
                events = desk.run(case)
                self.assertEqual(
                    [event.agent for event in events],
                    [
                        "orchestrator",
                        "reconciliation",
                        "orchestrator",
                        "investigations",
                        "orchestrator",
                    ],
                )
                self.assertEqual(events[3].action, recommendation)
                self.assertEqual(events[-1].action, "assign case to human payments operations")
                self.assertEqual(desk.run(case), events)

    def test_case_scope_and_reuse(self):
        desk = Desk("commercial")
        case = Case("SIM-1", desk.scope, Evidence.CLEARER_RECEIPT_MISSING)
        desk.run(case)
        with self.assertRaises(ValueError):
            desk.run(Case(case.reference, "institutional", case.evidence))
        with self.assertRaises(ValueError):
            desk.run(Case(case.reference, desk.scope, Evidence.CONFLICTING))
