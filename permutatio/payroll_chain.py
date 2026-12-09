"""One chain from a payroll date to the cash that pays it (ORDER PERMUTATIO-10, gap 5).

Payroll paid in a foreign currency is an FX exposure with a fixed date, a known amount and
a funding cut-off. The chain checks each link in order, and a broken link stops what
depends on it:

1. **Payroll file.** The register must have landed, be fresh and hold the approved run. A
   missing or stale file stops the whole chain (a critical source, rule B16): no exposure,
   no hedge and no funding is built on a payroll that is not there.
2. **Cut-off.** The funding cut-off must still be ahead.
3. **Exposure.** The run's amount must be the exposure in the FX book.
4. **Forecast.** A run in the register is a known amount; the months after it are
   forecast by the model, under its own status.
5. **Hedge.** Order 8's desk does the hedging, with every one of its controls. The chain
   only reads what the desk recorded: a trade, or a proposal still waiting for a person. A
   forward must settle on or before the funding cut-off.
6. **Funding.** The functional currency needed (the forward at its rate, the rest at spot)
   must be in the account before the cut-off. The sweep engine decides whether settled cash
   covers it or a redemption is needed, and whether that redemption settles in time.

The chain decides nothing a person must decide. It reports what is ready, what waits, and
what has stopped, and hands a stop to a person.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from permutatio.clock import Clock
from permutatio.decisions import DecisionRecord, DecisionRegister
from permutatio.decisions import Kind as DecisionKind
from permutatio.fx import FxDesk, Proposal, exposures
from permutatio.fx_forecast import ForecastRun
from permutatio.rails import Disposition
from permutatio.sweeps import Action, Forecast, FundRegister, SweepAgreement, plan

D = Decimal
PASS, HOLD, STOP = "PASS", "HOLD", "STOP"


@dataclass(frozen=True)
class Step:
    name: str
    status: str
    detail: str


@dataclass(frozen=True)
class Funding:
    """The sweep the entity's functional currency is funded from."""

    agreement: SweepAgreement
    funds: FundRegister
    settled_cash: Decimal
    holdings: dict[str, Decimal]
    clock: Clock


@dataclass(frozen=True)
class ChainResult:
    run_id: str
    steps: tuple[Step, ...]
    decision: str | None = None

    @property
    def status(self) -> str:
        states = {s.status for s in self.steps}
        return STOP if STOP in states else HOLD if HOLD in states else PASS


def _stop(run_id: str, steps: list[Step], why: str, now: datetime,
          register: DecisionRegister | None, owner: str) -> ChainResult:  # fmt: skip
    steps.append(Step("Payroll file", STOP, why))
    did = None
    if register is not None:
        did = f"PAY-{run_id}"
        register.raise_decision("agent.fx", DecisionRecord(
            did, f"Payroll chain stopped for {run_id}: {why}", DecisionKind.PAYMENT, now,
            "agent.fx", owner, (f"payroll:{run_id}",),
            (("A", "Obtain the payroll file from the provider and rerun the chain"),
             ("B", "Fund the last approved amount by hand, with a person's approval")),
            "A", "agent.fx", "Nothing is hedged or funded on a payroll the bank cannot see.",
            "Staff are paid late if the file does not arrive before the funding cut-off.",
        ))  # fmt: skip
    return ChainResult(run_id, tuple(steps), did)


