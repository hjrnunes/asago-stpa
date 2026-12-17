"""Stage 0: the input seeding that builds the initial snapshot.

Spans number across the documents in order, the use case first, so `SP-1` starts
the use case and the supporting documents continue the count. Tool elements
(`TL-n`, `TA-n`) come from the catalog. Control actions are not seeded: stage 2
binds each tool to a responsibility or lists it as unbound.
"""

from asago_stpa.inputs.spans import segment
from asago_stpa.inputs.tools import tool_elements
from asago_stpa.model.inputs import AnalysisInput, Span
from asago_stpa.model.snapshot import Snapshot


def seeded_spans(inp: AnalysisInput) -> tuple[Span, ...]:
    """The spans of every document, numbered from 1 without a gap."""
    spans: tuple[Span, ...] = ()
    for document in (inp.use_case, *inp.supporting_sources):
        spans = (*spans, *segment(document, len(spans) + 1))
    return spans


def initial_snapshot(inp: AnalysisInput) -> Snapshot:
    """The snapshot at revision 0: the input, its spans and its tool elements."""
    return Snapshot(
        input=inp, spans=seeded_spans(inp), tool_elements=tool_elements(inp.tools)
    )
