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


ALLOWED_VERSIONS = frozenset(p.stem for p in SCHEMA_DIR.glob("*.xsd"))
"""The bundled schemas, fixed at import. Only these are ever loaded or cached (CTRL-1, F10)."""


@cache
def _load(version: str) -> etree.XMLSchema:
    return etree.XMLSchema(etree.parse(str(SCHEMA_DIR / f"{version}.xsd")))


def _schema(version: str) -> etree.XMLSchema | None:
    if version not in ALLOWED_VERSIONS:
        return None  # an unknown version is reported, never looked up or cached
    return _load(version)


def available_versions() -> set[str]:
    return {p.stem for p in SCHEMA_DIR.glob("*.xsd")}


def schema_errors(xml: str) -> list[str]:
    """Every schema error in a rendered message; an empty list means it validates."""
    from permutatio.messages.model import MessageError, check_untrusted_xml

    try:
        check_untrusted_xml(xml)
    except MessageError as exc:
        return [str(exc)]
    try:
        root = etree.fromstring(xml.encode("utf-8"), parser=SAFE_PARSER)
    except etree.XMLSyntaxError as exc:
        return [f"not well-formed XML: {exc}"]
    errors: list[str] = []
    parts = [p for p in root if isinstance(p.tag, str)]
    headers = [p for p in parts if etree.QName(p).localname == "AppHdr"]
    documents = [p for p in parts if etree.QName(p).localname == "Document"]
    if len(headers) != 1 or len(documents) != 1 or len(parts) != 2:
        return ["an envelope needs exactly one AppHdr and one Document (review CTRL-1, F10)"]
    declared = headers[0].findtext(f"{{{etree.QName(headers[0]).namespace}}}MsgDefIdr")
    doc_version = (etree.QName(documents[0]).namespace or "").rsplit(":", 1)[-1]
    if declared != doc_version:
        errors.append(f"header declares {declared} but the document is {doc_version}")
    for part in parts:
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
