"""The refusal alert policy (decision D22, ORDER PERMUTATIO-43).

SIMULATOR, NO REAL MONEY, NOT A BANK.

Charter 8.8 rule 6 says a spike in refused attempts is itself an alert, and gives no numbers.
The numbers live in data/alert_policy.json, each with the basis it rests on. This module loads
them, checks them, and decides which rules a new refusal trips. It sends nothing and
disables nothing: an alert is a record for people (charter 8.9, section 4).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from permutatio.errors import PermutatioError
from permutatio.refdata import DEFAULT_DATA_DIR

SEVERITIES = ("WARN", "HIGH", "CRITICAL")
REARM = ("each", "window")


@dataclass(frozen=True)
class AlertRule:
    id: str
    name: str
    rule_codes: frozenset[str]
    """KYA rule codes counted, or {"*"} for any."""
    count: int
    window: timedelta
    rearm: str
    """each: every refusal at or over the count alerts. window: once, then quiet until the
    window has passed."""
    severity: str
    route: str
    basis: str
    quiet_after_rotation: bool = False
    """True: this rule does not count refusals just after a scheduled key rotation, when a few
    signature refusals are expected (ORDER 45). The any-reason spike still counts them."""

    def counts(self, rule_code: str) -> bool:
        return "*" in self.rule_codes or rule_code in self.rule_codes


@dataclass(frozen=True)
class AlertPolicy:
    rules: tuple[AlertRule, ...]
    version: str = "inline"
    acknowledge_within: Mapping[str, timedelta] = field(
        default_factory=lambda: {
            "CRITICAL": timedelta(minutes=15),
            "HIGH": timedelta(hours=1),
            "WARN": timedelta(hours=4),
        }
    )
    """How long a notice may wait for a person to acknowledge it, by severity (ORDER 44)."""
    escalate_severities: frozenset[str] = frozenset({"CRITICAL"})
    escalate_to: str = "bank senior management"
    """An overdue notice of these severities is escalated once to this route (ORDER 48b)."""

    @classmethod
    def load(cls, data_dir: Path = DEFAULT_DATA_DIR) -> AlertPolicy:
        doc: dict[str, Any] = json.loads((data_dir / "alert_policy.json").read_text("utf-8"))
        return cls.from_doc(doc)

    @classmethod
    def from_doc(cls, doc: dict[str, Any]) -> AlertPolicy:
        rules = tuple(
            AlertRule(
                id=r["id"], name=r["name"], rule_codes=frozenset(r["rule_codes"]),
                count=int(r["count"]), window=timedelta(seconds=int(r["window_seconds"])),
                rearm=r["rearm"], severity=r["severity"], route=r["route"], basis=r["basis"],
                quiet_after_rotation=bool(r.get("quiet_after_scheduled_rotation", False)),
            )
            for r in doc["rules"]
        )  # fmt: skip
        ids = [r.id for r in rules]
        if len(set(ids)) != len(ids):
            raise PermutatioError("an alert rule id is used twice")
        for r in rules:
            if r.count < 1 or r.window <= timedelta(0):
                raise PermutatioError(f"{r.id}: count and window must be positive")
            if r.severity not in SEVERITIES or r.rearm not in REARM:
                raise PermutatioError(f"{r.id}: unknown severity or rearm")
            if not r.basis.strip() or not r.route.strip():
                raise PermutatioError(f"{r.id}: a rule needs a basis and a route")
        esc = doc.get("escalation") or {}
        severities = frozenset(esc.get("severities", ()))
        if (
            not severities
            or not severities <= set(SEVERITIES)
            or not str(esc.get("to", "")).strip()
        ):
            raise PermutatioError("escalation needs known severities and a route")
        ack = {k: timedelta(seconds=int(v)) for k, v in doc["acknowledge_within_seconds"].items()}
        if set(ack) != set(SEVERITIES) or any(v <= timedelta(0) for v in ack.values()):
            raise PermutatioError(
                "acknowledge_within_seconds needs a positive time for each severity"
            )
        return cls(
            rules=rules,
            version=doc["version"],
            acknowledge_within=ack,
            escalate_severities=severities,
            escalate_to=str(esc["to"]),
        )


class AlertTracker:
    """Per-agent refusal history and the re-arm state. Pure, with no store or clock."""

    def __init__(self, policy: AlertPolicy) -> None:
        self.policy = policy
        self._log: dict[str, list[tuple[datetime, str]]] = {}
        self._last: dict[tuple[str, str], datetime] = {}

    def refused(
        self,
        instance: str,
        now: datetime,
        rule_code: str,
        *,
        after_scheduled_rotation: bool = False,
    ) -> list[tuple[AlertRule, list[str]]]:
        """Record one refusal; return the rules it trips with the rule codes counted."""
        horizon = max(r.window for r in self.policy.rules)
        log = [(t, c) for t, c in self._log.get(instance, []) if now - t < horizon]
        log.append((now, rule_code))
        self._log[instance] = log
        tripped: list[tuple[AlertRule, list[str]]] = []
        for rule in self.policy.rules:
            if not rule.counts(rule_code):
                continue
            if after_scheduled_rotation and rule.quiet_after_rotation:
                continue
            seen = [c for t, c in log if now - t < rule.window and rule.counts(c)]
            if len(seen) < rule.count:
                continue
            last = self._last.get((instance, rule.id))
            if rule.rearm == "window" and last is not None and now - last < rule.window:
                continue
            self._last[(instance, rule.id)] = now
            tripped.append((rule, sorted(seen)))
        return tripped
