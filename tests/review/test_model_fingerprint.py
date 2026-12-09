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
