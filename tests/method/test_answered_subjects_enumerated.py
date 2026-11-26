"""Tests that an action goes on enumerating the subject its own answer settled.

A question settles stale when no action enumerates its subject. An enumerator that
filters on a field its own consequence changes drops the subject once the
consequence applies, so the run ends with a question nothing asks again. Each test
runs one action on the sample of the manifest and enumerates again on the result.
"""

import json

import pytest
from manifest import ACTION_MANIFEST
from method_helpers import apply_edits, apply_one

from asago_stpa.method.registry import by_name
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.ledger import Answer, QuestionKey
from asago_stpa.model.snapshot import with_added


def _keys(spec, snap):
    return {(s.key, s.scope) for s in spec.enumerate(snap)}


def _answered(spec, applied, sample):
    """The snapshot once the engine holds the answer that the consequence
    followed from, as it holds it when it applies the consequence."""
    settled = apply_edits(applied.after, applied.delta.edits)
    if spec.answer is None:
        return settled
    key = QuestionKey(
        action=spec.name, subject=applied.subject.key, scope=applied.subject.scope
    )
    held = Answer(
        id="ANS-1",
        question=key,
        request_id="req-1",
        content_digest="digest-1",
        payload_json=json.dumps(sample),
        premises=QuestionDeps(),
    )
    return with_added(settled, held)


@pytest.mark.parametrize("case", ACTION_MANIFEST, ids=lambda c: c.name)
def test_an_action_enumerates_its_subject_after_the_consequence(case, request):
    spec = by_name(case.name)
    snap = request.getfixturevalue(case.snapshot_fixture)
    applied = apply_one(spec, snap, case)
    settled = _answered(spec, applied, case.sample)
    assert (applied.subject.key, applied.subject.scope) in _keys(spec, settled)
