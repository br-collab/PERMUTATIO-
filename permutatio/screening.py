"""The screening service (charter rule B3; ORDER PERMUTATIO-7).

A registered system identity, ``screening-service``, screens every party an order must
cover and records one AUTHORITATIVE result per party with the release engine, bound to
the order's digest. The release engine accepts only these results as clearance.

The list is synthetic (``data/watchlist.json``). Matching is exact on the party
identifier, or on the normalized name: case, punctuation and common legal suffixes are
removed. That is deliberately simple. A real service needs fuzzy and alias matching and a
person's disposition of every hit; until then a hit is a HOLD for a person, never a
silent pass and never an automatic block.

SIMULATOR, NO REAL MONEY, NOT A BANK. Not a real sanctions list.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from permutatio.refdata import DEFAULT_DATA_DIR

SCREENER = "screening-service"
_SUFFIXES = {"inc", "ltd", "llc", "fze", "sa", "srl", "gmbh", "plc", "co", "corp", "nv", "bv"}


def normalize(name: str) -> str:
    words = re.sub(r"[^a-z0-9 ]", " ", name.lower()).split()
    return " ".join(w for w in words if w not in _SUFFIXES)


@dataclass(frozen=True)
class Entry:
    party: str | None
    name: str
    list: str
    reason: str


@dataclass(frozen=True)
class Watchlist:
    version: str
    entries: tuple[Entry, ...]

    @classmethod
    def load(cls, data_dir: Path = DEFAULT_DATA_DIR) -> Watchlist:
        doc: dict[str, Any] = json.loads((data_dir / "watchlist.json").read_text(encoding="utf-8"))
        return cls(
            doc["version"],
            tuple(Entry(e["party"], e["name"], e["list"], e["reason"]) for e in doc["entries"]),
        )

    def check(self, party: str, name: str | None = None) -> tuple[str, str]:
        """("CLEAR" or "HIT", note) for one party. The note names the list entry on a hit."""
        wanted = normalize(name) if name else None
        for e in self.entries:
            if e.party is not None and e.party == party:
                return "HIT", f"identifier matches {e.list} entry {e.name}"
            if wanted and normalize(e.name) == wanted:
                return "HIT", f"name matches {e.list} entry {e.name}"
        return "CLEAR", f"no match on {self.version}"


def screen_order(engine: Any, order: Any, digest: str, watchlist: Watchlist) -> dict[str, str]:
    """Screen every required party of the order and record the results. Returns party -> result.

    ``engine`` is a ReleaseEngine and ``order`` an Order (typed loosely to avoid an import
    cycle). The beneficiary's name is screened with its account; other parties by identifier.
    """
    results: dict[str, str] = {}
    for party in order.required_parties():
        name = order.beneficiary_name if party == order.beneficiary_account else None
        result, note = watchlist.check(party, name)
        engine.screen(SCREENER, order.order_id, digest, party, result, note)
        results[party] = result
    return results
