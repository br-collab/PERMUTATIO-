"""Run a synthetic demo morning through the PERMUTATIO-0 engine and export a UI snapshot.

The ATRIUM and PRAETORIUM mock-ups read ``ui/data/snapshot.js``. Every balance,
disposition, reason and cut-off status in it is produced by the real ledger,
reservation engine and clock, not typed by hand. Since ORDER PERMUTATIO-7 the decision
queue comes from the decision register (owners, ages and escalation computed), the
release panel from the release engine running the message lab, and people, cases, the
dictionary and readiness gaps from their registers. Scenario inputs (who entered an
instruction and when, the options a person wrote) are inputs, recorded with their
author; everything derived from them is computed.

Usage: uv run python scripts/export_snapshot.py
"""

from __future__ import annotations

import contextlib
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from permutatio import SIMULATOR_MARKER, __version__
from permutatio.clock import Clock, Leg
from permutatio.decisions import DecisionRecord, DecisionRegister, Kind
from permutatio.ledger import Account, AccountType, EventStore, Ledger, PositionState, Posting
from permutatio.messages.lab import (
    CLIENTS,
    HOPS,
    SECOND_SUPPLIER,
    STREET_PARTY,
    MessageLab,
    NotReleased,
)
from permutatio.messages.model import Party, PostalAddress
from permutatio.money import Currency, Money
from permutatio.rails import Position
from permutatio.refdata import DEFAULT_DATA_DIR, load_reference_data
from permutatio.release import Directory
from permutatio.reservations import (
    Authority,
    RateQuote,
    ReservationEngine,
    ReservationRequest,
    ReservationStatus,
)

NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)  # Wed 3 Mar 2027, 09:00 New York
OUT = Path(__file__).resolve().parent.parent / "ui" / "data" / "snapshot.js"
D = Decimal

ACCOUNTS = [
    ("SIM-CB-NA-USD", "TB-NA", AccountType.CENTRAL_BANK_SETTLEMENT, Currency.USD, "TB-NA"),
    ("SIM-CB-EU-EUR", "TB-EU", AccountType.CENTRAL_BANK_SETTLEMENT, Currency.EUR, "TB-EU"),
    ("SIM-CB-UK-GBP", "TB-UK", AccountType.CENTRAL_BANK_SETTLEMENT, Currency.GBP, "TB-UK"),
    ("SIM-SUS-NA-USD", "TB-NA", AccountType.SUSPENSE, Currency.USD, "TB-NA"),
    ("SIM-DDA-BRIGHTWELL-USD", "TB-NA", AccountType.CLIENT_DDA, Currency.USD, "SIM-CLI-BRIGHTWELL"),
    ("SIM-DDA-ANA-USD", "TB-NA", AccountType.CLIENT_DDA, Currency.USD, "SIM-CLI-ANA"),
    ("SIM-DDA-ORVANE-US-USD", "TB-NA", AccountType.CLIENT_DDA, Currency.USD, "SIM-CLI-ORVANE-US"),
    ("SIM-DDA-ORVANE-DE-EUR", "TB-EU", AccountType.CLIENT_DDA, Currency.EUR, "SIM-CLI-ORVANE-DE"),
    ("SIM-DDA-ORVANE-UK-GBP", "TB-UK", AccountType.CLIENT_DDA, Currency.GBP, "SIM-CLI-ORVANE-UK"),
    ("SIM-DDA-QUILLFERN-USD", "TB-NA", AccountType.CLIENT_DDA, Currency.USD, "SIM-CLI-QUILLFERN"),
]
FUNDING = {
    "SIM-DDA-BRIGHTWELL-USD": ("SIM-CB-NA-USD", D("4850000.00")),
    "SIM-DDA-ANA-USD": ("SIM-CB-NA-USD", D("86400.00")),
    "SIM-DDA-ORVANE-US-USD": ("SIM-CB-NA-USD", D("64000000.00")),
    "SIM-DDA-ORVANE-DE-EUR": ("SIM-CB-EU-EUR", D("41500000.00")),
    "SIM-DDA-ORVANE-UK-GBP": ("SIM-CB-UK-GBP", D("12750000.00")),
    "SIM-DDA-QUILLFERN-USD": ("SIM-CB-NA-USD", D("910000000.00")),
}
ENTERED: dict[str, tuple[str, int]] = {
    # key: (login of the person who entered it, minutes before 09:00 New York). Inputs.
    "BW-001": ("brightwell.ap", 95), "BW-002": ("brightwell.ap", 80),
    "BW-003": ("brightwell.ap", 62), "BW-004": ("brightwell.ap", 70),
    "BW-005": ("brightwell.ap", 40), "AN-001": ("ana.r", 25),
    "OR-001": ("orvane.ap", 120), "OR-002": ("orvane.ap", 47), "OR-003": ("orvane.ap", 30),
    "QF-001": ("quillfern.officer", 30), "QF-002": ("quillfern.officer", 45),
}  # fmt: skip
RATES = {
    Currency.USD: D("1"),
    Currency.EUR: D("1.0800"),
    Currency.GBP: D("1.2700"),
}

