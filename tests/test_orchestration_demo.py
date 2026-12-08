import contextlib
import io
import json
import sys
import unittest
from unittest.mock import patch

from permutatio.orchestration_demo import Case, Desk, Evidence, main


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

    def test_exported_records_identify_simulator(self):
        for args, batches in [([], len(Evidence)), (["--kya-audit"], 1)]:
            with self.subTest(args=args):
                output = io.StringIO()
                with patch.object(sys, "argv", ["demo", *args]), contextlib.redirect_stdout(output):
                    main()
                remaining = output.getvalue().strip()
                for _ in range(batches):
                    records, end = json.JSONDecoder().raw_decode(remaining)
                    self.assertIsInstance(records, list)
                    self.assertTrue(records)
                    for record in records:
                        self.assertEqual(record["policy"], "POL-001 v0.12 section 8.8 rule 5")
                        self.assertEqual(
                            record.get("simulator_marker"), "SIMULATOR, NO REAL MONEY, NOT A BANK."
                        )
                    remaining = remaining[end:].lstrip()
                self.assertEqual(remaining, "")
