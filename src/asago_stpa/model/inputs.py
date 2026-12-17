"""Records for the analysis inputs: sources, risk cards and tool catalogs."""

import hashlib
from typing import Literal

from asago_stpa.model.base import Frozen, Record


class SourceDocument(Frozen):
    id: str
    kind: Literal["use_case", "supporting", "tool_description"]
    text: str

    # A plain property, not a computed field: a computed field would serialise
    # and then fail the closed-model check when the document is read back.
    @property
    def digest(self) -> str:
        """The sha256 of the UTF-8 text, as lowercase hex."""
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


class Span(Record):
    """A sentence of a source document, cited by id instead of quoted."""

    document: str
    start: int
    end: int
    text: str


class RiskEvidence(Frozen):
    text: str
    document: str | None
    page: int | None
    section: str | None
    chunk_index: int | None
    sentence_index: int | None
    # The keys the loader does not model, as canonical JSON.
    extra_json: str


class RiskInput(Frozen):
    risk_id: str
    name: str
    description: str
    evidence: tuple[RiskEvidence, ...]
    # Unmodelled keys and the original card, both as canonical JSON, so that a
    # card survives loading unchanged.
    extra_json: str
    raw_json: str


class ToolParam(Frozen):
    # JSON pointer into the input schema, such as
    # "/properties/invoice/properties/amount".
    pointer: str
    # Dotted path such as "invoice.amount"; an array item adds "[]".
    name: str
    json_type: str | None
    enum_json: str | None
    required: bool
    # Every other keyword found at that schema node, as canonical JSON.
    constraints_json: str


class ToolSpec(Frozen):
    name: str
    description: str
    input_schema_json: str
    output_schema_json: str | None
    annotations_json: str
    params: tuple[ToolParam, ...]


class ToolCatalog(Frozen):
    tools: tuple[ToolSpec, ...]
    # A partial catalog may omit tools, so a missing tool is no evidence.
    completeness: Literal["complete", "partial"]
    source_format: Literal["mcp", "openapi"]
    raw_digest: str


class ToolElement(Record):
    """A tool or one of its arguments, as an element other records can cite.

    Tools take ids `TL-n` and arguments `TA-n`.
    """

    kind: Literal["tool", "tool_arg"]
    tool: str
    name: str
    pointer: str | None


class AnalysisInput(Frozen):
    use_case: SourceDocument
    risks: tuple[RiskInput, ...]
    # None means the inventory is unknown, which differs from an empty catalog.
    tools: ToolCatalog | None = None
    supporting_sources: tuple[SourceDocument, ...] = ()
