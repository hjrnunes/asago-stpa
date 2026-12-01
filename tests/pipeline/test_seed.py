"""Seeding builds the initial snapshot."""

from helpers import snapshot

from asago_stpa.pipeline.seed import initial_snapshot, seeded_spans


def test_spans_number_across_documents():
    base = snapshot()
    spans = seeded_spans(base.input)
    assert [s.id for s in spans] == ["SP-1", "SP-2"]


def test_initial_snapshot_holds_input_and_spans():
    base = snapshot()
    snap = initial_snapshot(base.input)
    assert snap.spans == base.spans and snap.tool_elements == ()