# (key, client, account, amount, currency, beneficiary, creditor, authority, approval, label)
REQUESTS: list[tuple[Any, ...]] = [
    (
        "BW-001",
        "SIM-CLI-BRIGHTWELL",
        "SIM-DDA-BRIGHTWELL-USD",
        "126400.00",
        Currency.USD,
        "SIM-BEN-HARTLEY-STEEL",
        "Hartley Steel Supply",
        Authority.STANDING,
        None,
        "Steel coil invoice 4471",
    ),
    (
        "BW-002",
        "SIM-CLI-BRIGHTWELL",
        "SIM-DDA-BRIGHTWELL-USD",
        "248900.00",
        Currency.USD,
        "SIM-BEN-PELLAM-FREIGHT",
        "Pellam Freight",
        Authority.STANDING,
        None,
        "March freight, ocean leg",
    ),
    (
        "BW-003",
        "SIM-CLI-BRIGHTWELL",
        "SIM-DDA-BRIGHTWELL-USD",
        "412000.00",
        Currency.USD,
        "SIM-BEN-ORRIN-TOOLING",
        "Orrin Tooling GmbH (USD)",
        Authority.STANDING,
        None,
        "Die set, milestone 2",
    ),
    (
        "BW-004",
        "SIM-CLI-BRIGHTWELL",
        "SIM-DDA-BRIGHTWELL-USD",
        "640000.00",
        Currency.USD,
        "SIM-BEN-CASTELL-PROPERTIES",
        "Castell Properties",
        Authority.STANDING,
        None,
        "Warehouse lease, Q2",
    ),
    (
        "BW-005",
        "SIM-CLI-BRIGHTWELL",
        "SIM-DDA-BRIGHTWELL-USD",
        "305000.00",
        Currency.USD,
        "SIM-BEN-NORTHFIELD-ELECTRIC",
        "Northfield Electric",
        Authority.STANDING,
        None,
        "Plant retrofit deposit",
    ),
    (
        "AN-001",
        "SIM-CLI-ANA",
        "SIM-DDA-ANA-USD",
        "1850.00",
        Currency.USD,
        "SIM-BEN-LANDLORD",
        "R. Ilves (rent)",
        Authority.STANDING,
        None,
        "Rent, March",
    ),
    (
        "OR-001",
        "SIM-CLI-ORVANE-US",
        "SIM-DDA-ORVANE-US-USD",
        "15000000.00",
        Currency.USD,
        "SIM-BEN-KESTREL-MARINE",
        "Kestrel Marine Components",
        Authority.STANDING,
        None,
        "Supplier settlement, USD leg",
    ),
    (
        "OR-002",
        "SIM-CLI-ORVANE-DE",
        "SIM-DDA-ORVANE-DE-EUR",
        "14000000.00",
        Currency.EUR,
        "SIM-BEN-KESTREL-MARINE",
        "Kestrel Marine Components",
        Authority.STANDING,
        None,
        "Supplier settlement, EUR leg",
    ),
    (
        "OR-003",
        "SIM-CLI-ORVANE-UK",
        "SIM-DDA-ORVANE-UK-GBP",
        "2400000.00",
        Currency.GBP,
        "SIM-BEN-HALSEY-LOGISTICS",
        "Halsey Logistics",
        Authority.STANDING,
        None,
        "UK payroll funding",
    ),
    (
        "QF-001",
        "SIM-CLI-QUILLFERN",
        "SIM-DDA-QUILLFERN-USD",
        "75000000.00",
        Currency.USD,
        "SIM-BEN-SHANNONVALE",
        "Shannonvale Depositary (fund subscription)",
        Authority.STANDING,
        None,
        "Fund subscription",
    ),
    (
        "QF-002",
        "SIM-CLI-QUILLFERN",
        "SIM-DDA-QUILLFERN-USD",
        "120000000.00",
        Currency.USD,
        "SIM-BEN-CLEARING-AGENT",
        "Clearing agent margin call",
        Authority.HUMAN_APPROVED,
        "APR-QF-0303-01",
        "Margin call, approved by two officers",
    ),
]

ROUTES = [
    # (name, owning group, windows, value date). The group is set when the route is made, so
    # the client view filters by exact identifier, never by a name (review CTRL-1, F13).
    ("Brightwell, USD wire to Hartley Steel", "SIM-GRP-BRIGHTWELL",
     ["CLIENT_CUTOFF_USD", "FEDWIRE_FUNDS"], date(2027, 3, 3)),
    ("Brightwell, USD instant to Pellam Freight", "SIM-GRP-BRIGHTWELL", ["FEDNOW"],
     date(2027, 3, 3)),
    ("Orvane, USD wire via Fedwire", "SIM-GRP-ORVANE", ["CLIENT_CUTOFF_USD", "FEDWIRE_FUNDS"],
     date(2027, 3, 3)),
    ("Orvane, EUR leg via CLS", "SIM-GRP-ORVANE",
     ["CLIENT_CUTOFF_EUR", "CLS_PAYIN_USD_EUR", "T2"], date(2027, 3, 3)),
    ("Orvane, EUR high-value via EURO1", "SIM-GRP-ORVANE", ["CLIENT_CUTOFF_EUR", "EURO1"],
     date(2027, 3, 3)),
    ("Orvane UK, GBP via CHAPS", "SIM-GRP-ORVANE", ["CLIENT_CUTOFF_GBP", "CHAPS"],
     date(2027, 3, 3)),
    ("Brightwell, USD to Tokyo supplier", "SIM-GRP-BRIGHTWELL", ["BOJ_NET"], date(2027, 3, 3)),
    ("Ana R., EUR instant (SEPA)", "SIM-GRP-ANA", ["SEPA_INST"], date(2027, 3, 3)),
]  # fmt: skip


def where_did_it_stop() -> dict[str, Any]:
    """Two silent payments through the message lab, one each side of the Fed (ORDER 2).

    Each row is read from the lab after Fedwire's cut-off: the hops the payment is
    proven to have reached, the Fed's reference if any, where it stopped, who owns
    the next step, and the words the client sees. Operator view only.
    """
    lab = MessageLab.fresh(seed=7)
    before = lab.instruct_and_reserve(
        "SIM-CLI-BRIGHTWELL", "41250.75", "USD", creditor=SECOND_SUPPLIER
    )
    after = lab.instruct_and_reserve(
        "SIM-CLI-BRIGHTWELL", "126400.00", "USD", creditor=STREET_PARTY
    )
    for pay in (before, after):
        lab.authorized_send(pay)
    lab.clock.advance_to(lab.clock.now + timedelta(minutes=20))
    lab.clearer.accept(before)
    lab.clearer.settle_at_fed(after)
    lab.clock.advance_past_deadline(before)
    rows = []
    for pay in (before, after):
        here = lab.where(pay)
        rows.append(
            {
                "payment_id": pay.payment_id,
                "beneficiary": pay.creditor.name,
                "amount": str(pay.amount),
                "currency": pay.currency.value,
                "status": lab.status(pay),
                "hops": lab.hops(pay),
                "place": here.place,
                "fed": None
                if here.fed is None
                else {"imad": here.fed.imad, "omad": here.fed.omad, "at": here.fed.at.isoformat()},
                "owner": here.owner,
                "action": here.action,
                "client_text": here.client_text,
            }
        )
    return {"as_of_utc": lab.clock.now.isoformat(), "hops_in_order": list(HOPS), "payments": rows}


DIRECTORY = Directory.load()


def _person(pid: str | None) -> dict[str, str] | None:
    if pid is None:
        return None
    return {"id": pid, **DIRECTORY.names[pid]}


def _deadline(routes: list[dict[str, Any]], name: str, window: str) -> datetime:
    leg = next(x for r in routes if r["name"] == name for x in r["legs"] if x["window"] == window)
    return datetime.fromisoformat(leg["deadline_utc"])


