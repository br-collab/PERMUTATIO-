"""Hypothesis strategies for any valid message (used by the round-trip property test)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from hypothesis import strategies as st

from permutatio.messages.model import (
    Bic,
    Camt029,
    Camt053,
    Camt054,
    Camt056,
    Message,
    Pacs002,
    Pacs004,
    Pacs008,
    Pain001,
    Party,
    PostalAddress,
    StatementEntry,
)
from permutatio.money import Currency

_ALPHA = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 "
text = st.text(_ALPHA, min_size=1, max_size=30).map(str.strip).filter(bool)
sim_id = st.integers(min_value=1, max_value=99_999).map(lambda n: f"SIM-X-{n}")
bics = st.sampled_from(["TALVUS30", "STRTUS30", "TALVDEF0", "TALVGB20XXX"]).map(Bic)
when = st.datetimes(
    min_value=datetime(2026, 1, 1), max_value=datetime(2030, 1, 1), timezones=st.just(UTC)
).map(lambda d: d.replace(microsecond=0))
days = st.dates(min_value=date(2026, 1, 1), max_value=date(2030, 1, 1))
currencies = st.sampled_from([Currency.USD, Currency.EUR, Currency.GBP])
amounts = st.integers(min_value=1, max_value=10**12).map(lambda c: Decimal(c).scaleb(-2))
uetrs = st.integers(min_value=0, max_value=2**128 - 1).map(
    lambda n: str(uuid.UUID(int=n, version=4))
)
addresses = st.builds(
    PostalAddress, text, st.sampled_from(["", "1", "40B"]), st.sampled_from(["", "07302"]),
    text, st.sampled_from(["US", "DE", "GB"]),
)  # fmt: skip
parties = st.builds(Party, text, addresses, sim_id.map(lambda s: "SIM-ACCT-" + s[6:]))
entries = st.builds(StatementEntry, sim_id, amounts, st.sampled_from(["CRDT", "DBIT"]), days)


def any_message() -> st.SearchStrategy[Message]:
    head = (sim_id, when, bics, bics)
    return st.one_of(
        st.builds(Pain001, *head, sim_id, amounts, currencies, days, parties, parties, bics, text),
        st.builds(
            Pacs008,
            *head,
            uetrs,
            sim_id,
            sim_id,
            amounts,
            currencies,
            days,
            parties,
            parties,
            bics,
            bics,
            text,
        ),  # fmt: skip
        st.builds(
            Pacs002, *head, sim_id, uetrs, st.just("ACSC"), st.none(), st.one_of(st.none(), days)
        ),
        st.builds(Pacs002, *head, sim_id, uetrs, st.just("RJCT"), st.just("AC04"), st.none()),
        st.builds(Pacs004, *head, sim_id, uetrs, amounts, currencies, days, st.just("AC03")),
        st.builds(Camt056, *head, sim_id, uetrs, st.just("DUPL")),
        st.builds(Camt029, *head, sim_id, uetrs, st.sampled_from(["CNCL", "RJCR"])),
        st.builds(
            Camt054,
            *head,
            sim_id.map(lambda s: "SIM-ACCT-" + s[6:]),
            sim_id,
            amounts,
            currencies,
            st.sampled_from(["CRDT", "DBIT"]),
            days,
        ),  # fmt: skip
        st.builds(
            Camt053,
            *head,
            sim_id.map(lambda s: "SIM-ACCT-" + s[6:]),
            currencies,
            days,
            amounts,
            amounts,
            st.lists(entries, max_size=4).map(tuple),
        ),  # fmt: skip
    )
