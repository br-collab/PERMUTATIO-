"""The live demo: whatever supplier and amount the room picks, that supplier is paid."""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from permutatio.cli import main, run_live
from permutatio.messages import Pacs008, parse

names = st.text("ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz", min_size=3, max_size=30)
amounts = st.integers(min_value=1, max_value=49_999_999).map(lambda c: f"{c / 100:.2f}")


@settings(max_examples=60, deadline=None)
@given(name=names.map(str.strip).filter(lambda s: len(s) >= 3), amount=amounts)
def test_any_choice_pays_the_chosen_supplier_once(name: str, amount: str) -> None:
    summary = run_live(name, amount)
    assert summary["healthy"] is True
    assert summary["paid_chosen_supplier"] is True
    assert summary["status"] == "SETTLED"
    assert summary["amount"] == amount


def test_the_outbound_message_names_the_chosen_supplier(tmp_path: Path) -> None:
    assert (
        main(
            [
                "live",
                "--beneficiary",
                "Corbel Packaging",
                "--amount",
                "75000",
                "--out",
                str(tmp_path),
            ]
        )
        == 0
    )
    msg = parse((tmp_path / "live_pacs008.xml").read_text(encoding="utf-8"))
    assert isinstance(msg, Pacs008)
    assert msg.creditor.name == "Corbel Packaging"
    assert str(msg.amount) == "75000"


@pytest.mark.parametrize(
    ("name", "amount", "key"),
    [("Corbel Packaging", "900000", "outcome"), ("Corbel Packaging", "10.005", "refused"),
     ("Corbel <script>", "100", "refused")],
)  # fmt: skip
def test_bad_or_large_choices_fail_safe(name: str, amount: str, key: str) -> None:
    summary = run_live(name, amount)
    assert key in summary and summary["healthy"] is True
