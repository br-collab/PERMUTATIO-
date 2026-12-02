"""Validation against the official ISO 20022 schemas (decision M1).

The schema files live in ``schemas/iso20022/`` with their ISO 20022 licence notice.
Each rendered message is checked in two parts: the business application header
against ``head.001``, and the document against its own message definition.

A message whose version has no schema file in the folder reports that plainly as
an error. Nothing is ever treated as valid because its schema is missing.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from lxml import etree

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "schemas" / "iso20022"
HEAD_VERSION = "head.001.001.04"

SAFE_PARSER = etree.XMLParser(
    resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False, huge_tree=False
)
"""Parser for untrusted messages: no entities, no DTD, no network, no huge trees."""


@cache
def _schema(version: str) -> etree.XMLSchema | None:
    path = SCHEMA_DIR / f"{version}.xsd"
    if not path.exists():
        return None
    return etree.XMLSchema(etree.parse(str(path)))


def available_versions() -> set[str]:
    return {p.stem for p in SCHEMA_DIR.glob("*.xsd")}


def schema_errors(xml: str) -> list[str]:
    """Every schema error in a rendered message; an empty list means it validates."""
    from permutatio.messages.model import MessageError, check_untrusted_xml

    try:
        check_untrusted_xml(xml)
    except MessageError as exc:
        return [str(exc)]
    root = etree.fromstring(xml.encode("utf-8"), parser=SAFE_PARSER)
    errors: list[str] = []
    for part in root:
        if not isinstance(part.tag, str):
            continue
        namespace = etree.QName(part).namespace or ""
        version = namespace.rsplit(":", 1)[-1]
        schema = _schema(version)
        if schema is None:
            errors.append(f"no official schema file for {version} in {SCHEMA_DIR.name}/")
            continue
        target = part if etree.QName(part).localname == "AppHdr" else part
        if not schema.validate(etree.ElementTree(target)):
            errors.extend(f"{version}: {e.message}" for e in schema.error_log)
    return errors
