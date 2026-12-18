"""ORDER PERMUTATIO-23: a demo of a payment held because the bank details changed.

SIMULATOR, NO REAL MONEY, NOT A BANK.

Charter 8.7 (new beneficiary, or a change to bank details) and 8.8 rule 3, shown as a scene:
a supplier is paid, then an email says its account changed, the client approves, and the
release engine still holds the payment until a different human calls back.
"""

from __future__ import annotations

import pytest

from permutatio.cli import main, run_diversion


def test_the_diverted_payment_is_held_and_nothing_is_sent(
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = run_diversion()
    assert result["healthy"] is True
    assert result["held_code"] == "BENE"
    assert result["sent_before_call_back"] == 1  # only the first, genuine payment
    out = capsys.readouterr().out
    assert "SIMULATOR, NO REAL MONEY, NOT A BANK" in out
    assert "BENE" in out and "call" in out.lower()


def test_the_call_back_on_the_number_on_file_releases_it() -> None:
    result = run_diversion()
    assert result["sent_after_call_back"] == 2
    assert result["new_account"] != result["old_account"]


def test_the_client_approval_alone_was_not_enough() -> None:
    result = run_diversion()
    assert result["approved_by_client"] is True and result["held_code"] == "BENE"


def test_the_command_exists_and_exits_clean() -> None:
    assert main(["diversion"]) == 0


def test_the_scene_has_no_dashes(capsys: pytest.CaptureFixture[str]) -> None:
    run_diversion()
    out = capsys.readouterr().out
    assert "\u2013" not in out and "\u2014" not in out
