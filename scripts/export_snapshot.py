"""Run a synthetic demo morning through the PERMUTATIO-0 engine and export a UI snapshot.

The ATRIUM and PRAETORIUM mock-ups read ``ui/data/snapshot.js``. Every balance,
disposition, reason and cut-off status in it is produced by the real ledger,
reservation engine and clock, not typed by hand. Items the engine cannot yet
produce (case histories, decision ages, owners) are listed under ``sample``
and labelled as sample data on screen.

Usage: uv run python scripts/export_snapshot.py
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from permutatio import SIMULATOR_MARKER, __version__
from permutatio.clock import Clock, Leg
from permutatio.ledger import Account, AccountType, EventStore, Ledger, PositionState, Posting
from permutatio.messages.lab import HOPS, SECOND_SUPPLIER, STREET_PARTY, MessageLab
from permutatio.money import Currency, Money
from permutatio.refdata import load_reference_data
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
        rate_time = NOW - timedelta(minutes=22) if key == "AN-001" else NOW - timedelta(minutes=2)
        decision = engine.reserve(
            request, RateQuote(ccy, RATES[ccy], rate_time, "SYNTHETIC-REF"), NOW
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
        "sample": {
            "note": "Sample data for screens the engine does not drive yet: "
            "cases, decision ages, owners.",
        },
    }


CLIENT_GROUP = "SIM-GRP-ORVANE"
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
        "sample": snapshot["sample"],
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
