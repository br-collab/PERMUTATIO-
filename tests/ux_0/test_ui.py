"""ORDER PERMUTATIO-UX-0, Section 7: the UI rules that can be checked without a browser.

Covers: the simulator marker, no other bank's name, colours only from the Columbia
tokens, WCAG 2.2 AA contrast for every text pair in both themes, status colours
never used for text, and a snapshot that matches what the engine produces today.
"""

from __future__ import annotations

import importlib.util
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from permutatio import SIMULATOR_MARKER

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "ui"
PAGES = [UI / "atrium.html", UI / "praetorium.html"]
UI_FILES = [p for p in UI.rglob("*") if p.suffix in {".html", ".css", ".js"}]
TOKENS = (UI / "tokens.css").read_text(encoding="utf-8")


# ---- colour resolution from tokens.css -------------------------------------------
def _decls() -> dict[str, str]:
    body = TOKENS.split(":root {", 1)[1].split("}", 1)[0]
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    return {m[0]: m[1].strip() for m in re.findall(r"--([\w-]+):\s*([^;]+);", body)}


DECLS = _decls()


def _split_args(s: str) -> list[str]:
    depth, cur, out = 0, "", []
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    out.append(cur.strip())
    return out


def _rgb(hexv: str) -> tuple[float, float, float]:
    h = hexv.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def resolve(value: str, theme: str) -> tuple[float, float, float]:
    value = value.strip()
    if value.startswith("#"):
        return _rgb(value)
    if value.startswith("var("):
        return resolve(DECLS[value[6:-1]], theme)
    if value.startswith("light-dark("):
        light, dark = _split_args(value[len("light-dark(") : -1])
        return resolve(light if theme == "light" else dark, theme)
    if value.startswith("color-mix("):
        _, a, b = _split_args(value[len("color-mix(") : -1])
        a_col, a_pct = a.rsplit(" ", 1)
        w = float(a_pct.rstrip("%")) / 100
        ca, cb = resolve(a_col, theme), resolve(b, theme)
        return tuple(round(w * x + (1 - w) * y) for x, y in zip(ca, cb, strict=True))  # type: ignore[return-value]
    raise ValueError(f"cannot resolve {value!r}")


def contrast(fg: tuple[float, ...], bg: tuple[float, ...]) -> float:
    def lum(c: tuple[float, ...]) -> float:
        lin = [
            (v / 255) / 12.92 if v / 255 <= 0.03928 else (((v / 255) + 0.055) / 1.055) ** 2.4
            for v in c
        ]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    hi, lo = sorted([lum(fg), lum(bg)], reverse=True)
    return (hi + 0.05) / (lo + 0.05)


TEXT_PAIRS = [
    ("ink", "bg"), ("ink", "surface"), ("ink-2", "bg"), ("ink-2", "surface"),
    ("on-brand", "brand"), ("on-brand", "brand-deep"), ("select-ink", "select-bg"), ("link", "bg"),
]  # fmt: skip
MARK_PAIRS = [("pass", "bg"), ("hold", "bg"), ("block", "bg"), ("unknown", "bg"), ("chart-1", "bg")]


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize(("fg", "bg"), TEXT_PAIRS)
def test_text_pairs_pass_wcag_aa(theme: str, fg: str, bg: str) -> None:
    ratio = contrast(resolve(f"var(--{fg})", theme), resolve(f"var(--{bg})", theme))
    assert ratio >= 4.5, f"{fg} on {bg} in {theme}: {ratio:.2f}"


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize(("fg", "bg"), MARK_PAIRS)
def test_status_marks_pass_non_text_contrast(theme: str, fg: str, bg: str) -> None:
    ratio = contrast(resolve(f"var(--{fg})", theme), resolve(f"var(--{bg})", theme))
    assert ratio >= 3.0, f"{fg} mark on {bg} in {theme}: {ratio:.2f}"


def test_white_on_columbia_blue_is_known_to_fail_and_never_declared() -> None:
    assert contrast(_rgb("#FFFFFF"), _rgb("#B9D9EB")) < 4.5
    assert resolve("var(--select-ink)", "light") == _rgb("#222222")


