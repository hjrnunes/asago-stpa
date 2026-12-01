import pytest

from asago_stpa.pipeline.schemas import STAGE_SCHEMAS, output_schema, schema_digest
from asago_stpa.pipeline.schemas.s3 import MAX_VARIABLES
from asago_stpa.pipeline.schemas.s4 import MAX_CONTEXT_VARS, MAX_TABLE_ROWS
from asago_stpa.pipeline.stage import DEFAULT_LIMITS


def objects(schema: dict):
    """Every object schema of a JSON Schema document, definitions included."""
    yield schema
    yield from schema.get("$defs", {}).values()


@pytest.mark.parametrize(("family", "model"), STAGE_SCHEMAS)
def test_every_field_is_required_and_no_extra_field_is_allowed(family, model):
    for obj in objects(output_schema(model)):
        if obj.get("type") != "object":
            continue
        assert obj["additionalProperties"] is False
        assert sorted(obj["required"]) == sorted(obj["properties"])


@pytest.mark.parametrize(("family", "model"), STAGE_SCHEMAS)
def test_a_schema_is_frozen_and_its_digest_is_stable(family, model):
    assert model.model_config["frozen"] and model.model_config["extra"] == "forbid"
    assert schema_digest(model) == schema_digest(model)
    assert len(schema_digest(model)) == 64


def test_the_families_are_unique_and_cover_the_eight_calls():
    families = [f for f, _ in STAGE_SCHEMAS]
    assert len(families) == len(set(families)) == 8
    assert families[0] == "stage1_purpose" and families[-1] == "stage5_uca_analysis"


def test_the_limits_match_the_schema_constants():
    assert DEFAULT_LIMITS.max_variables == MAX_VARIABLES == 12
    assert DEFAULT_LIMITS.max_context_vars == MAX_CONTEXT_VARS == 5
    assert DEFAULT_LIMITS.max_table_rows == MAX_TABLE_ROWS == 64
