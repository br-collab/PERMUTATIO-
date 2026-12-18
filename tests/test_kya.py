import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from permutatio.kya import Credential, Refused
from permutatio.orchestration_demo import Case, Desk, Evidence, investigate


class KyaTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2027, 1, 1, tzinfo=UTC)
        self.desk = Desk("commercial", lambda: self.now)
        self.control = self.desk.control
        self.case = Case("SIM-1", "commercial", Evidence.FED_ACCEPTANCE_CONFIRMED)
        self.sender = self.desk.workers["reconciliation"]
        self.worker = self.desk.workers["investigations"]

    def assign(self):
        return self.control.assign(self.case, self.sender, self.worker, "investigate")

    def test_revoke_mid_case(self):
        task = self.assign()
        self.desk.registry.disable(self.worker.instance, by="payments operations lead")
        recommendation = investigate(self.case)
        with self.assertRaisesRegex(Refused, "^HOLD$"):
            self.control.complete(task, self.worker, recommendation)
        before, after = self.control.audit
        self.assertEqual(before["recipient"]["status"], "active")
        self.assertEqual(after["recipient"]["status"], "revoked")
        self.assertEqual(after["outcome"], "held")
        self.assertEqual(after["submitted_result"], recommendation)
        self.assertEqual(after["fallback_owner"], "payments operations lead")
        self.assertEqual(before["evidence_digest"], after["evidence_digest"])
        self.assertNotIn(self.worker.token, repr(self.control.audit))

    def test_sender_suspension(self):
        task = self.assign()
        self.desk.registry.disable(self.sender.instance, "suspended", by="reconciliation lead")
        with self.assertRaises(Refused):
            self.control.complete(task, self.worker, "trace")
        with self.assertRaises(Refused):
            self.assign()

    def test_exact_expiry(self):
        task = self.assign()
        self.now += timedelta(hours=1)
        with self.assertRaises(Refused):
            self.control.complete(task, self.worker, "trace")
        with self.assertRaises(Refused):
            self.assign()

    def test_replacement_cannot_finish_or_consume_assignment(self):
        old = self.desk.registry.authenticate(self.worker)
        new = self.desk.registry.enroll(
            replace(old, instance="replacement", version="2"),
            mandate=self.desk.registry.mandate_of(old.instance),
        )
        task = self.assign()
        for wrong in [new, Credential("unknown", "fake"), Credential(old.instance, "fake")]:
            with self.assertRaises(Refused):
                self.control.complete(task, wrong, "trace")
        self.control.complete(task, self.worker, "trace")
        with self.assertRaises(Refused):
            self.control.complete(task, self.worker, "again")

    def test_scope_principal_and_task(self):
        client = self.desk.workers["client treasury"]
        for case, sender, recipient, task in [
            (replace(self.case, client="other"), client, self.sender, "observe"),
            (replace(self.case, scope="institutional"), self.sender, self.worker, "investigate"),
            (self.case, client, self.worker, "investigate"),
            (self.case, self.sender, self.worker, "release"),
        ]:
            with self.assertRaises(Refused):
                self.control.assign(case, sender, recipient, task)
        self.assertTrue(all(row["outcome"] == "blocked" for row in self.control.audit))
        self.assertEqual(len(self.control.notices), 4)
