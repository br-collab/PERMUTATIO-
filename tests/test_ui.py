"""ORDER PERMUTATIO-UX-0, Section 7: the UI rules that can be checked without a browser.

Covers: the simulator marker, no other bank's name, colours only from the Columbia
tokens, WCAG 2.2 AA contrast for every text pair in both themes, status colours
never used for text, and a snapshot that matches what the engine produces today.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

from permutatio import SIMULATOR_MARKER

ROOT = Path(__file__).resolve().parent.parent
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
    assert committed == regenerated, "run: uv run python scripts/export_snapshot.py"
    assert committed["marker"] == SIMULATOR_MARKER
