"""Model risk for the forecasting model (ORDER PERMUTATIO-10; charter 8.4 rules 3, 4 and 6;
rule B16; owner decision D13).

* **Inventory.** One record per model: purpose, owner, developer, validators, the exact
  version, its limits and its monitoring parameters (``data/model_inventory.json``). The
  record names the digest of the model as specified in code; if the code changes, the
  record no longer matches and the model is unvalidated until someone signs again.
* **Independent validation.** A validator who did not build the model signs the exact
  version. An agent cannot sign; the developer cannot sign; a signature for another version
  does not count. Until it is signed the model sizes nothing.
* **Monitoring as code (B16, D13).** For each unit (a series at one horizon): the
  over-hedge rate over the window, judged only once the minimum sample exists. Below the
  minimum, the model is advisory. A missing critical source stops it at once; a stale one
  holds it.
* **A breach stops the model.** The stop is recorded, the unit falls back to the capped
  "unreliable" mode of order 8, and a decision record goes to the model's owner. Stopped
  stays stopped until a validator reinstates it after the stated run of clean deadlines.

SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from __future__ import annotations

import calendar
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any

from permutatio.daily import is_holiday
from permutatio.decisions import DecisionRecord, DecisionRegister
from permutatio.decisions import Kind as DecisionKind
from permutatio.errors import PermutatioError
from permutatio.forecast import UnitScore, model_digest
from permutatio.ledger import EventStore
from permutatio.refdata import DEFAULT_DATA_DIR
from permutatio.release import AuthorityError, Directory

D = Decimal


class ModelRiskError(PermutatioError):
    """A model risk action that is not allowed."""


class UnitState(StrEnum):
    ACTIVE = "ACTIVE"
    """Validated, enough sample, inside tolerance: the forecast interval sizes the hedge."""
    ADVISORY = "ADVISORY"
    """Recorded and shown, but below the minimum sample: hedges stay capped."""
    STOPPED = "STOPPED"
    """Breached or lost a critical source: capped, sent to a person, until reinstated."""
    HELD = "HELD"
    """A source is stale: nothing is sized from it until it is fresh."""
    UNVALIDATED = "UNVALIDATED"
    """No independent signature for this exact version: hedges stay capped."""


@dataclass(frozen=True)
class Monitoring:
    tolerance: Decimal
    min_sample: int
    window: int
    reinstatement_clean: int
    critical_sources: tuple[str, ...]
    source_max_age: timedelta
    stress_min_sample: int = 10
    """ORDER 11: the stress subset is judged on its own once it has this many deadlines."""


@dataclass(frozen=True)
class ModelRecord:
    id: str
    name: str
    version: str
    spec_digest: str
    purpose: str
    owner: str
    developer: str
    validators: frozenset[str]
    limits: tuple[str, ...]
    not_for: tuple[str, ...]
    monitoring: Monitoring

    @property
    def version_id(self) -> str:
        return f"{self.id} v{self.version} ({self.spec_digest})"

    @classmethod
    def load(cls, model_id: str, data_dir: Path = DEFAULT_DATA_DIR) -> ModelRecord:
        doc: dict[str, Any] = json.loads(
            (data_dir / "model_inventory.json").read_text(encoding="utf-8")
        )
        m = next((x for x in doc["models"] if x["id"] == model_id), None)
        if m is None:
            raise ModelRiskError(f"{model_id} is not in the model inventory")
        mon = m["monitoring"]
        return cls(
            m["id"], m["name"], m["version"], m["spec_digest"], m["purpose"], m["owner"],
            m["developer"], frozenset(m["validators"]), tuple(m["limits"]), tuple(m["not_for"]),
            Monitoring(D(mon["tolerance"]), int(mon["min_sample"]), int(mon["window"]),
                       int(mon["reinstatement_clean"]), tuple(mon["critical_sources"]),
                       timedelta(hours=int(mon["source_max_age_hours"])),
                       int(mon.get("stress_min_sample", 10))),
        )  # fmt: skip


@dataclass(frozen=True)
class UnitStatus:
    unit: str
    state: UnitState
    reason: str
    sample: int
    shortfall_rate: Decimal
    coverage: Decimal | None
    mape: Decimal
    clean_run: int

    @property
    def sizes(self) -> bool:
        """Only an active unit sizes a hedge from its interval."""
        return self.state is UnitState.ACTIVE


@dataclass
class ModelRisk:
    store: EventStore
    directory: Directory
    record: ModelRecord
    decisions: DecisionRegister | None = None
    raised: list[str] = field(default_factory=list)
    code_digest: Callable[[], str] = model_digest
    agent: str = "agent.fx"
    """ORDER 12: the agent that hands a stop to the model's owner."""
    """ORDER 12: the digest of the model as it stands in code (one per model family)."""

    # -- validation --
    def _person(self, actor: str, allowed: frozenset[str], role: str) -> str:
        if self.directory.is_agent(actor):
            raise AuthorityError(f"agent {actor} cannot act as {role}; people only")
        person = self.directory.person(actor)
        if person is None:
            raise AuthorityError(f"{actor} is not a registered person")
        if person == self.record.developer:
            raise AuthorityError(
                f"{actor} built {self.record.id}; the builder cannot be its {role}"
            )
        if person not in allowed:
            raise AuthorityError(f"{actor} is not a {role} for {self.record.id}")
        return person

    def validate(self, actor: str, spec_digest: str, findings: str, now: datetime) -> None:
        """A validator independent of the developer signs this exact version."""
        person = self._person(actor, self.record.validators, "validator")
        if spec_digest != self.record.spec_digest:
            raise ModelRiskError("the signature is for a different version than the inventory")
        if not findings.strip():
            raise ModelRiskError("a validation without written findings is not a validation")
        self.store.append(
            f"model-validate:{self.record.id}:{spec_digest}", "MODEL_VALIDATION",
            {"model": self.record.id, "version": self.record.version, "spec_digest": spec_digest,
             "by": person, "findings": findings, "at": now.isoformat()},
        )  # fmt: skip

    def validated(self) -> bool:
        if self.record.spec_digest != self.code_digest():
            return False
        return any(e.payload["model"] == self.record.id
                   and e.payload["version"] == self.record.version
                   and e.payload["spec_digest"] == self.record.spec_digest
                   for e in self.store.events("MODEL_VALIDATION"))  # fmt: skip

    # -- stops --
    def _last(self, unit: str) -> dict[str, Any] | None:
        rows = [
            e.payload
            for e in self.store.events("MODEL_STOP") + self.store.events("MODEL_REINSTATED")
            if e.payload["unit"] == unit and e.payload["model"] == self.record.id
        ]
        return max(rows, key=lambda p: p["seq"]) if rows else None

    def stopped(self, unit: str) -> bool:
        last = self._last(unit)
        return bool(last and last["kind"] == "STOP")

    def _seq(self) -> int:
        return len(self.store.events("MODEL_STOP")) + len(self.store.events("MODEL_REINSTATED"))

    def stop(self, unit: str, reason: str, now: datetime) -> None:
        """Record the stop and hand the case to the model's owner. Idempotent while stopped."""
        if self.stopped(unit):
            return
        seq = self._seq()
        self.store.append(f"model-stop:{unit}:{seq}", "MODEL_STOP",
                          {"unit": unit, "model": self.record.id, "kind": "STOP", "seq": seq,
                           "reason": reason, "at": now.isoformat()})  # fmt: skip
        if self.decisions is not None:
            did = f"MDL-{self.record.id[-7:-4]}-{seq + 1:03d}"
            effect = (
                "hedges for this unit stay capped at the unreliable ratio"
                if self.agent == "agent.fx"
                else "automatic sizing for this unit stays off"
            )
            self.decisions.raise_decision(self.agent, DecisionRecord(
                did, f"Forecasting model stopped for {unit}: {reason}", DecisionKind.POLICY, now,
                self.agent, self.record.owner, (f"model-stop:{unit}:{seq}",),
                (("A", f"Keep it stopped; {effect}"),
                 ("B", "Ask model validation to review the breach and the data")),
                "B", self.agent, "A stopped model sizes nothing until a validator reinstates it.",
                f"Until the decision is taken, {effect}.",
            ))  # fmt: skip
            self.raised.append(did)

    def _shadow_run(self, unit: str, score: UnitScore, now: datetime) -> int:
        """Count distinct completed deadlines for this build after its stop and validation."""
        last = self._last(unit)
        if (
            not last
            or last["kind"] != "STOP"
            or unit != f"{score.series}:h{score.horizon}"
            or score.spec_digest != self.record.spec_digest
            or not self.validated()
        ):
            return 0
        signed = max(
            datetime.fromisoformat(e.payload["at"])
            for e in self.store.events("MODEL_VALIDATION")
            if e.payload["model"] == self.record.id
            and e.payload["version"] == self.record.version
            and e.payload["spec_digest"] == score.spec_digest
        )
        since = max(datetime.fromisoformat(last["at"]), signed).date()
        today = now.date()
        deadlines: dict[date, bool] = {}
        monthly = self.record.id == "SIM-MDL-FXF-001"
        for point in score.points:
            try:
                if monthly:
                    origin = date.fromisoformat(point.origin + "-01")
                    target = date.fromisoformat(point.target + "-01")
                    end = target.replace(day=calendar.monthrange(target.year, target.month)[1])
                else:
                    origin = date.fromisoformat(point.origin)
                    end = target = date.fromisoformat(point.target)
            except ValueError:
                return 0
            if point.horizon != score.horizon or origin >= target:
                return 0
            if origin <= since or end >= today:
                continue
            deadlines[end] = deadlines.get(end, True) and not point.shortfall
        clean = 0
        following = None
        for deadline in sorted(deadlines, reverse=True):
            if following is not None:
                if monthly:
                    expected = following.replace(day=1) - timedelta(days=1)
                else:
                    expected = following - timedelta(days=1)
                    while expected.weekday() >= 5 or is_holiday(expected):
                        expected -= timedelta(days=1)
                if expected != deadline:
                    break
            if not deadlines[deadline]:
                break
            clean += 1
            following = deadline
        return clean

    def reinstate(self, actor: str, unit: str, score: UnitScore, now: datetime) -> None:
        """After the stated run of clean deadlines in shadow mode, a validator reinstates."""
        person = self._person(actor, self.record.validators, "validator")
        if not self.stopped(unit):
            raise ModelRiskError(f"{unit} is not stopped")
        need = self.record.monitoring.reinstatement_clean
        clean = self._shadow_run(unit, score, now)
        if clean < need:
            raise ModelRiskError(f"{clean} clean deadlines in shadow mode; "
                                 f"reinstatement needs {need}")  # fmt: skip
        seq = self._seq()
        self.store.append(f"model-reinstate:{unit}:{seq}", "MODEL_REINSTATED",
                          {"unit": unit, "model": self.record.id, "kind": "REINSTATE", "seq": seq,
                           "by": person, "spec_digest": score.spec_digest, "clean_deadlines": clean,
                           "at": now.isoformat()})  # fmt: skip

    # -- the status of one unit --
    def status(self, score: UnitScore, sources: dict[str, datetime | None],
               now: datetime) -> UnitStatus:  # fmt: skip
        """The unit's state under the record's monitoring rules. A breach records a stop."""
        mon = self.record.monitoring
        unit = f"{score.series}:h{score.horizon}"
        rate = score.shortfall_rate(mon.window)

        def st(state: UnitState, reason: str) -> UnitStatus:
            clean = (
                self._shadow_run(unit, score, now)
                if state is UnitState.STOPPED
                else score.clean_run()
            )
            return UnitStatus(
                unit, state, reason, score.sample, rate, score.coverage, score.mape, clean
            )

        if self.record.spec_digest != self.code_digest() or (
            score.spec_digest and score.spec_digest != self.record.spec_digest
        ):
            return st(UnitState.UNVALIDATED, "the model in code is not the version in the "
                      "inventory; it must be validated again")  # fmt: skip
        if not self.validated():
            return st(
                UnitState.UNVALIDATED, f"no independent validation of {self.record.version_id}"
            )
        required = [
            name
            for name in mon.critical_sources
            if not (
                name == "payroll_register"
                and self.record.id == "SIM-MDL-FXF-001"
                and not score.payroll_series
            )
        ]
        for name in required:
            if sources.get(name) is None:
                self.stop(unit, f"critical source {name} is missing (B16)", now)
                return st(UnitState.STOPPED, f"critical source {name} is missing; stopped (B16)")
        if self.stopped(unit):
            clean = self._shadow_run(unit, score, now)
            return st(
                UnitState.STOPPED,
                f"stopped; shadow mode, {clean} of "
                f"{mon.reinstatement_clean} clean deadlines, then a validator decides",
            )
        for name in required:
            at = sources[name]
            if at is not None and (now - at > mon.source_max_age or at > now):
                return st(
                    UnitState.HELD, f"{name} is {now - at} old; the limit is {mon.source_max_age}"
                )
        if score.sample < mon.min_sample:
            return st(UnitState.ADVISORY, f"{score.sample} deadlines backtested; {mon.min_sample} "
                      "needed before the model may size a hedge")  # fmt: skip
        if rate > mon.tolerance:
            reason = (f"over-hedge rate {rate:.1%} over the last {min(mon.window, score.sample)} "
                      f"deadlines exceeds the {mon.tolerance:.0%} tolerance")  # fmt: skip
            self.stop(unit, reason, now)
            return st(UnitState.STOPPED, reason)
        stress = score.stress_points
        if len(stress) >= mon.stress_min_sample and score.stress_rate() > mon.tolerance:
            reason = (f"over-hedge rate {score.stress_rate():.1%} in {len(stress)} stress months "
                      f"(quarter ends, December, short months) exceeds the {mon.tolerance:.0%} "
                      "tolerance (B16)")  # fmt: skip
            self.stop(unit, reason, now)
            return st(UnitState.STOPPED, reason)
        return st(UnitState.ACTIVE, f"validated; over-hedge rate {rate:.1%} on {score.sample} "
                  "deadlines")  # fmt: skip