def payroll_chain(
    desk: FxDesk,
    run: ForecastRun,
    run_id: str,
    funding: Funding | Sequence[Funding] | None,
    now: datetime,
    register: DecisionRegister | None = None,
) -> ChainResult:
    """Check one payroll run from file to funding. Pure reads apart from a stop's decision."""
    owner = desk.book.policy.approved_by
    steps: list[Step] = []
    if run.payroll is None or run.payroll_problem:
        return _stop(run_id, steps, run.payroll_problem or "no payroll register", now, register,
                     owner)  # fmt: skip
    r = next((x for x in run.payroll.runs if x.run_id == run_id), None)
    if r is None:
        return _stop(run_id, steps, f"{run_id} is not in the payroll register", now, register,
                     owner)  # fmt: skip
    if r.status != "APPROVED":
        return _stop(run_id, steps, f"{run_id} is {r.status.lower()}, not approved", now,
                     register, owner)  # fmt: skip
    steps.append(Step("Payroll file", PASS, f"{run_id}: {abs(r.amount):,.2f} {r.currency} on "
                      f"{r.pay_date}, approved; register as of {run.payroll.as_of:%d %b %H:%M} "
                      "UTC"))  # fmt: skip
    if now >= r.funding_cutoff:
        steps.append(Step("Cut-off", STOP, f"the funding cut-off {r.funding_cutoff:%d %b %H:%M %Z}"
                          " has passed; escalate to treasury"))  # fmt: skip
        return ChainResult(run_id, tuple(steps))
    left = r.funding_cutoff - now
    steps.append(Step("Cut-off", PASS, f"funding due by {r.funding_cutoff:%d %b %H:%M %Z}, "
                      f"{left.days} days {left.seconds // 3600} hours from now"))  # fmt: skip

    eid = f"FC:{r.entity}:{r.currency}:{r.month}"
    e = next((x for x in exposures(desk.book) if x.exposure_id == eid), None)
    if e is None:
        steps.append(Step("Exposure", STOP, f"the run did not reach the FX book as {eid}"))
        return ChainResult(run_id, tuple(steps))
    if e.amount != r.amount:
        steps.append(Step("Exposure", HOLD, f"the FX book shows {e.amount}, the register "
                          f"{r.amount}; reconcile before hedging"))  # fmt: skip
        return ChainResult(run_id, tuple(steps))
    steps.append(Step("Exposure", PASS, f"{eid}: {e.amount:,.2f} {e.currency} against "
                      f"functional {e.functional}"))  # fmt: skip

    in_register = {x.month for x in run.payroll.runs
                   if x.entity == r.entity and x.currency == r.currency}  # fmt: skip
    later = [
        f
        for f in run.forecasts
        if f.entity == r.entity
        and f.month not in in_register
        and f.currency == r.currency
        and f.kind == "PAYROLL"
        and f.month > r.month
    ]
    if later:
        f0 = later[0]
        u = run.unit(f0)
        nxt = (f"next forecast month {f0.month}: {abs(f0.point):,.0f} by the {f0.model} model, "
               f"unit {u.state.value.lower()}")  # fmt: skip
    else:
        nxt = "no later month forecast"
    steps.append(Step("Forecast", PASS, f"known amount from the register (not forecast); {nxt}"))

    trades = [t for t in desk.trades() if t["exposure_id"] == eid]
    hedged = sum((D(t["notional"]) for t in trades), D(0))
    fwd_cost = sum((D(t["notional"]) * D(t["rate"]) for t in trades), D(0))
    if e.months_out < 1:
        steps.append(Step("Hedge", PASS, "this month's run: no forward this close to the date; "
                          "the amount is bought at spot when funded"))  # fmt: skip
    elif trades:
        late = [t for t in trades if t["value_date"] > r.funding_cutoff.date().isoformat()]
        if late:
            steps.append(Step("Hedge", STOP, f"forward {late[0]['trade_id']} settles "
                              f"{late[0]['value_date']}, after the funding cut-off"))  # fmt: skip
            return ChainResult(run_id, tuple(steps))
        state = "confirmed" if all(desk.confirmed(t["trade_id"]) for t in trades) else (
            "awaiting operations' confirmation")  # fmt: skip
        steps.append(Step("Hedge", PASS if state == "confirmed" else HOLD,
                          f"{hedged:,.0f} {e.currency} forward, {state}; value date "
                          f"{trades[0]['value_date']}"))  # fmt: skip
    else:
        props = [p for p in desk._payloads("FX_PROPOSAL")
                 if Proposal.from_canonical(p["canonical"]).exposure_id == eid]  # fmt: skip
        what = (f"proposal {props[-1]['proposal_id']} waits for the treasurer, accounting's "
                "designation, a trader and operations (order 8)") if props else (
            "no proposal yet")  # fmt: skip
        steps.append(Step("Hedge", HOLD, what))

    mk = desk.book.market
    unhedged = abs(e.amount) - hedged
    need = (fwd_cost + unhedged * mk.cross(e.currency, e.functional)).quantize(D("0.01"))
    pool = [] if funding is None else [funding] if isinstance(funding, Funding) else list(funding)
    funding = next((f for f in pool if f.agreement.currency == e.functional), None)
    if funding is None:
        steps.append(Step("Funding", HOLD, f"{need:,.2f} {e.functional} needed; no sweep "
                          f"agreement in {e.functional}, so treasury operations funds it by "
                          "hand"))  # fmt: skip
        return ChainResult(run_id, tuple(steps))
    fc = Forecast(now, need, need, need, D("0.90"))
    d = plan(funding.agreement, funding.funds, funding.settled_cash, funding.holdings, fc, now,
             funding.clock)  # fmt: skip
    cutoff_day = r.funding_cutoff.date()
    if d.disposition is not Disposition.PASS:
        steps.append(Step("Funding", HOLD, f"{need:,.2f} {e.functional} needed; the sweep engine "
                          f"holds: {'; '.join(d.reasons)}"))  # fmt: skip
    elif d.action is Action.REDEEM:
        slow = [leg for leg in d.legs if leg.settles_on is None or leg.settles_on > cutoff_day]
        if slow:
            steps.append(Step("Funding", HOLD, f"redeem {d.total:,.2f}, but it settles "
                              f"{slow[0].settles_on}, after the cut-off"))  # fmt: skip
        else:
            steps.append(Step("Funding", PASS, f"{need:,.2f} {e.functional} needed: today the "
                              f"sweep engine would redeem {d.total:,.2f} from {d.legs[0].fund}, "
                              f"settling {d.legs[0].settles_on}, before the cut-off; rechecked "
                              "daily until then"))  # fmt: skip
    else:
        steps.append(Step("Funding", PASS, f"{need:,.2f} {e.functional} needed: settled cash "
                          f"{funding.settled_cash:,.2f} covers it above the "
                          f"{funding.agreement.target:,.2f} target"))  # fmt: skip
    return ChainResult(run_id, tuple(steps))


