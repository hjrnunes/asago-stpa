"""The origin agent_flaw fits only the agent and what it owns."""

import json

import pytest
from s5_helpers import frozen_snapshot, reply_dict

from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.validators.s5 import check_output, slice_of

SLICE = slice_of(frozen_snapshot(2), "UCA-1")


def problems(data: dict) -> tuple[str, ...]:
    out = Stage5UcaOutput.model_validate_json(json.dumps(data))
    return check_output(SLICE, out)


def test_the_slice_lists_the_loci_the_agent_owns():
    assert SLICE.agent_loci == {"E-2", "R-1", "B-1", "BU-1", "CA-1"}


@pytest.mark.parametrize("locus", ["E-2", "R-1", "B-1", "BU-1", "CA-1"])
def test_agent_flaw_is_accepted_at_a_place_the_agent_owns(locus):
    data = reply_dict("UCA-1")
    data["causal_factors"][0]["locus_ref"] = locus
    assert problems(data) == ()


@pytest.mark.parametrize("locus", ["E-3", "E-1", "IF-1", "II-1"])
def test_agent_flaw_is_rejected_at_a_place_the_agent_does_not_own(locus):
    data = reply_dict("UCA-1")
    data["causal_factors"][0]["locus_ref"] = locus
    found = problems(data)
    assert len(found) == 1
    assert found[0].startswith(
        "causal_factors: has the origin agent_flaw at a locus the agent does not own"
    )
    assert found[0].endswith("): f1")


@pytest.mark.parametrize("origin", ["software_flaw", "environment", "human_flaw"])
def test_another_origin_is_accepted_at_a_backend(origin):
    data = reply_dict("UCA-1")
    data["causal_factors"][0].update(locus_ref="E-3", origin=origin)
    assert problems(data) == ()
