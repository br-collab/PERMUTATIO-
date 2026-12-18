"""One signed $75,000 Brightwell instruction, with active and revoked agent authority."""

import subprocess
import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from permutatio import signed_payment
from permutatio.errors import PermutatioError
from permutatio.fx_negotiation import negotiate
from permutatio.kya import AgentMandate, Handoff, Identity, Registry
from permutatio.messages.lab import MANDATES, STREET_PARTY, MessageLab, NotReleased

CLIENT = "SIM-CLI-BRIGHTWELL"
AGENT = "SIM-BRIGHTWELL-TREASURY-AGENT"


class SignedPaymentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = str(Path(tmp.name, "bank.sqlite"))
        self.lab = MessageLab.fresh(path=self.db)
        self.addCleanup(self.lab.store.conn.close)
        key = Path(tmp.name, "agent")
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
        public = " ".join(key.with_suffix(".pub").read_text().split()[:2])
        creditor = replace(STREET_PARTY, name="Corbel Packaging", account="SIM-EXT-CORBEL")
        scope = "Commercial / USD-EUR"
        registry = Registry()
        handoff = Handoff(registry, lambda: self.lab.clock.now, scope, "Talvane Bank")
        expires = self.lab.clock.now + timedelta(hours=1)
        treasury = registry.enroll(
            Identity(
                AGENT,
                "Brightwell treasurer",
                CLIENT,
                scope,
                "client treasury",
                "1",
                "quote",
                expires,
                "SIM-operator/Brightwell treasury team",
                "none, rules only",
                "none, rules only",
                "not applicable, rules only",
            ),
            mandate=AgentMandate(frozenset({"quote FX"}), "A1"),
        )
        pricing = registry.enroll(
            Identity(
                "SIM-BANK-FX",
                "FX desk lead",
                "Talvane Bank",
                scope,
                "FX pricing",
                "1",
                "quote",
                expires,
                "SIM-operator/Talvane FX desk",
                "none, rules only",
                "none, rules only",
                "not applicable, rules only",
            ),
            mandate=AgentMandate(frozenset(), "A1"),
        )
        terms = negotiate(
            handoff,
            treasury,
            pricing,
            CLIENT,
            Decimal("75000.00"),
            Decimal("0.9190"),
            Decimal("0.9220"),
            Decimal("0.9210"),
            Decimal("0.9200"),
        )
        self.assertEqual(terms, "SIM-FX-2 DE USD 75000.00 EUR 69075.00 RATE 0.9210 FEE 0")
        self.assertEqual(
            [r["outcome"] for r in handoff.audit], ["assigned", "accepted", "assigned", "accepted"]
        )
        self.msg = self.lab.pain001(CLIENT, "75000.00", "USD", creditor=creditor, remittance=terms)
        signed_payment.grant(
            self.lab, CLIENT, self.msg, AGENT, public, "brightwell.treasurer", "ops.a"
        )
        self.signature = subprocess.run(
            ["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", signed_payment.NAMESPACE],
            input=signed_payment.signing_bytes(AGENT, CLIENT, self.msg),
            capture_output=True,
            check=True,
        ).stdout.decode()

    def approved_payment(self):
        pay = signed_payment.receive_signed(self.lab, CLIENT, self.msg, self.signature)
        self.assertEqual(pay.outcome, "RESERVED")
        self.lab.approve_as_client(pay)
        return pay

    def test_active_sends_once(self):
        pay = self.approved_payment()
        msg = self.lab.send(pay)
        self.assertEqual((msg.amount, msg.creditor.name), (self.msg.amount, "Corbel Packaging"))
        self.assertEqual(msg.remittance, self.msg.remittance)
        self.assertEqual(len(self.lab.release.intents()), 1)
        self.assertEqual(len(self.lab.store.events("MESSAGE_OUT")), 1)

    def test_revoke_after_approval_before_release(self):
        pay = self.approved_payment()
        signed_payment.revoke(self.lab, pay.payment_id, "brightwell.treasurer")
        for lab in (self.lab, MessageLab.open(self.db), self.lab.replay_from_message_log()):
            if lab is not self.lab:
                self.addCleanup(lab.store.conn.close)
            before = lab.postings()
            with self.assertRaises(NotReleased) as exc:
                lab.send(pay)
            self.assertEqual(exc.exception.result.code, "MAND")
            self.assertIn("client agent mandate revoked", exc.exception.result.reason)
            self.assertEqual(lab.release.mandate(MANDATES[CLIENT].mandate_id).status, "ACTIVE")
            self.assertEqual(lab.release.intents(), [])
            self.assertEqual(lab.store.events("MESSAGE_OUT"), [])
            self.assertEqual(lab.sent(), {})
            self.assertEqual(lab.postings(), before)

    def test_invalid_signature_and_changed_instruction_refused_before_intake(self):
        for msg, signature in [
            (replace(self.msg, remittance="SIM-FX-OTHER"), self.signature),
            (self.msg, "invalid"),
            (replace(self.msg, amount=self.msg.amount + 1), self.signature),
        ]:
            with self.assertRaises(PermutatioError):
                signed_payment.receive_signed(self.lab, CLIENT, msg, signature)
        self.assertEqual(self.lab.instructions(), {})
        self.assertEqual(self.lab.release.intents(), [])
        self.assertEqual(self.lab.store.events("MESSAGE_OUT"), [])