def decision_queue(
    store: EventStore, decisions: list[dict[str, Any]], routes: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Decisions handed to people, raised in the register. Status, age and escalation are
    computed by the register; titles, options and recommendations are what their authors
    recorded, shown with the author."""
    reg = DecisionRegister(store, DIRECTORY)
    by = {d["key"]: d for d in decisions}
    usd_cut = _deadline(routes, "Orvane, USD wire via Fedwire", "CLIENT_CUTOFF_USD")
    eur_cut = _deadline(routes, "Orvane, EUR leg via CLS", "CLIENT_CUTOFF_EUR")
    bw5 = by["BW-005"]
    raised = [
        ("bank.coverage", DecisionRecord(
            "D1", "Raise the Brightwell Tools group limit to USD 1.5m for 30 days", Kind.POLICY,
            NOW - timedelta(hours=52), "bank.coverage", "P-CREDIT",
            ("decision:BW-005", "group:SIM-GRP-BRIGHTWELL"),
            (("A", "Raise the commercial group limit to USD 1.5m for 30 days, per-payment "
                   "ceiling unchanged"),
             ("B", "Keep the limit and reassess when outstanding payments settle")),
            "B", "agent.liquidity",
            "The client's settled cash covers the payment, but the limit exists to cap "
            "unattended exposure. Waiting for settlement likely costs the client a day; raising "
            "a limit on demand teaches the opposite.",
            f"{bw5['beneficiary']} ({bw5['memo'].lower()}) misses today. Every further day the "
            "client routes around the limit by phone, which is the behaviour the limit is meant "
            "to stop.",
        )),
        ("agent.intake", DecisionRecord(
            "D2", f"Release Orvane EUR {by['OR-002']['amount']} to {by['OR-002']['beneficiary']}",
            Kind.PAYMENT, datetime.fromisoformat(by["OR-002"]["entered_at"]), "agent.intake",
            "P-ORV-TREAS", ("decision:OR-002",), (("A", "Approve with a second-channel call"),
                                                  ("B", "Decline")),
            due_utc=eur_cut,
        )),
        ("agent.intake", DecisionRecord(
            "D3", f"Approve Quillfern USD {by['QF-001']['amount']} fund subscription",
            Kind.PAYMENT, datetime.fromisoformat(by["QF-001"]["entered_at"]), "agent.intake",
            "P-QF-OFFICER", ("decision:QF-001",), (("A", "Approve"), ("B", "Decline")),
            due_utc=usd_cut,
        )),
        ("agent.intake", DecisionRecord(
            "D4",
            f"Approve Brightwell USD {by['BW-004']['amount']} to {by['BW-004']['beneficiary']}",
            Kind.PAYMENT, datetime.fromisoformat(by["BW-004"]["entered_at"]), "agent.intake",
            "P-CLIENT-TREASURER", ("decision:BW-004",),
            (("A", "Approve with a second-channel call"), ("B", "Decline")), due_utc=usd_cut,
        )),
        ("ops.a", DecisionRecord(
            "D5", "Route Orvane EUR high-value payments through EURO1", Kind.ROUTING,
            NOW - timedelta(hours=3), "ops.a", "P-CARA",
            ("route:Orvane, EUR high-value via EURO1",),
            (("A", "Route through EURO1"), ("B", "Keep T2")),
            due_utc=datetime(2027, 3, 4, 21, 0, tzinfo=UTC), rests_on_window="EURO1",
        )),
    ]  # fmt: skip
    out = []
    for actor, rec in raised:
        reg.raise_decision(actor, rec)
        a = reg.assess(rec, NOW)
        raiser = DIRECTORY.person(actor)
        out.append({
            "id": rec.decision_id, "title": rec.title, "kind": rec.kind.value,
            "raised_at": rec.raised_at.isoformat(),
            "raised_by": _person(raiser) if raiser else {"id": actor, "name": actor,
                                                          "org": "Talvane Bank", "role": "agent"},
            "owner": _person(rec.owner), "evidence": list(rec.evidence),
            "options": [list(o) for o in rec.options], "recommendation": rec.recommendation,
            "recommended_by": rec.recommended_by, "rationale": rec.rationale,
            "cost_of_waiting": rec.cost_of_waiting,
            "due_utc": rec.due_utc.isoformat() if rec.due_utc else None,
            "rests_on_window": rec.rests_on_window, "status": a.status.value,
            "age_minutes": int(a.age.total_seconds() // 60), "reason": a.reason,
            "escalated_to": _person(a.escalated_to),
        })  # fmt: skip
    return out


VOSKAR = Party("Voskar Trading FZE", PostalAddress("Free Zone Road", "9", "00000", "Jebel", "AE"),
               "SIM-EXT-VOSKAR")  # fmt: skip


def release_morning() -> dict[str, Any]:
    """The message lab's morning through the release engine (ORDER PERMUTATIO-7).

    Every row is a release decision the engine recorded: what was released, what is held
    for a person and why, and what was refused. Reasons are the person view.
    """
    lab = MessageLab.fresh(seed=13)
    sent = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "126400.00", "USD", creditor=STREET_PARTY)
    lab.verify_beneficiary(sent)
    lab.authorize(sent, "brightwell.treasurer")
    lab.send(sent)
    waiting = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "248900.00", "USD",
                                       creditor=SECOND_SUPPLIER)  # fmt: skip
    big = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "300000.00", "USD", creditor=STREET_PARTY)
    lab.authorize(big, "brightwell.treasurer")
    listed = lab.instruct_and_reserve("SIM-CLI-BRIGHTWELL", "1000.00", "USD", creditor=VOSKAR)
    lab.verify_beneficiary(listed)
    lab.authorize(listed, "brightwell.treasurer")
    ana = lab.instruct_and_reserve("SIM-CLI-ANA", "1850.00", "USD")
    lab.verify_beneficiary(ana)
    lab.authorize(ana, "ana.r")
    lab.send(ana)
    for pay in (waiting, big, listed):
        with contextlib.suppress(NotReleased):  # each refusal is a recorded release decision
            lab.send(pay)
    lab.release.release(
        "agent.intake", sent.payment_id, "SIM-MND-BRIGHTWELL", Position(sent.amount), lab.clock.now
    )  # an agent tries; refused
    pays = {p.payment_id: p for p in (sent, waiting, big, listed, ana)}
    rows = []
    for e in lab.store.events("RELEASE_DECISION"):
        p = e.payload
        pay = pays[p["order_id"]]
        rows.append({
            "order_id": p["order_id"], "client": pay.client, "client_name": CLIENTS[pay.client][0],
            "beneficiary": pay.creditor.name,
            "amount": str(pay.amount), "currency": pay.currency.value,
            "disposition": p["disposition"], "code": p["code"], "reason": p["reason"],
            "actor": p["actor"], "rail": p["rail"],
        })  # fmt: skip
    return {
        "as_of_utc": lab.clock.now.isoformat(),
        "decisions": rows,
        "intents": len(lab.release.intents()),
        "sent": len(lab.sent()),
        "halted": lab.release.halted(),
        "screening_list": lab.watchlist.version,
    }


def cases(engine: ReservationEngine, labels: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    """Open cases: payments sent whose outcome is unknown. From the reservation records."""
    out = []
    for r in engine.reservations():
        if r["status"] != ReservationStatus.UNRESOLVED.value:
            continue
        key = r["reservation_id"].removeprefix("RSV-")
        out.append({
            "case_id": f"CASE-{key}", "payment_id": r["payment_id"], "group_id": r["group_id"],
            "amount": r["amount"], "currency": r["currency"],
            "beneficiary": labels.get(key, {}).get("beneficiary", r["beneficiary_id"]),
            "instructed_at": r["created_at"], "status": r["status"],
            "owner": _person("P-ALICE"),
            "known": "Sent; no confirmation of settlement yet. The funds stay reserved.",
            "next": "Payments operations is tracing it with the clearing bank. It will not be "
                    "resent while the outcome is unknown.",
        })  # fmt: skip
    return out


def people() -> list[dict[str, Any]]:
    return [
        {"id": pid, **info, "approve_for": sorted(DIRECTORY.approve_for.get(pid, frozenset()))}
        for pid, info in DIRECTORY.names.items()
    ]


def dictionary() -> list[dict[str, str]]:
    doc = json.loads((DEFAULT_DATA_DIR / "dictionary.json").read_text(encoding="utf-8"))
    return list(doc["terms"])


def readiness(clock: Clock) -> list[dict[str, Any]]:
    doc = json.loads((DEFAULT_DATA_DIR / "readiness.json").read_text(encoding="utf-8"))
    unsourced = sorted(
        w.id for w in clock.windows.values() if w.status in ("SYNTHETIC", "UNVERIFIED")
    )
    out = []
    for g in doc["gaps"]:
        detail = g["detail"]
        if g["windows_from_clock"]:
            detail += f" Not yet sourced: {', '.join(unsourced)}."
        out.append({"title": g["title"], "detail": detail, "owner": _person(g["owner"])})
    unverified = sorted(w.id for w in clock.windows.values() if w.status == "UNVERIFIED")
    for w in unverified:
        out.insert(0, {"title": f"{w} window unverified",
                       "detail": f"Routes through {w} resolve to UNRESOLVED, and decisions resting "
                                 "on it are frozen.", "owner": _person("P-CARA")})  # fmt: skip
    return out


def forecasting() -> dict[str, Any]:
    """ORDERS 10 and 11: Orvane's FX forecasts, their published accuracy, the cash an
    interval releases and the payroll chains, from the same engine the commands run."""
    from permutatio.forecast import History, PayrollRegister, top_drivers
    from permutatio.fx import FxBook, FxDesk
    from permutatio.fx_forecast import apply, build_run, publication, reserves
    from permutatio.model_risk import ModelRecord, ModelRisk
    from permutatio.payroll_chain import orvane_fundings, payroll_chain

    store, people_ = EventStore(":memory:"), Directory.load()
    book = FxBook.load()
    risk = ModelRisk(store, people_, ModelRecord.load(book.policy.model_id))
    risk.validate(
        "orvane.mrm",
        risk.record.spec_digest,
        "Backtests, both interval methods and the scheduled split reviewed.",
        NOW,
    )
    payroll = PayrollRegister.load()
    run = build_run(book, History.load(), payroll, risk, NOW)
    desk = FxDesk(store, people_, apply(book, run))
    desk.propose_all("agent.fx")
    rec = risk.record
    name = lambda pid: people_.names[pid]["name"]  # noqa: E731
    states: dict[str, int] = {}
    for u in run.status.values():
        states[u.state.value] = states.get(u.state.value, 0) + 1
    ahead = [
        {"series": f.series, "entity": f.entity, "currency": f.currency, "item": f.item,
         "month": f.month, "point": str(f.point), "low": None if f.low is None else str(f.low),
         "high": None if f.high is None else str(f.high), "model": f.model,
         "scheduled": str(f.scheduled), "state": run.unit(f).state.value,
         "drivers": [[n, str(v)] for n, v in top_drivers(f)]}
        for f in run.forecasts if f.months_out == 1
    ]  # fmt: skip
    chains = []
    for r in payroll.runs if payroll else ():
        if r.month > "2027-04":
            continue
        res = payroll_chain(desk, run, r.run_id, orvane_fundings(), NOW)
        chains.append({"run_id": r.run_id, "entity": r.entity, "currency": r.currency,
                       "amount": str(r.amount), "pay_date": r.pay_date.isoformat(),
                       "status": res.status,
                       "steps": [{"name": st.name, "status": st.status, "detail": st.detail}
                                 for st in res.steps]})  # fmt: skip
    return {
        "model": {"id": rec.id, "version": rec.version, "digest": rec.spec_digest,
                  "owner": name(rec.owner), "developer": name(rec.developer),
                  "validator": name(sorted(rec.validators)[0]), "limits": list(rec.limits),
                  "min_sample": rec.monitoring.min_sample,
                  "tolerance": str(rec.monitoring.tolerance)},
        "states": states,
        "published": publication(run),
        "ahead": ahead,
        "reserves": reserves(run, book.policy.naive_buffer_ratio),
        "chains": chains,
    }  # fmt: skip


def cash_day() -> dict[str, Any]:
    """ORDER 12: the daily sweep-buffer model and the day's entry-level reconciliation, for
    the bank's operator view. Same engine as ``permutatio cash-day``."""
    from datetime import timedelta

    from permutatio import daily, recon
    from permutatio.decisions import DecisionRegister
    from permutatio.model_risk import ModelRecord, ModelRisk

    store, people_ = EventStore(":memory:"), Directory.load()
    risk = ModelRisk(store, people_, ModelRecord.load("SIM-MDL-DLY-001"),
                     DecisionRegister(store, people_), code_digest=daily.daily_digest,
                     agent="agent.liquidity")  # fmt: skip
    risk.validate("bank.mrm", risk.record.spec_digest, "Backtest and holdout reviewed.", NOW)
    r = daily.run(daily.generate())
    fresh = NOW - timedelta(hours=1)
    srcs: dict[str, Any] = {k: fresh for k in ("payroll", "tax", "fx_funding", "erp_actuals")}
    fc, st = daily.sweep_input(r, risk, srcs, NOW)
    nd, e, p = daily.next_day(r), daily.economics(r), r.promotion
    assert p is not None
    noon, eod = recon.run_day(recon.synthetic_day())
    rec = risk.record
    return {
        "model": {"id": rec.id, "version": rec.version, "digest": rec.spec_digest,
                  "owner": people_.names[rec.owner]["name"],
                  "validator": people_.names[sorted(rec.validators)[0]]["name"]},
        "unit": {**daily.summary(r), "state": st.state.value, "reason": st.reason,
                 "sizes": fc is not None},
        "promotion": {"decision": p.decision, "why": p.reason, "held_out": list(p.held_out),
                      "metric": p.metric, "champion_error": str(p.champion_error),
                      "challenger_error": str(p.challenger_error),
                      "champion_shortfalls": p.champion_shortfalls,
                      "challenger_shortfalls": p.challenger_shortfalls},
        "next_day": {"day": nd.day.isoformat(), "point": str(nd.point), "keep": str(nd.upper)},
        "economics": {"naive": str(e.naive_buffer), "interval": str(e.interval_buffer),
                      "released": str(e.released), "shortfall_days": e.shortfall_days,
                      "cost": str(e.shortfall_cost), "yield": str(e.extra_yield),
                      "ratio": None if e.ratio is None else str(e.ratio), "passes": e.passes_d14},
        "recon": [{"channel": x.channel, "as_of": x.as_of, "matched": len(x.matched),
                   "pending": len(x.pending), "rate": str(x.match_rate),
                   "by_reference": str(x.by_reference),
                   "breaks": [{"kind": b.kind.value, "ref": b.ref, "detail": b.detail,
                               "owner": b.owner} for b in x.breaks]}
                  for x in (noon, eod)],
        "recon_all": recon_all(),
        "intraday": intraday_block(NOW),
        "weekend": weekend_block(),
        "escrow": escrow_block(),
    }  # fmt: skip


def recon_all() -> dict[str, Any]:
    """ORDER 13: every account reconciled, each against its own outside record."""
    from permutatio import recon

    rs = recon.reconcile_all()
    rows = []
    for r in rs:
        a = r.account
        rows.append(
            {
                "account": a.account,
                "currency": a.currency,
                "holder": a.holder,
                "side": a.side,
                "against": a.against,
                "owner": a.owner,
                "matched": len(r.eod.matched),
                "rate": str(r.eod.match_rate),
                "noon_rate": str(r.noon.match_rate),
                "pending_noon": len(r.noon.pending),
                "by_reference": str(r.eod.by_reference),
                "schema_valid": r.schema_valid,
                "breaks": [
                    {"when": w, "kind": b.kind.value, "ref": b.ref, "detail": b.detail}
                    for w, x in (("noon", r.noon), ("end of day", r.eod))
                    for b in x.breaks
                ],
            }
        )
    return {
        "day": rs[0].day.day.isoformat(),
        "overall": str(recon.overall_rate(rs)),
        "accounts": rows,
    }


def escrow_block() -> dict[str, Any]:
    """ORDER 15: one conditional hold released on attestation, the same hold blocked when the
    payee is designated during it, and the four-way comparison."""
    from datetime import timedelta

    from permutatio import escrow
    from permutatio.screening import Entry, Watchlist

    case = escrow.EscrowCase.load()
    t = case.terms
    day45 = t.opens + timedelta(days=45)
    ev = "sha256:" + "0" * 64

    def book() -> escrow.EscrowBook:
        return escrow.EscrowBook(
            EventStore(":memory:"),
            Directory.load(),
            Watchlist.load(),
            insurance_limit=case.insurance_limit,
        )

    b = book()
    b.open("orvane.moreau", t, t.opens)
    b.attest("harbor.title", t.id, t.condition_id, ev, day45)
    done = b.release("bank.escrow", t.id, day45)
    wl = Watchlist.load()
    b2 = book()
    b2.open("orvane.moreau", t, t.opens)
    b2.attest("harbor.title", t.id, t.condition_id, ev, day45)
    b2.watchlist = Watchlist(
        wl.version + "-DAY20",
        wl.entries
        + (Entry(t.payee.party, t.payee.name, "SIM-LIST-A", "designated during the hold"),),
    )
    blocked = b2.release("bank.escrow", t.id, day45)
    rec = b2.decisions.records()[0]
    ins, unins = escrow.insurance(t.amount, case.insurance_limit)
    return {
        "hold": {
            "id": t.id,
            "amount": str(t.amount),
            "payer": t.payer.name,
            "payee": t.payee.name,
            "condition": t.condition,
            "attestor": t.attestor,
            "rate": str(t.rate),
            "day_count": t.day_count,
            "interest_to": t.interest_to,
            "insured": str(ins),
            "uninsured": str(unins),
            "client_limit": str(t.client_uninsured_limit),
        },
        "released": {
            "at": day45.strftime("%a %d %b"),
            "principal": str(done.principal),
            "interest": str(done.interest),
            "interest_to": done.interest_to,
        },
        "blocked": {
            "status": blocked.status,
            "decision": rec.decision_id,
            "owner": rec.owner,
            "due": rec.due_utc.strftime("%d %b %Y") if rec.due_utc else None,
        },
        "compare": [
            {
                "label": r.label,
                "rate": str(r.rate),
                "interest": str(r.interest),
                "insured": str(r.insured),
                "release": r.release,
                "credit": r.credit,
            }
            for r in escrow.compare(case)
        ],
    }


def weekend_block() -> dict[str, Any]:
    """ORDER 14: the same account carried across a weekend, planned on Friday morning."""
    from dataclasses import replace

    from permutatio import weekend
    from permutatio.sweeps import FundRegister

    p = weekend.plan()
    c = p.case
    hyp = weekend.plan(replace(c, allow_hypothetical=True))
    funds = FundRegister.load()
    days: dict[str, dict[str, Any]] = {}
    for h in p.hours:
        k = h.at.strftime("%a %d %b")
        d = days.setdefault(
            k,
            {
                "day": k,
                "open": h.business_day,
                "without": str(h.without_plan),
                "with": str(h.with_plan),
            },
        )
        if h.without_plan < Decimal(d["without"]):
            d["without"] = str(h.without_plan)
        if h.with_plan < Decimal(d["with"]):
            d["with"] = str(h.with_plan)
    return {
        "planned": c.plan_at.strftime("%a %d %b %H:%M"),
        "opening": str(c.opening),
        "holdings": {k: str(v) for k, v in c.holdings.items()},
        "source_fund": c.source_fund,
        "locked_until": p.locked_until.strftime("%a %H:%M") if p.locked_until else None,
        "gap": str(p.gap),
        "park": p.park,
        "park_why": p.park_why,
        "status": p.status,
        "lowest_without": str(p.lowest_without),
        "lowest_with": str(p.lowest_with),
        "costs": {k: str(v) for k, v in p.costs.items()},
        "terms": {
            fid: {
                "basis": funds.funds[fid].terms_basis or "UNSOURCED",
                "source": funds.funds[fid].terms_source,
            }
            for fid in (c.source_fund, c.weekend_fund)
        },
        "what_if": {
            "label": "HYPOTHETICAL: no fund read offers continuous redemption into deposit tokens",
            "fund": c.weekend_fund,
            "gap": str(hyp.gap),
            "park": hyp.park,
            "cost": str(hyp.costs["park_in_onchain_fund"]),
        },
        "payments": [
            {
                "id": s.obligation.id,
                "what": s.obligation.what,
                "amount": str(s.obligation.amount),
                "due": s.obligation.due.strftime("%a %H:%M"),
                "at": s.at.strftime("%a %H:%M"),
                "rail": s.rail,
                "on_time": s.on_time,
                "why": s.reason,
            }
            for s in p.scheduled
        ],
        "instructions": [
            {
                "at": i.at.strftime("%a %H:%M"),
                "action": i.action,
                "fund": i.fund,
                "amount": str(i.amount),
                "lands": i.lands.strftime("%a %H:%M") if i.lands else None,
            }
            for i in p.instructions
        ],
        "days": list(days.values()),
    }


def intraday_block(now: datetime) -> dict[str, Any]:
    """ORDER 13: Orvane's dollar account hour by hour, under its own model record."""
    from datetime import timedelta

    from permutatio import intraday
    from permutatio.decisions import DecisionRegister
    from permutatio.model_risk import ModelRecord, ModelRisk

    store, people_ = EventStore(":memory:"), Directory.load()
    risk = ModelRisk(
        store,
        people_,
        ModelRecord.load("SIM-MDL-IDY-001"),
        DecisionRegister(store, people_),
        code_digest=intraday.intraday_digest,
        agent="agent.liquidity",
    )
    risk.validate("bank.mrm", risk.record.spec_digest, "Hourly bounds reviewed.", now)
    r = intraday.run()
    fresh = now - timedelta(hours=1)
    srcs: dict[str, Any] = {k: fresh for k in ("payroll", "tax", "fx_funding", "erp_actuals")}
    st = risk.status(r.scores[r.in_use], srcs, now)
    pl = intraday.plan(r)
    what, why = intraday.apply_plan(pl, st)
    return {
        "model": {"id": risk.record.id, "version": risk.record.version},
        "unit": {**intraday.summary(r), "state": st.state.value},
        "promotion": {"decision": r.promotion.decision, "why": r.promotion.reason},
        "day": pl.day.isoformat(),
        "opening": str(pl.opening),
        "hours": [
            {
                "hour": h.hour,
                "receipts": str(h.receipts),
                "payments": str(h.payments),
                "known": str(h.known),
                "expected": str(h.expected),
                "low": str(h.low),
            }
            for h in pl.hours
        ],
        "trough_hour": pl.trough_hour,
        "trough_low": str(pl.trough_low),
        "first_negative": pl.first_negative,
        "needed": str(pl.needed),
        "action": pl.action,
        "redemption_hour": intraday.REDEMPTION_HOUR,
        "keep_cost": str(pl.keep_cost),
        "facility_cost": str(pl.facility_cost),
        "applied": what,
        "applied_why": why,
    }


def agent_control(now: datetime) -> dict[str, Any]:
    """The agent control plane as the event store records it (ORDER PERMUTATIO-47).

    Read only. Agents, alerts, notices, key rotations and quarantines are read through the
    query layer's views, the registry replica and the notice board, from one demo day's
    events. Nothing is decided here and nothing is typed: a status, a due time or an overdue
    flag is what the registered code computed. No key and no secret is copied, only the
    version, the age and who generated and who holds it.
    """
    from permutatio import query
    from permutatio.alert_policy import AlertPolicy
    from permutatio.key_policy import KeyPolicy
    from permutatio.notices import NoticeBoard
    from permutatio.registry_replica import RegistryReplica
    from permutatio.release import RuleRegister

    reasons = RuleRegister.load().reasons
    lab = query.demo_day()
    events = lab.store.events()
    session = query.QuerySession.snapshot(lab.store, as_of=now)
    replica = RegistryReplica.from_events(events)
    policy = KeyPolicy.load()

    def rows(sql: str) -> list[dict[str, Any]]:
        result = session.run(sql)
        return [dict(zip(result.columns, row, strict=True)) for row in result.rows]

    quarantined = {r["instance"]: r for r in rows("SELECT * FROM v_agent_quarantines ORDER BY seq")}
    agents: list[dict[str, Any]] = []
    for a in rows("SELECT * FROM v_agents ORDER BY seq"):
        known = replica.agent(a["instance"])
        key = None
        if a["keyed"] and known is not None and known.key_since is not None:
            key = {
                "version": known.key_version,
                "since": known.key_since.isoformat(),
                "due": (known.key_since + policy.cryptoperiod).isoformat(),
                "rotations": known.key_rotations,
            }
        q = quarantined.get(a["instance"])
        agents.append(
            {
                "instance": a["instance"],
                "role": a["role"],
                "principal": a["principal"],
                "status": a["status_as_of"],
                "expires": a["expires"],
                "tools": json.loads(a["mandate_tools"] or "[]"),
                "autonomy": a["autonomy"],
                "disabled_by": a["disabled_by"],
                "quarantined_at": q["at"] if q else None,
                "quarantine_reason": q["reason_id"] if q else None,
                "quarantine_reason_text": reasons[q["reason_id"]].template if q else None,
                "key": key,
            }
        )
    alerts = [
        {**r, "rule_codes": json.loads(r["rule_codes"] or "[]")}
        for r in rows("SELECT * FROM v_agent_alerts ORDER BY seq")
    ]
    notices = []
    for n in NoticeBoard.from_events(events).all():
        acknowledged = n.acknowledged_by is not None
        notices.append(
            {
                "seq": n.seq,
                "kind": n.kind,
                "alert_id": n.alert_id,
                "severity": n.severity,
                "recipient": n.to,
                "instance": n.instance,
                "subject": n.subject,
                "raised_at": n.raised_at.isoformat(),
                "due": n.due.isoformat(),
                "state": n.state(now),
                "overdue": (not acknowledged) and now > n.due,
                "late": acknowledged and n.state(now) == "ACKNOWLEDGED LATE",
                "acknowledged_by": n.acknowledged_by,
                "acknowledged_at": n.acknowledged_at.isoformat() if n.acknowledged_at else None,
            }
        )
    escalations = {r["notice"]: r for r in rows("SELECT * FROM v_notice_escalations ORDER BY seq")}
    for n in notices:
        e = escalations.get(n["seq"])
        n["escalated_to"] = e["escalated_to"] if e else None
        n["escalated_at"] = e["escalated_at"] if e else None
    lifts = [
        {**r, "approvers": json.loads(r["approvers"] or "[]")}
        for r in rows("SELECT * FROM v_quarantine_lifts ORDER BY seq")
    ]
    approvals = [
        {k: r[k] for k in ("action", "subject", "approver", "valid_from", "valid_to", "used_at")}
        | {"within_window": bool(r["within_window"])}
        for r in rows("SELECT * FROM v_authority ORDER BY seq")
    ]
    rotations = [
        {**r, "approved_by": json.loads(r["approved_by"]) if r["approved_by"] else None}
        for r in rows("SELECT * FROM v_key_rotations ORDER BY seq")
    ]
    return {
        "as_of_utc": now.isoformat(),
        "agents": agents,
        "alerts": alerts,
        "notices": notices,
        "rotations": rotations,
        "quarantine_lifts": lifts,
        "approvals": approvals,
        "policy": {
            "cryptoperiod_days": policy.cryptoperiod.days,
            "overlap_seconds": int(policy.overlap.total_seconds()),
            "acknowledge_within_seconds": {
                k: int(v.total_seconds()) for k, v in AlertPolicy.load().acknowledge_within.items()
            },
        },
        "counts": {
            "agents": len(agents),
            "quarantined_ever": len(quarantined),
            "revoked": sum(1 for a in agents if a["status"] == "revoked"),
            "alerts": len(alerts),
            "open_notices": sum(1 for n in notices if n["acknowledged_by"] is None),
            "late_acknowledged": sum(1 for n in notices if n["late"]),
            "overdue_notices": sum(1 for n in notices if n["overdue"]),
            "keyed": sum(1 for a in agents if a["key"]),
            "rotations": len(rotations),
            "escalated_notices": sum(1 for n in notices if n["escalated_to"]),
            "quarantine_lifts": len(lifts),
            "approvals_used": len(approvals),
        },
    }


def build() -> dict[str, Any]:
    refdata = load_reference_data()
    store = EventStore(":memory:")
    ledger = Ledger(store, refdata)
    for acct_id, entity, kind, ccy, owner in ACCOUNTS:
        ledger.open_account(Account(acct_id, entity, kind, ccy, owner), f"open:{acct_id}")
    for dda, (cb, amount) in FUNDING.items():
        ledger.post(
            [
                Posting(cb, PositionState.SETTLED_CASH, amount),
                Posting(dda, PositionState.SETTLED_CASH, -amount),
            ],
            f"fund:{dda}",
            "synthetic opening deposit",
        )
    # Brightwell also holds tokenized deposit units in transfer and a fund redemption pending.
    ledger.post(
        [
            Posting("SIM-SUS-NA-USD", PositionState.SETTLED_CASH, D("750000.00")),
            Posting("SIM-DDA-BRIGHTWELL-USD", PositionState.TOKEN_TRANSFER, D("-750000.00")),
        ],
        "brightwell:token",
        "tokenized deposit transfer in progress",
    )
    ledger.post(
        [
            Posting("SIM-SUS-NA-USD", PositionState.SETTLED_CASH, D("1200000.00")),
            Posting("SIM-DDA-BRIGHTWELL-USD", PositionState.REDEMPTION_PENDING, D("-1200000.00")),
        ],
        "brightwell:redemption",
        "government money market fund redemption pending",
    )

    # Orvane: a government fund redemption on its way back, and tokenized deposits in transfer.
    ledger.open_account(
        Account("SIM-SUS-EU-EUR", "TB-EU", AccountType.SUSPENSE, Currency.EUR, "TB-EU"),
        "open:SIM-SUS-EU-EUR",
    )
    ledger.post(
        [
            Posting("SIM-SUS-NA-USD", PositionState.SETTLED_CASH, D("5000000.00")),
            Posting("SIM-DDA-ORVANE-US-USD", PositionState.REDEMPTION_PENDING, D("-5000000.00")),
        ],
        "orvane:redemption",
        "government money market fund redemption pending",
    )
    ledger.post(
        [
            Posting("SIM-SUS-EU-EUR", PositionState.SETTLED_CASH, D("2000000.00")),
            Posting("SIM-DDA-ORVANE-DE-EUR", PositionState.TOKEN_TRANSFER, D("-2000000.00")),
        ],
        "orvane:token",
        "tokenized deposit transfer in progress",
    )

    engine = ReservationEngine(store, ledger, refdata)
    labels: dict[str, dict[str, str]] = {}
    decisions: list[dict[str, Any]] = []
    for key, client, account, amount, ccy, ben, creditor, authority, approval, label in REQUESTS:
        request = ReservationRequest(
            request_key=key,
            payment_id=f"PAY-{key}",
            obligation_id=f"OBL-{key}",
            client_id=client,
            debit_account_id=account,
            beneficiary_id=ben,
            underlying_debtor=client,
            underlying_creditor=ben,
            amount=Money(D(amount), ccy),
            authority=authority,
            approval_ref=approval,
        )
        who, minutes = ENTERED[key]
        entered_at = NOW - timedelta(minutes=minutes)
        # AN-001's rate is 22 minutes old when it is decided: the stale-rate refusal.
        rate_time = entered_at - timedelta(minutes=22 if key == "AN-001" else 2)
        decision = engine.reserve(
            request, RateQuote(ccy, RATES[ccy], rate_time, "SYNTHETIC-REF"), entered_at
        )
        labels[key] = {"beneficiary": creditor, "memo": label}
        decisions.append(
            {
                "key": key,
                "payment_id": request.payment_id,
                "client_id": client,
                "group_id": refdata.group_of(client),
                "account": account,
                "currency": ccy.value,
                "amount": amount,
                "beneficiary": creditor,
                "memo": label,
                "authority": authority.value,
                "outcome": decision.outcome.value,
                "reasons": list(decision.reasons),
                "usd_equivalent": decision.usd_equivalent,
                "matched": list(decision.matched_reservations),
                "measures": dict(decision.measures),
                "entered_at": entered_at.isoformat(),
                "entered_by": DIRECTORY.person(who),
            }
        )

    # Move some reservations along their lifecycle. Settlement postings arrive with the
    # rails order, so nothing is marked SETTLED here: a settled payment would otherwise
    # still show as reserved on the ledger.
    engine.transition("RSV-BW-001", ReservationStatus.IN_FLIGHT, "bw1:flight")
    engine.transition("RSV-OR-001", ReservationStatus.IN_FLIGHT, "or1:flight")
    engine.transition("RSV-OR-001", ReservationStatus.UNRESOLVED, "or1:unresolved")

    states = [s for s in PositionState]
    balances = []
    for acct_id, entity, kind, ccy, owner in ACCOUNTS:
        if kind is not AccountType.CLIENT_DDA:
            continue
        row = {
            "account": acct_id,
            "entity": entity,
            "currency": ccy.value,
            "owner": owner,
            "group_id": refdata.group_of(owner),
        }
        row["states"] = {s.value: str(ledger.balance(acct_id, s)) for s in states}
        row["available"] = str(ledger.available(acct_id))
        balances.append(row)

    reservations = []
    for r in engine.reservations():
        key = r["reservation_id"].removeprefix("RSV-")
        reservations.append({**r, **labels.get(key, {})})

    clock = Clock()
    routes = []
    for name, group_id, windows, value_date in ROUTES:
        result = clock.route_status([Leg(w, value_date) for w in windows], NOW)
        routes.append(
            {
                "name": name,
                "group_id": group_id,
                "status": result.status.value,
                "legs": [
                    {
                        "window": leg.window_id,
                        "status": leg.status.value,
                        "reason": leg.reason,
                        "deadline_utc": leg.deadline_utc.isoformat() if leg.deadline_utc else None,
                    }
                    for leg in result.legs
                ],
            }
        )

    groups = {}
    for gid, g in refdata.groups.items():
        seg = g["segment"]
        lim = refdata.limits.segments[seg]
        used = sum(D(r["usd_equivalent"]) for r in engine.active() if r["group_id"] == gid)
        groups[gid] = {
            "name": g["name"],
            "segment": seg,
            "ceiling_usd": str(lim.per_payment_ceiling_usd),
            "limit_usd": str(lim.group_outstanding_limit_usd),
            "used_usd": str(used),
            "unattended": lim.unattended_release_enabled,
        }

    liquidity = []
    for ccy, modelled in refdata.liquidity.items():
        cap = min(
            modelled * refdata.limits.intraday_liquidity_share,
            refdata.limits.platform_cap_usd / RATES[ccy],
        )
        used = sum(D(r["amount"]) for r in engine.active() if r["currency"] == ccy.value)
        liquidity.append(
            {
                "currency": ccy.value,
                "modelled": str(modelled),
                "cap": str(cap.quantize(D("0.01"))),
                "used": str(used),
            }
        )

    queue = decision_queue(store, decisions, routes)
    return {
        "marker": SIMULATOR_MARKER,
        "engine_version": __version__,
        "as_of_utc": NOW.isoformat(),
        "event_seq": store.events()[-1].seq,
        "reference_versions": dict(refdata.versions),
        "balances": balances,
        "decisions": decisions,
        "reservations": reservations,
        "routes": routes,
        "groups": groups,
        "liquidity": liquidity,
        "where": where_did_it_stop(),
        "queue": queue,
        "release": release_morning(),
        "cases": cases(engine, labels),
        "people": people(),
        "dictionary": dictionary(),
        "readiness": readiness(clock),
        "agent_control": agent_control(NOW),
        "forecasting": forecasting(),
        "cash_day": cash_day(),
    }


CLIENT_GROUP = "SIM-GRP-ORVANE"
CLIENT_VIEWER = "P-ORV-TREAS"
"""The person ATRIUM is drawn for: Orvane's group treasury approver."""
CLIENT_OUT = OUT.parent / "client-orvane.js"


def client_view(snapshot: dict[str, Any], group: str = CLIENT_GROUP) -> dict[str, Any]:
    """What one client is entitled to see (ORDER 1H, H8): its own records, nothing else.

    No other group's balances, decisions, reservations or limits; no bank-wide
    liquidity. Built from the same engine run as the operator view.
    """
    return {
        "marker": snapshot["marker"],
        "audience": f"client:{group}",
        "engine_version": snapshot["engine_version"],
        "as_of_utc": snapshot["as_of_utc"],
        "event_seq": snapshot["event_seq"],
        "balances": [b for b in snapshot["balances"] if b["group_id"] == group],
        "decisions": [d for d in snapshot["decisions"] if d["group_id"] == group],
        "reservations": [r for r in snapshot["reservations"] if r["group_id"] == group],
        "routes": [r for r in snapshot["routes"] if r["group_id"] == group],
        "groups": {group: snapshot["groups"][group]},
        "cases": [c for c in snapshot["cases"] if c["group_id"] == group],
        "people": [p for p in snapshot["people"] if p["org"] == snapshot["groups"][group]["name"]],
        "viewer": CLIENT_VIEWER,
        "dictionary": [d for d in snapshot["dictionary"] if not d.get("operator_only")],
        "forecasting": snapshot.get("forecasting") if group == "SIM-GRP-ORVANE" else None,
    }


def _write(path: Path, data: dict[str, Any]) -> None:
    body = json.dumps(data, indent=1, sort_keys=True)
    path.write_text(
        f"// {SIMULATOR_MARKER}\n// Generated by scripts/export_snapshot.py. Do not edit by hand.\n"
        f"window.SNAPSHOT = {body};\n",
        encoding="utf-8",
    )


def main() -> None:
    snapshot = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    _write(OUT, {**snapshot, "audience": "operator"})
    _write(CLIENT_OUT, client_view(snapshot))
    print(f"wrote {OUT.name} and {CLIENT_OUT.name} at event {snapshot['event_seq']}")


if __name__ == "__main__":
    main()
