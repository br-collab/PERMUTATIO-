from permutatio.messages.lab import MessageLab


def test_f11_replay_preserves_revoked_mandate() -> None:
    lab = MessageLab.fresh()
    mandate_id = "SIM-MND-BRIGHTWELL"
    lab.release.revoke_mandate("head.c", mandate_id)
    live = lab.release.mandate(mandate_id)
    assert live.status == "REVOKED"
    replayed = lab.replay_from_message_log().release.mandate(mandate_id)
    assert replayed == live
