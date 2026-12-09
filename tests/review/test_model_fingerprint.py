"""A change in governed calculations invalidates approvals for dependent models."""

from pathlib import Path

import pytest

from permutatio import daily, forecast, intraday


@pytest.mark.parametrize(
    "module,affected",
    [
        ("forecast.py", (True, True, True)),
        ("daily.py", (False, True, True)),
        ("intraday.py", (False, False, True)),
        ("fx_forecast.py", (True, False, False)),
    ],
)
def test_fingerprints_follow_implementation(monkeypatch, module, affected):
    digests = (forecast.model_digest, daily.daily_digest, intraday.intraday_digest)
    original = [digest() for digest in digests]
    read = Path.read_text

    def changed(path, *args, **kwargs):
        source = read(path, *args, **kwargs)
        if path.name == module:
            return source + "\nCALCULATION_REVISION = 2\n"
        return source

    monkeypatch.setattr(Path, "read_text", changed)
    assert (
        tuple(digest() != before for digest, before in zip(digests, original, strict=True))
        == affected
    )


def test_a_signature_binds_the_version_as_well_as_the_fingerprint():
    """A new version number is a new approval, even if the fingerprint did not move."""
    from dataclasses import replace
    from datetime import UTC, datetime

    from permutatio.decisions import DecisionRegister
    from permutatio.ledger import EventStore
    from permutatio.model_risk import ModelRecord, ModelRisk
    from permutatio.release import Directory

    now = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
    store, people = EventStore(), Directory.load()
    rec = ModelRecord.load("SIM-MDL-DLY-001")
    signed = ModelRisk(
        store,
        people,
        rec,
        DecisionRegister(store, people),
        code_digest=daily.daily_digest,
        agent="agent.liquidity",
    )
    signed.validate("bank.mrm", rec.spec_digest, "Reviewed.", now)
    assert signed.validated()
    bumped = ModelRisk(
        store,
        people,
        replace(rec, version="9.9.9"),
        DecisionRegister(store, people),
        code_digest=daily.daily_digest,
        agent="agent.liquidity",
    )
    assert not bumped.validated()
