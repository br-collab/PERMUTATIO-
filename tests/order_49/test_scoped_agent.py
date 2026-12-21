"""ORDER PERMUTATIO-49: the client signs its agent's scope (AuTHENA Bind, Specify, Enforce,
Verify, simulator form). Each must-fail test is paired with the valid case.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

from datetime import timedelta

from scope49_fixture import CLIENT, OFFICER, SIGNER, ScopeCase, keypair, sign

from permutatio import scoped_agent as S
from permutatio.errors import PermutatioError
from permutatio.messages.lab import MessageLab, NotReleased


class Bind(ScopeCase):
    def test_s1_bank_staff_cannot_sign_a_client_scope(self) -> None:
        proof = sign(self.other_key, S.signing_bytes("bind", CLIENT, "P-ALICE", self.other_pub))
        with self.assertRaisesRegex(S.ScopeRefused, "client's own people"):
            S.bind_key(self.lab, CLIENT, OFFICER, self.other_pub, proof, OFFICER)

    def test_s2_a_key_needs_proof_of_possession_and_a_bank_officer(self) -> None:
        lab = MessageLab.fresh()
        self.addCleanup(lab.store.conn.close)
        good = sign(
            self.user_key, S.signing_bytes("bind", CLIENT, "P-CLIENT-TREASURER", self.user_pub)
        )
        wrong = sign(
            self.other_key, S.signing_bytes("bind", CLIENT, "P-CLIENT-TREASURER", self.user_pub)
        )
        with self.assertRaises(S.ScopeRefused):
            S.bind_key(lab, CLIENT, SIGNER, self.user_pub, wrong, OFFICER)
        with self.assertRaises(S.ScopeRefused):
            S.bind_key(lab, CLIENT, SIGNER, self.user_pub, good, "brightwell.ap")
        S.bind_key(lab, CLIENT, SIGNER, self.user_pub, good, OFFICER)
        with self.assertRaises(S.ScopeRefused):
            S.bind_key(lab, CLIENT, SIGNER, self.user_pub, good, OFFICER)


class Specify(ScopeCase):
    def test_s3_identity_scope_needs_the_clients_own_signature(self) -> None:
        scope = dict(self.identity, id="SIM-SCOPE-ID-2")
        with self.assertRaises(S.ScopeRefused):
            S.issue_identity(
                self.lab, CLIENT, SIGNER, scope, self.sign_scope(scope, self.agent_key)
            )
        S.issue_identity(self.lab, CLIENT, SIGNER, scope, self.sign_scope(scope))

    def test_s4_a_task_inside_the_ceiling_is_issued_once(self) -> None:
        task = self.task_scope(id="SIM-SCOPE-TASK-2")
        S.issue_task(self.lab, CLIENT, SIGNER, task, self.sign_scope(task))
        with self.assertRaises(S.ScopeRefused):
            S.issue_task(self.lab, CLIENT, SIGNER, task, self.sign_scope(task))


class Enforce(ScopeCase):
    def test_s5_a_payment_inside_both_scopes_is_taken_in_and_released(self) -> None:
        msg = self.payment()
        pay = S.receive_scoped(self.lab, CLIENT, msg, "SIM-SCOPE-TASK-1", self.agent_sign(msg))
        self.assertEqual(pay.outcome, "RESERVED")
        self.lab.approve_as_client(pay)
        out = self.lab.send(pay)
        self.assertEqual(out.amount, msg.amount)
        ev = self.lab.store.events("SCOPE_ACTION_ACCEPTED")[0].payload
        self.assertEqual(ev["identity_digest"], S.digest(self.identity))
        self.assertEqual(ev["task_digest"], S.digest(self.task))

    def test_s6_cumulative_limit_is_kept_by_the_bank(self) -> None:
        for _ in range(3):
            msg = self.payment("45000.00")
            S.receive_scoped(self.lab, CLIENT, msg, "SIM-SCOPE-TASK-1", self.agent_sign(msg))
        msg = self.payment("20000.00")
        with self.assertRaises(S.ScopeRefused) as exc:
            S.receive_scoped(self.lab, CLIENT, msg, "SIM-SCOPE-TASK-1", self.agent_sign(msg))
        self.assertIn("cumulative", str(exc.exception))
        self.assertEqual(len(self.lab.store.events("SCOPE_ACTION_ACCEPTED")), 3)

    def test_s7_consequential_payment_needs_a_single_use_approval(self) -> None:
        msg = self.payment("70000.00")
        with self.assertRaises(S.ScopeRefused):
            S.receive_scoped(self.lab, CLIENT, msg, "SIM-SCOPE-TASK-1", self.agent_sign(msg))
        approval = self.approve(msg)
        pay = S.receive_scoped(
            self.lab, CLIENT, msg, "SIM-SCOPE-TASK-1", self.agent_sign(msg), approval
        )
        self.assertEqual(pay.outcome, "RESERVED")
        again = self.payment("70000.00")
        with self.assertRaises(S.ScopeRefused):
            S.receive_scoped(
                self.lab, CLIENT, again, "SIM-SCOPE-TASK-1", self.agent_sign(again), approval
            )

    def test_s8_expired_scope_is_refused(self) -> None:
        msg = self.payment()
        self.lab.clock.advance_to(self.lab.clock.now + timedelta(days=8))
        with self.assertRaises(S.ScopeRefused):
            S.receive_scoped(self.lab, CLIENT, msg, "SIM-SCOPE-TASK-1", self.agent_sign(msg))
        self.nothing_taken_in()


class Verify(ScopeCase):
    def test_s9_revoking_the_identity_after_acceptance_blocks_release(self) -> None:
        msg = self.payment()
        pay = S.receive_scoped(self.lab, CLIENT, msg, "SIM-SCOPE-TASK-1", self.agent_sign(msg))
        self.lab.approve_as_client(pay)
        S.revoke(
            self.lab,
            CLIENT,
            SIGNER,
            "identity",
            self.identity["id"],
            sign(self.user_key, S.signing_bytes("revoke", "identity", self.identity["id"])),
        )
        for lab in (self.lab, MessageLab.open(self.db)):
            if lab is not self.lab:
                self.addCleanup(lab.store.conn.close)
            with self.assertRaises(NotReleased) as exc:
                lab.send(pay)
            self.assertIn("client scope revoked", exc.exception.result.reason)
            self.assertEqual(lab.store.events("MESSAGE_OUT"), [])

    def test_s10_revocation_must_be_signed_by_the_client(self) -> None:
        with self.assertRaises(S.ScopeRefused):
            S.revoke(
                self.lab,
                CLIENT,
                SIGNER,
                "task",
                "SIM-SCOPE-TASK-1",
                sign(self.agent_key, S.signing_bytes("revoke", "task", "SIM-SCOPE-TASK-1")),
            )
        self.assertFalse(S.revoked(self.lab.store, self.identity["id"], "SIM-SCOPE-TASK-1"))

    def test_s11_revoking_the_identity_revokes_its_tasks(self) -> None:
        S.revoke(
            self.lab,
            CLIENT,
            SIGNER,
            "identity",
            self.identity["id"],
            sign(self.user_key, S.signing_bytes("revoke", "identity", self.identity["id"])),
        )
        self.assertTrue(S.revoked(self.lab.store, self.identity["id"], "SIM-SCOPE-TASK-1"))
        task = self.task_scope(id="SIM-SCOPE-TASK-9")
        with self.assertRaises(PermutatioError):
            S.issue_task(self.lab, CLIENT, SIGNER, task, self.sign_scope(task))

    def test_s12_unscoped_payments_are_untouched(self) -> None:
        pay = self.lab.instruct_and_reserve(CLIENT, "1000.00", "USD")
        self.lab.approve_as_client(pay)
        self.lab.send(pay)
        self.assertEqual(len(self.lab.store.events("MESSAGE_OUT")), 1)


def test_s13_keypair_helper_makes_distinct_keys(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert keypair(str(tmp_path), "a")[1] != keypair(str(tmp_path), "b")[1]


class Gaps(ScopeCase):
    def test_s14_the_identity_ceiling_counts_across_tasks(self) -> None:
        second = self.task_scope(id="SIM-SCOPE-TASK-2")
        S.issue_task(self.lab, CLIENT, SIGNER, second, self.sign_scope(second))
        for task_id in ("SIM-SCOPE-TASK-1", "SIM-SCOPE-TASK-1", "SIM-SCOPE-TASK-1"):
            msg = self.payment("45000.00")
            S.receive_scoped(self.lab, CLIENT, msg, task_id, self.agent_sign(msg, task_id))
        for task_id in ("SIM-SCOPE-TASK-2", "SIM-SCOPE-TASK-2"):
            msg = self.payment("45000.00")
            S.receive_scoped(self.lab, CLIENT, msg, task_id, self.agent_sign(msg, task_id))
        msg = self.payment("45000.00")
        with self.assertRaisesRegex(S.ScopeRefused, "identity scope's cumulative"):
            S.receive_scoped(
                self.lab, CLIENT, msg, "SIM-SCOPE-TASK-2", self.agent_sign(msg, "SIM-SCOPE-TASK-2")
            )

    def test_s15_an_identity_scope_is_not_usable_before_it_starts(self) -> None:
        scope = dict(
            self.identity,
            id="SIM-SCOPE-ID-3",
            valid_from=(self.lab.clock.now + timedelta(days=1)).isoformat(),
        )
        S.issue_identity(self.lab, CLIENT, SIGNER, scope, self.sign_scope(scope))
        task = self.task_scope(
            id="SIM-SCOPE-TASK-3", identity_id="SIM-SCOPE-ID-3", identity_digest=S.digest(scope)
        )
        S.issue_task(self.lab, CLIENT, SIGNER, task, self.sign_scope(task))
        msg = self.payment()
        with self.assertRaisesRegex(S.ScopeRefused, "not yet valid"):
            S.receive_scoped(
                self.lab, CLIENT, msg, "SIM-SCOPE-TASK-3", self.agent_sign(msg, "SIM-SCOPE-TASK-3")
            )

    def test_s16_the_debtor_must_be_the_client(self) -> None:
        from dataclasses import replace

        msg = self.payment()
        msg = replace(msg, debtor=replace(msg.debtor, account="SIM-DDA-ANA-USD"))
        with self.assertRaisesRegex(S.ScopeRefused, "debtor"):
            S.receive_scoped(self.lab, CLIENT, msg, "SIM-SCOPE-TASK-1", self.agent_sign(msg))

    def test_s17_a_task_must_carry_the_clients_signature(self) -> None:
        task = self.task_scope(id="SIM-SCOPE-TASK-4")
        with self.assertRaisesRegex(S.ScopeRefused, "signature"):
            S.issue_task(self.lab, CLIENT, SIGNER, task, self.sign_scope(task, self.agent_key))

    def test_s18_release_refuses_an_order_that_differs_from_the_accepted_one(self) -> None:
        msg = self.payment()
        pay = S.receive_scoped(self.lab, CLIENT, msg, "SIM-SCOPE-TASK-1", self.agent_sign(msg))
        order_id = self.lab.store.events("SCOPE_ACTION_ACCEPTED")[0].payload["order_id"]
        self.assertIsNone(
            S.refusal(
                self.lab.store,
                order_id,
                self.lab.store.events("SCOPE_ACTION_ACCEPTED")[0].payload["order_digest"],
            )
        )
        self.assertIn("differs", S.refusal(self.lab.store, order_id, "0" * 64) or "")
        self.assertEqual(pay.outcome, "RESERVED")