def orvane_fundings(usd_cash: Decimal | None = None,
                    gbp_cash: Decimal | None = None) -> list[Funding]:  # fmt: skip
    """Orvane's two synthetic sweeps: the US parent in dollars and, from ORDER 11, the UK
    entity in sterling, so both payroll chains can be funded through the sweep engine."""
    from permutatio.sweeps import FundRegister

    funds, clock = FundRegister.load(), Clock()
    us = SweepAgreement(
        "SIM-SWP-ORVANE-US", "v1", "SIM-CLI-ORVANE-US", "LMNC", "SIM-DDA-ORVANE-US-USD", "TB-NA",
        "USD", D("2000000"), ("SIM-FUND-TGMF",), D("50000000"), "orvane.moreau", "bank.coverage",
    )  # fmt: skip
    uk = SweepAgreement(
        "SIM-SWP-ORVANE-UK", "v1", "SIM-CLI-ORVANE-UK", "LMNC", "SIM-DDA-ORVANE-UK-GBP", "TB-UK",
        "GBP", D("300000"), ("SIM-FUND-TGLF",), D("20000000"), "orvane.moreau", "bank.coverage",
    )  # fmt: skip
    return [
        Funding(
            us,
            funds,
            D("2500000") if usd_cash is None else usd_cash,
            {"SIM-FUND-TGMF": D("20000000")},
            clock,
        ),
        Funding(
            uk,
            funds,
            D("400000") if gbp_cash is None else gbp_cash,
            {"SIM-FUND-TGLF": D("5000000")},
            clock,
        ),
    ]
