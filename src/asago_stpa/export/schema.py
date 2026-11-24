"""The JSON Schema of the published analysis bundle."""

import json

from asago_stpa.model.bundle import AnalysisBundle

SCHEMA_URL = "https://json-schema.org/draft/2020-12/schema"
SCHEMA_ID = "https://asago-ai.github.io/asago-stpa/stpa-analysis-v1.schema.json"


def bundle_json_schema() -> dict:
    """The bundle's JSON Schema: the Pydantic serialization schema, published
    under the 2020-12 draft with this package's id."""
    schema = AnalysisBundle.model_json_schema(mode="serialization")
    schema["$schema"] = SCHEMA_URL
    schema["$id"] = SCHEMA_ID
    return schema


def schema_bytes() -> bytes:
    """The canonical schema bytes: sorted keys, two-space indent, one newline."""
    text = json.dumps(bundle_json_schema(), indent=2, sort_keys=True)
    return (text + "\n").encode("utf-8")
