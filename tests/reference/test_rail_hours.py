"""Every operating window traces to a row in docs/reference/RAIL-HOURS.md.

A window marked SOURCED must point to a SOURCED row that links the operator's own
page and states the same cut-off time. No window may lack a source ID.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = (ROOT / "docs" / "reference" / "RAIL-HOURS.md").read_text(encoding="utf-8")
WINDOWS = json.loads((ROOT / "data" / "windows.json").read_text(encoding="utf-8"))["windows"]


def rows() -> dict[str, str]:
    out: dict[str, str] = {}
    for line in DOC.splitlines():
        m = re.match(r"\|\s*(RH-[A-Z0-9-]+(?:,\s*RH-[A-Z0-9-]+)*)\s*\|", line)
        if m:
            for rid in re.split(r",\s*", m.group(1)):
                out[rid] = line
    return out


ROWS = rows()


def test_every_window_names_a_row() -> None:
    missing = [w["id"] for w in WINDOWS if w.get("source") not in ROWS]
    assert missing == []


def test_sourced_windows_have_sourced_rows_with_links_and_matching_cutoffs() -> None:
    for w in WINDOWS:
        if w["status"] != "SOURCED":
            continue
        row = ROWS[w["source"]]
        assert "| SOURCED |" in row, w["id"]
        assert "](https://" in row, w["id"]
        if w["cutoff"]:
            assert w["cutoff"] in row, f"{w['id']} cut-off {w['cutoff']} not stated in its row"
        else:
            assert "24 hours" in row, w["id"]


def test_policy_windows_point_to_policy_rows() -> None:
    for w in WINDOWS:
        if w["status"] == "POLICY":
            assert "| POLICY |" in ROWS[w["source"]], w["id"]


def test_on_us_is_the_only_window_open_at_any_value_without_a_rail() -> None:
    always = {w["id"] for w in WINDOWS if w["always_open"] and w["status"] == "POLICY"}
    assert always == {"ON_US_BOOK", "ON_US_TOKEN"}
