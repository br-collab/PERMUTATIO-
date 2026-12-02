"""Reference data as data (charter rules B12, B15, B28).

Entities, the role matrix, limits, liquidity and clients live in versioned
JSON files under ``data/``. Code reads them; it never hard-codes them. Every
file carries a version and an effective date so a decision can record exactly
which reference data it used.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from permutatio.errors import DisabledProduct
from permutatio.money import ENABLED_CURRENCIES, Currency

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"


class Segment:
    RETAIL = "RETAIL"
    COMMERCIAL = "COMMERCIAL"
    LMNC = "LMNC"
    INSTITUTIONAL = "INSTITUTIONAL"
    ALL = (RETAIL, COMMERCIAL, LMNC, INSTITUTIONAL)


@dataclass(frozen=True)
class SegmentLimits:
    per_payment_ceiling_usd: Decimal
    group_outstanding_limit_usd: Decimal
    unattended_release_enabled: bool


@dataclass(frozen=True)
class Limits:
    version: str
    segments: dict[str, SegmentLimits]
    platform_cap_usd: Decimal
    intraday_liquidity_share: Decimal
    window_hours: int
    max_rate_age_minutes: int


@dataclass(frozen=True)
class RoleAssignment:
    product: str
    corridor: str
    roles: dict[str, str]


@dataclass(frozen=True)
class ReferenceData:
    entities: dict[str, dict[str, Any]]
    permitted_pairs: frozenset[frozenset[str]]
    role_rows: tuple[dict[str, Any], ...]
    limits: Limits
    liquidity: dict[Currency, Decimal]
    groups: dict[str, dict[str, Any]]
    versions: dict[str, str] = field(default_factory=dict)

    # ---- entities -------------------------------------------------------
    def entity_enabled(self, entity_id: str) -> bool:
        entity = self.entities.get(entity_id)
        return bool(entity and entity.get("enabled"))

    def inter_entity_permitted(self, a: str, b: str) -> bool:
        return a == b or frozenset({a, b}) in self.permitted_pairs

    # ---- role matrix ----------------------------------------------------
    def role_lookup(self, product: str, corridor: str, segment: str) -> RoleAssignment:
        """Return the roles for a product and corridor, or raise ``DisabledProduct``.

        A corridor is one currency (``"USD"``) or a pair (``"USD>EUR"``). Any leg
        in a disabled currency disables the whole route. A combination that is
        missing from the matrix, or listed as DISABLED, is disabled.
        """
        legs = corridor.split(">")
        for leg in legs:
            try:
                currency = Currency(leg)
            except ValueError as exc:
                raise DisabledProduct(f"unknown currency leg {leg!r}") from exc
            if currency not in ENABLED_CURRENCIES:
                raise DisabledProduct(f"{currency} is disabled on every leg (rule B15)")
        matrix_corridor = "ENABLED_PAIR" if len(legs) == 2 else corridor
        if len(legs) > 2 or (len(legs) == 2 and legs[0] == legs[1]):
            raise DisabledProduct(f"corridor {corridor!r} is not a valid route")
        for row in self.role_rows:
            if (
                row["product"] == product
                and row["corridor"] == matrix_corridor
                and segment in row["segments"]
            ):
                if row["status"] != "ENABLED":
                    raise DisabledProduct(
                        f"{product} {corridor} for {segment} is disabled: "
                        f"{row.get('disabled_reason', 'no reason recorded')}"
                    )
                return RoleAssignment(product, corridor, dict(row["roles"]))
        raise DisabledProduct(
            f"{product} {corridor} for {segment} has no role-matrix entry (rule B28)"
        )

    # ---- clients --------------------------------------------------------
    def group_of(self, client_id: str) -> str:
        for group_id, group in self.groups.items():
            if any(c["id"] == client_id for c in group["clients"]):
                return group_id
        raise KeyError(f"unknown client {client_id}")

    def segment_of_group(self, group_id: str) -> str:
        return str(self.groups[group_id]["segment"])


def _read(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        data: dict[str, Any] = json.load(handle)
    return data


def load_reference_data(data_dir: Path = DEFAULT_DATA_DIR) -> ReferenceData:
    entities_doc = _read(data_dir / "entities.json")
    roles_doc = _read(data_dir / "role_matrix.json")
    limits_doc = _read(data_dir / "limits.json")
    liquidity_doc = _read(data_dir / "liquidity.json")
    clients_doc = _read(data_dir / "clients.json")

    limits = Limits(
        version=limits_doc["version"],
        segments={
            name: SegmentLimits(
                per_payment_ceiling_usd=Decimal(seg["per_payment_ceiling_usd"]),
                group_outstanding_limit_usd=Decimal(seg["group_outstanding_limit_usd"]),
                unattended_release_enabled=bool(seg["unattended_release_enabled"]),
            )
            for name, seg in limits_doc["segments"].items()
        },
        platform_cap_usd=Decimal(limits_doc["platform"]["unattended_in_flight_cap_usd"]),
        intraday_liquidity_share=Decimal(limits_doc["platform"]["intraday_liquidity_share"]),
        window_hours=int(limits_doc["aggregation"]["window_hours"]),
        max_rate_age_minutes=int(limits_doc["conversion"]["max_rate_age_minutes"]),
    )
    return ReferenceData(
        entities={e["id"]: e for e in entities_doc["entities"]},
        permitted_pairs=frozenset(
            frozenset(pair) for pair in entities_doc["permitted_inter_entity_pairs"]
        ),
        role_rows=tuple(roles_doc["rows"]),
        limits=limits,
        liquidity={
            Currency(k): Decimal(v) for k, v in liquidity_doc["modelled_intraday_liquidity"].items()
        },
        groups={g["id"]: g for g in clients_doc["groups"]},
        versions={
            "entities": entities_doc["version"],
            "role_matrix": roles_doc["version"],
            "limits": limits_doc["version"],
            "liquidity": liquidity_doc["version"],
            "clients": clients_doc["version"],
        },
    )
