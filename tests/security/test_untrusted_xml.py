"""Inbound XML is untrusted (secure code review, area 1).

ISO 20022 messages never need a document type declaration or entities. Any DOCTYPE
or ENTITY, and any oversized message, is refused before a parser sees it, and the
schema validator uses a parser with entities, DTDs and the network switched off.
"""

from __future__ import annotations

import pytest

from permutatio.messages import parse
from permutatio.messages.model import MAX_MESSAGE_BYTES, MessageError
from permutatio.messages.schema import SAFE_PARSER, schema_errors

ENTITY_EXPANSION = """<?xml version="1.0"?>
<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>
<AppHdr>&lol2;</AppHdr>"""

EXTERNAL_ENTITY = """<?xml version="1.0"?>
<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/hostname">]>
<AppHdr>&xxe;</AppHdr>"""


@pytest.mark.parametrize("xml", [ENTITY_EXPANSION, EXTERNAL_ENTITY, "<!doctype x><x/>"])
def test_doctype_and_entities_are_refused_by_parse(xml: str) -> None:
    with pytest.raises(MessageError, match="DOCTYPE or ENTITY"):
        parse(xml)


@pytest.mark.parametrize("xml", [ENTITY_EXPANSION, EXTERNAL_ENTITY])
def test_doctype_and_entities_are_refused_by_the_validator(xml: str) -> None:
    errors = schema_errors(xml)
    assert errors and "DOCTYPE or ENTITY" in errors[0]


def test_oversized_messages_are_refused() -> None:
    big = "<x>" + "a" * MAX_MESSAGE_BYTES + "</x>"
    with pytest.raises(MessageError, match="larger than"):
        parse(big)
    assert "larger than" in schema_errors(big)[0]


def test_the_validator_parser_has_entities_dtd_and_network_off() -> None:
    from lxml import etree

    # Even if the pre-check were bypassed, the parser does not expand external entities.
    root = etree.fromstring(EXTERNAL_ENTITY.encode(), parser=SAFE_PARSER)
    assert "\n" not in (root.text or "") and len(root.text or "") < 64


def test_real_messages_still_parse_and_validate() -> None:
    from permutatio.messages.lab import MessageLab

    lab = MessageLab.fresh()
    for message in lab.sample_of_every_message_type():
        xml = message.render()
        assert parse(xml) == message
        assert schema_errors(xml) == []
