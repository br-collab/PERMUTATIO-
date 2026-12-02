"""The demo day anyone can run: it must end clean, balanced and replayable."""

from __future__ import annotations

from pathlib import Path

from permutatio import SIMULATOR_MARKER
from permutatio.cli import main, run_demo
from permutatio.messages import parse


def test_demo_day_ends_clean_balanced_and_replayable(tmp_path: Path) -> None:
    summary = run_demo(tmp_path)
    assert summary["reconciliation_breaks"] == []
    assert summary["books_balanced"] is True
    assert summary["replay_matches"] is True
    assert summary["statuses"] == {
        "SIM-E2E-00002": "SETTLED",
        "SIM-E2E-00005": "RELEASED",
        "SIM-E2E-00008": "RELEASED",
    }
    files = sorted(tmp_path.glob("*.xml"))
    assert len(files) == summary["messages"] + 1
    for f in files:
        xml = f.read_text(encoding="utf-8")
        assert SIMULATOR_MARKER in xml
        assert parse(xml).render() == xml


def test_command_returns_zero_when_healthy(tmp_path: Path) -> None:
    assert main(["demo", "--out", str(tmp_path)]) == 0
