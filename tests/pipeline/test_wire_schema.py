"""The reply format a request sends must be a flat, portable JSON Schema."""

import hashlib
import json
from typing import Any

import pytest

from asago_stpa.model.ledger import QuestionKey
from asago_stpa.pipeline.calls import Call, render_request
from asago_stpa.pipeline.schemas import STAGE_SCHEMAS, output_schema, schema_digest
from asago_stpa.pipeline.schemas.common import wire_schema


def nodes(node: Any):
    if isinstance(node, dict):
        yield node
        for key, value in node.items():
            if key == "properties":
                for sub in value.values():
                    yield from nodes(sub)
            else:
                yield from nodes(value)
    elif isinstance(node, list):
        for item in node:
            yield from nodes(item)


@pytest.mark.parametrize(("family", "model"), STAGE_SCHEMAS)
def test_a_wire_schema_has_no_reference_and_no_pattern_beside_a_length(family, model):
    schema = wire_schema(model)
    assert "$defs" not in schema
    for node in nodes(schema):
        assert "$ref" not in node
        assert "title" not in node
        if "pattern" in node:
            assert not {"minLength", "maxLength"} & set(node)


@pytest.mark.parametrize(("family", "model"), STAGE_SCHEMAS)
def test_a_wire_schema_keeps_every_field_name(family, model):
    def fields(node: Any):
        for sub in nodes(node):
            yield from sub.get("properties", {})

    raw = output_schema(model)
    defs = raw.pop("$defs", {})
    expected = set(fields(raw)) | {n for d in defs.values() for n in fields(d)}
    assert set(fields(wire_schema(model))) == expected


def test_a_rendered_request_carries_the_wire_schema_and_keeps_the_raw_hash():
    family, model = STAGE_SCHEMAS[0]
    key = QuestionKey(action=family, subject="doc-use-case", scope="")
    call = Call(key=key, system="system", user="user text", output=model)
    request = render_request(call, "user text", 0)
    assert request.reply_schema == wire_schema(model)
    assert (
        request.schema_hash
        == hashlib.sha256(
            json.dumps(
                output_schema(model), sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest()
        == schema_digest(model)
    )
