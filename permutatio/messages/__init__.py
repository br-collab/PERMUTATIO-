"""ISO 20022 messages for the simulator (ORDER PERMUTATIO-1).

SIMULATOR, NO REAL MONEY, NOT A BANK. Every message carries the marker, a SIM
identifier, test BICs and SIM accounts only.
"""

from permutatio.messages.model import (
    MESSAGE_TYPES,
    VERSIONS,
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
    parse,
)

__all__ = [
    "MESSAGE_TYPES",
    "VERSIONS",
    "Bic",
    "Camt029",
    "Camt053",
    "Camt054",
    "Camt056",
    "Message",
    "Pacs002",
    "Pacs004",
    "Pacs008",
    "Pain001",
    "Party",
    "PostalAddress",
    "StatementEntry",
    "parse",
]