def test_colours_are_written_only_in_tokens() -> None:
    pattern = re.compile(r"(?<![&\w])#[0-9a-fA-F]{3,8}\b")
    offenders = [
        f"{p.relative_to(ROOT)}: {m}"
        for p in UI_FILES
        if p.name != "tokens.css"
        for m in pattern.findall(p.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_status_colours_never_colour_text() -> None:
    pattern = re.compile(r"(?<![-\w])color:\s*var\(--(pass|hold|block)\)")
    for p in UI_FILES:
        assert not pattern.search(p.read_text(encoding="utf-8")), p.name


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_page_carries_marker_and_non_affiliation(page: Path) -> None:
    text = page.read_text(encoding="utf-8")
    assert SIMULATOR_MARKER in text
    assert "Not affiliated with or endorsed by Columbia University" in text


def test_no_other_bank_names_in_ui() -> None:
    for p in UI.rglob("*"):
        if p.is_file():
            low = p.read_text(encoding="utf-8").lower()
            assert "cashpro" not in low and "bank of america" not in low, p.name


def test_assistant_panel_offers_no_authority_actions() -> None:
    text = (UI / "atrium.html").read_text(encoding="utf-8")
    panel = text.split('id="ask"', 1)[1].split("</div>\n\n", 1)[0]
    for verb in ("Approve", "Release", "Cancel", "Entitle"):
        assert f">{verb}" not in panel


def _load(name: str) -> dict[str, object]:
    raw = (UI / "data" / name).read_text(encoding="utf-8")
    return json.loads(raw[raw.index("{") : raw.rindex("}") + 1])  # type: ignore[no-any-return]


def test_h8_client_file_holds_only_its_own_records() -> None:
    client = _load("client-orvane.js")
    text = json.dumps(client)
    for other in ("BRIGHTWELL", "QUILLFERN", "COSTASERENA", "SIM-GRP-ANA", "SIM-CLI-ANA"):
        assert other not in text, other
    assert "liquidity" not in client
    assert set(client["groups"]) == {"SIM-GRP-ORVANE"}  # type: ignore[call-overload]
    page = (UI / "atrium.html").read_text(encoding="utf-8")
    assert "data/client-orvane.js" in page and "data/snapshot.js" not in page


def test_h5_screens_do_not_retype_amounts() -> None:
    for page in PAGES:
        script = page.read_text(encoding="utf-8").split("<script>")[-1]
        numbers = set(re.findall(r"(?<![\w.])\d{5,}(?![\w])", script)) - {"20022"}  # ISO 20022
        assert numbers == set(), page.name


def test_h5_the_assistant_explanation_comes_from_the_decision() -> None:
    client = _load("client-orvane.js")
    hold = next(
        d for d in client["decisions"] if d["outcome"] == "REQUIRES_CHECKER_AND_SECOND_CHANNEL"
    )  # type: ignore[index, union-attr]
    linked = [
        d
        for d in client["decisions"]
        if d["key"] in {m.removeprefix("RSV-") for m in hold["matched"]}
    ]  # type: ignore[index, union-attr]
    total = sum(Decimal(d["usd_equivalent"]) for d in linked) + Decimal(hold["usd_equivalent"])  # type: ignore[index]
    assert Decimal(hold["measures"]["linked_total_usd"]) == total  # type: ignore[index]
    assert "hold.measures.linked_total_usd" in (UI / "atrium.html").read_text(encoding="utf-8")


def test_snapshot_matches_the_engine() -> None:
    spec = importlib.util.spec_from_file_location(
        "export_snapshot", ROOT / "scripts" / "export_snapshot.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    raw = (UI / "data" / "snapshot.js").read_text(encoding="utf-8")
    committed = json.loads(raw[raw.index("{") : raw.rindex("}") + 1])
    regenerated = json.loads(json.dumps(module.build(), sort_keys=True))
    assert committed == {**regenerated, "audience": "operator"}, "run the exporter"
    client = _load("client-orvane.js")
    assert client == json.loads(json.dumps(module.client_view(module.build()), sort_keys=True))
    assert committed["marker"] == SIMULATOR_MARKER


def test_simulator_marker_stays_above_navigation_on_both_layouts() -> None:
    css = (UI / "common.css").read_text()
    marker = css.split(".marker {", 1)[1].split("}", 1)[0]
    assert "position: sticky" in marker and "top: 0" in marker
    desktop = css.split("@media (min-width: 861px)", 1)[1]
    bar = desktop.split(".bar {", 1)[1].split("}", 1)[0]
    assert "top: var(--marker-h" in bar
    assert int(marker.split("z-index:")[1].split(";")[0]) > int(
        bar.split("z-index:")[1].split(";")[0]
    )
