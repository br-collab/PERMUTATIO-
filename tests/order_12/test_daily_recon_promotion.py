"""ORDER PERMUTATIO-12: a daily cash forecast that sizes the sweep buffer, promotion only on
held-out stress cases (B16), the economics of the buffer (D14), and entry-level
reconciliation with a published match rate. Must-fail tests, each paired with the valid case.
SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from permutatio import daily, recon
from permutatio.decisions import DecisionRegister
from permutatio.forecast import (
    BacktestPoint,
    History,
    PayrollRegister,
    UnitScore,
    model_digest,
    promote,
)
from permutatio.fx import FxBook
from permutatio.fx_forecast import build_run, publication
from permutatio.ledger import EventStore
from permutatio.messages.schema import schema_errors
from permutatio.model_risk import ModelRecord, ModelRisk, UnitState
from permutatio.release import AuthorityError, Directory

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)
FRESH: dict[str, datetime | None] = {
    k: NOW - timedelta(hours=1) for k in ("payroll", "tax", "fx_funding", "erp_actuals")
}
HIST = daily.generate()
RUN = daily.run(HIST)


def daily_risk() -> ModelRisk:
    store, people = EventStore(), Directory.load()
    return ModelRisk(store, people, ModelRecord.load("SIM-MDL-DLY-001"),
                     DecisionRegister(store, people), code_digest=daily.daily_digest,
                     agent="agent.liquidity")  # fmt: skip


def pt(target: str, point: str, actual: str, stress: bool, hedge: str | None = None) -> Any:
    return BacktestPoint("o" + target, target, 1, D(point), D(actual),
                         D(hedge or point), None, None, D(0), stress)  # fmt: skip


def unit(model: str, pts: list[Any]) -> UnitScore:
    return UnitScore("S", 1, model, tuple(pts))


# ---- promotion only on held-out stress cases (B16) ----------------------------------------


def test_p1_the_champion_is_promoted_only_when_not_worse_on_held_out_stress() -> None:
    calm = [pt(f"m{i}", "100", "101", False) for i in range(10)]
    champ = unit("champion", calm + [pt("s1", "100", "101", True)])
    base = unit("challenger", [replace(p, point=D("90")) for p in champ.points])
    p = promote(champ, base, lambda c, b: "champion", k=1)
    assert p.decision == "champion" and p.held_out == ("s1",)
    worse = unit("champion", calm + [pt("s1", "60", "101", True)])
    q = promote(worse, base, lambda c, b: "champion", k=1)
    assert q.selected == "champion" and q.decision == "challenger"
    assert "larger error" in q.reason


def test_p2_more_shortfalls_on_held_out_stress_refuse_the_champion() -> None:
    calm = [pt(f"m{i}", "100", "100", False) for i in range(10)]
    champ = unit("champion", calm + [pt("s1", "100", "99", True, hedge="100")])
    base = unit("challenger", calm + [pt("s1", "100", "101", True, hedge="100")])
    p = promote(champ, base, lambda c, b: "champion", k=1)
    assert p.champion_shortfalls == 1 and p.challenger_shortfalls == 0
    assert p.decision == "challenger" and "shortfalls" in p.reason


def test_p3_selection_never_sees_the_held_out_cases() -> None:
    pts = [pt(f"m{i}", "100", "100", i % 3 == 0) for i in range(12)]
    seen: list[set[str]] = []

    def select(c: UnitScore, b: UnitScore) -> str:
        seen.append({p.target for p in c.points} | {p.target for p in b.points})
        return "champion"

    p = promote(unit("champion", pts), unit("challenger", pts), select, k=2)
    assert len(p.held_out) == 2 and not (set(p.held_out) & seen[0])


def test_p4_no_untouched_stress_case_means_no_promotion() -> None:
    calm = [pt(f"m{i}", "100", "100", False) for i in range(10)]
    p = promote(unit("champion", calm), unit("challenger", calm), lambda c, b: "champion")
    assert p.decision == "challenger" and "no untouched stress" in p.reason


def test_p5_fx_units_publish_their_promotion_and_some_champions_are_refused() -> None:
    risk = ModelRisk(EventStore(), Directory.load(), ModelRecord.load("SIM-MDL-FXF-001"))
    risk.validate("orvane.mrm", risk.record.spec_digest, "Reviewed.", NOW)
    run = build_run(FxBook.load(), History.load(), PayrollRegister.load(), risk, NOW)
    rows = publication(run)["units"]
    assert all(r["promotion"] and r["promotion"]["decision"] == r["model"] for r in rows)
    refused = [r for r in rows if r["promotion"]["selected"] == "champion" != r["model"]]
    assert refused, "the holdout must be able to refuse a champion the selection data chose"


def test_p6_the_selection_rule_change_is_a_new_fx_model_version() -> None:
    inv = json.loads((ROOT / "data/model_inventory.json").read_text(encoding="utf-8"))
    rec = next(m for m in inv["models"] if m["id"] == "SIM-MDL-FXF-001")
    assert rec["version"] == "1.2.1" and rec["spec_digest"] == model_digest()
    r = ModelRisk(EventStore(), Directory.load(), ModelRecord.load("SIM-MDL-FXF-001"))
    with pytest.raises(Exception, match="different version"):
        r.validate("orvane.mrm", "sha256:56308819049d1487", "the 1.1.0 signature", NOW)


# ---- the daily model and the sweep buffer -------------------------------------------------


def test_d1_daily_shortfall_is_a_funding_shortfall_not_an_over_hedge() -> None:
    pts = RUN.scores[RUN.in_use].points
    assert pts and all(p.side == "OVER" for p in pts)
    short = next(p for p in pts if p.shortfall)
    assert short.actual > short.hedge


def test_d2_the_daily_champion_passes_its_holdout_and_its_accuracy_is_published() -> None:
    p = RUN.promotion
    assert p is not None and p.decision == RUN.in_use == "champion" and p.metric == "MAE"
    s = daily.summary(RUN)
    assert s["deadlines"] >= 300 and D(s["shortfall_rate"]) <= D("0.02")


def test_d3_only_an_independent_validator_signs_the_daily_model() -> None:
    r = daily_risk()
    with pytest.raises(AuthorityError):
        r.validate("bank.quant", r.record.spec_digest, "I built it", NOW)
    r.validate("bank.mrm", r.record.spec_digest, "Reviewed.", NOW)
    assert r.validated()
    moved = ModelRisk(r.store, r.directory, r.record, code_digest=lambda: "sha256:changed")
    assert not moved.validated()


def test_d4_only_an_active_daily_unit_sizes_the_sweep() -> None:
    r = daily_risk()
    fc, st = daily.sweep_input(RUN, r, FRESH, NOW)
    assert fc is None and st.state == UnitState.UNVALIDATED
    r.validate("bank.mrm", r.record.spec_digest, "Reviewed.", NOW)
    fc, st = daily.sweep_input(RUN, r, FRESH, NOW)
    assert fc is not None and st.state == UnitState.ACTIVE
    assert fc.high == daily.next_day(RUN).upper
    fc, st = daily.sweep_input(RUN, r, {**FRESH, "payroll": None}, NOW)
    assert fc is None and st.state == UnitState.STOPPED and r.raised


def test_d5_fx_funding_from_the_payroll_chain_is_added_in_full_on_its_day_only() -> None:
    reg, spot = PayrollRegister.load(), FxBook.load().market.spot
    assert reg is not None
    gbp = next(x for x in reg.runs if x.entity == "SIM-CLI-ORVANE-US" and x.currency == "GBP")
    day = gbp.funding_cutoff.date()
    extra = daily.fx_funding(reg, day, spot)
    assert len(extra) == 1 and extra[0][1] > 0
    assert daily.fx_funding(reg, day + timedelta(days=1), spot) == ()
    pending = replace(reg, runs=tuple(replace(x, status="DRAFT") for x in reg.runs))
    assert daily.fx_funding(pending, day, spot) == ()
    dollars = replace(reg, runs=tuple(replace(x, currency="USD") for x in reg.runs))
    assert daily.fx_funding(dollars, day, {**spot, "USD": D(1)}) == ()
    base, more = daily.next_day(RUN), daily.next_day(RUN, extra)
    assert more.upper - base.upper == extra[0][1]


def test_d6_the_buffer_passes_d14_only_while_shortfalls_cost_less_than_the_yield() -> None:
    e = daily.economics(RUN)
    assert e.passes_d14 and e.released > 0 and e.interval_buffer < e.naive_buffer
    dear = daily.economics(RUN, facility_rate=D("500"))
    assert not dear.passes_d14


# ---- entry-level reconciliation -----------------------------------------------------------


DAY = date(2027, 3, 2)


def item(ref: str, amt: str, d: date = DAY) -> recon.Item:
    return recon.Item(ref, D(amt), d)


def test_r1_a_reference_match_needs_the_same_amount_and_value_date() -> None:
    exp = [item("A", "100"), item("B", "200"), item("C", "300")]
    rep = [item("A", "100"), item("B", "201"), item("C", "300", date(2027, 3, 3))]
    r = recon.reconcile("X", exp, rep, "P-ORV-OPS", "eod", "camt.053")
    assert [m.expected for m in r.matched] == ["A"]
    assert {(b.kind, b.ref) for b in r.breaks} == {
        (recon.BreakKind.AMOUNT, "B"), (recon.BreakKind.VALUE_DATE, "C")}  # fmt: skip


def test_r2_without_a_reference_only_a_unique_amount_and_date_match_is_inferred() -> None:
    exp = [item("N1", "50"), item("N2", "70")]
    r = recon.reconcile("X", exp, [item("BANK1", "50"), item("BANK2", "70")], "o", "eod", "c")
    assert {m.how for m in r.matched} == {"AMOUNT_DATE"} and r.by_reference == 0
    twins = [item("N1", "50"), item("N2", "50")]
    r = recon.reconcile("X", twins, [item("BANK1", "50"), item("BANK2", "50")], "o", "e", "c")
    assert not r.matched and len(r.breaks) == 4


def test_r3_a_duplicate_notification_is_a_break_and_never_a_second_match() -> None:
    r = recon.reconcile("X", [item("A", "10")], [item("A", "10"), item("A", "10")], "o", "e", "c")
    assert len(r.matched) == 1 and [b.kind for b in r.breaks] == [recon.BreakKind.DUPLICATE]


@pytest.mark.parametrize("final", [False, True])
def test_duplicate_expected_reference_is_one_match_and_one_owned_break(final: bool) -> None:
    entry = item("A", "10")
    result = recon.reconcile("X", [entry, entry], [entry], "OPS", "day", "c", final)
    assert len(result.matched) == 1
    assert [(b.kind, b.ref, b.owner) for b in result.breaks] == [
        (recon.BreakKind.DUPLICATE, "A", "OPS")
    ]
    assert result.match_rate == (D("0.6667") if final else D("1"))


@pytest.mark.parametrize("missing", ["payroll", "tax", "fx_funding"])
def test_omitted_daily_source_stops_and_escalates_once(missing: str) -> None:
    r = daily_risk()
    r.validate("bank.mrm", r.record.spec_digest, "Reviewed.", NOW)
    sources = {k: v for k, v in FRESH.items() if k != missing}
    for _ in range(2):
        forecast, status = daily.sweep_input(RUN, r, sources, NOW)
        assert forecast is None and status.state == UnitState.STOPPED
    assert len(r.raised) == 1


def test_r4_during_the_day_unreported_items_are_pending_not_missing() -> None:
    d = recon.synthetic_day()
    noon, eod = recon.run_day(d)
    assert noon.pending and recon.BreakKind.MISSING_ON_STATEMENT not in {
        b.kind for b in noon.breaks}  # fmt: skip
    kinds = sorted(b.kind.value for b in eod.breaks)
    assert kinds == ["AMOUNT", "MISSING_IN_RECORDS", "MISSING_ON_STATEMENT", "VALUE_DATE"]
    assert all(b.owner == "P-ORV-OPS" for b in eod.breaks)
    assert eod.match_rate == D("0.9750") and not eod.pending


def test_r5_the_end_of_day_statement_is_a_valid_camt053_that_adds_up() -> None:
    d = recon.synthetic_day()
    stmt = recon.statement(d.account, d.day, D("5000000.00"), d.eod)
    assert schema_errors(stmt.render()) == []
    assert stmt.closing == D("5000000.00") + sum((e.amount for e in d.eod), D(0))


def test_c1_the_cash_day_command_runs_healthy() -> None:
    from permutatio.cli import run_cash_day

    assert run_cash_day()["healthy"]


def test_d7_daily_selection_sizes_buffers_only_from_errors_before_the_holdout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, list[D]]] = []
    real = daily.choose_daily

    def spy(scores: Any, errors: Any, tolerance: Any = None) -> str:
        seen.append(errors)
        return real(scores, errors, tolerance)

    monkeypatch.setattr(daily, "choose_daily", spy)
    r = daily.run(HIST)
    assert r.promotion is not None
    first = date.fromisoformat(min(r.promotion.held_out))
    cut = HIST.days.index(first) - daily.MIN_TRAIN
    assert seen and all(len(e) == cut for e in seen[0].values())
    assert all(len(e) > cut for e in r.errors.values())
