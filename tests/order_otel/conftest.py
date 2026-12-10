"""Keep tracing off for every test in this folder, including after a failure."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from permutatio import telemetry


@pytest.fixture(autouse=True)
def _telemetry_isolated() -> Iterator[None]:
    telemetry.reset()
    yield
    telemetry.reset()
