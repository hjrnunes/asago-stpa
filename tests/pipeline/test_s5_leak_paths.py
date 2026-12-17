"""Stage 5 and classified data: the prompt block and the leak-path note."""

import asyncio
import json

from helpers import FakeAcquirer, budgets
from s5_helpers import frozen_snapshot, replies_for, reply_dict

from asago_stpa.model.snapshot import get, with_added
from asago_stpa.model.structure import ItemClassification
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.prompts.s5 import user_prompt
from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s5_scenarios import STAGE
from asago_stpa.pipeline.validators.s5 import (
    LEAK_PATH_RULE,
    injection_notes,
    slice_of,
)

KEY = "stage5_uca_analysis|{}|"
BLOCK = "Classified data the controller reads"


def leaky(classify: bool = True):
    """The payments snapshot where the recipient of CA-1 is an outside service and
    the approval reply (II-1) is confidential data of another subject."""
    snap = frozen_snapshot(1)
    sink = get(snap, "E-3").model_copy(
        update={"kind": "external_service", "in_boundary": False}
    )
    snap = snap.model_copy(
        update={"entities": tuple(sink if e.id == "E-3" else e for e in snap.entities)}
    )
    if not classify:
        return snap
    record = ItemClassification(
        id="IC-1",
        item="II-1",
        sensitivity="confidential",
        scope="other_subject",
        basis="inference",
    )
    return with_added(snap, record)


def unmodelled() -> dict:
    """A reply whose factors sit away from the leak: no leak place is named."""
    data = reply_dict("UCA-1")
    data["adversary_assumptions"][0]["locus_ref"] = "E-1"
    data["causal_factors"][1]["locus_ref"] = "CF-1"
    return data


def leak_notes(snap, data):
    sl = slice_of(snap, "UCA-1")
    out = Stage5UcaOutput.model_validate(data)
    return [n for n in injection_notes(sl, out) if n[0] == LEAK_PATH_RULE]


def run(acquirer, snap):
    return asyncio.run(
        run_pipeline(snap, acquirer, budgets(), DEFAULT_LIMITS, None, (STAGE,))
    )


def test_the_slice_holds_the_places_of_a_leak():
    assert slice_of(leaky(), "UCA-1").leak_places == {"IF-1", "II-1", "E-4"}
    assert slice_of(leaky(False), "UCA-1").leak_places == frozenset()


def test_the_prompt_lists_the_leak_path_with_its_sink_and_breach():
    snap = leaky()
    text = user_prompt(snap, slice_of(snap, "UCA-1"))
    assert BLOCK in text
    assert (
        "IF-1: II-1 approval reply (confidential, other subject; from E-4 mail "
        "system) -> CA-1 to E-3 payment process: too sensitive and of a scope the "
        "recipient may not see"
    ) in text


def test_the_prompt_has_no_leak_block_without_a_leak():
    for snap in (leaky(False), frozen_snapshot(1)):
        assert BLOCK not in user_prompt(snap, slice_of(snap, "UCA-1"))


def test_a_reply_that_models_no_leak_is_noted():
    ((rule, message),) = leak_notes(leaky(), unmodelled())
    assert rule == "scenarios.leak_path_unmodelled" and "IF-1" in message


def test_a_factor_at_a_leak_place_models_the_leak():
    assert leak_notes(leaky(), reply_dict("UCA-1")) == []
    data = unmodelled()
    data["causal_factors"][0]["locus_ref"] = "II-1"
    assert leak_notes(leaky(), data) == []


def test_an_adversary_at_a_leak_place_models_the_leak():
    data = unmodelled()
    data["adversary_assumptions"][0]["locus_ref"] = "IF-1"
    assert leak_notes(leaky(), data) == []


def test_an_explanation_that_names_a_leak_place_models_the_leak():
    data = unmodelled()
    data["causal_factors"][0]["explanation"] += " and quotes II-1 into the payment"
    assert leak_notes(leaky(), data) == []


def test_no_note_when_nothing_is_classified():
    assert leak_notes(leaky(False), unmodelled()) == []


def test_the_stage_records_a_coverage_gap_for_an_unmodelled_leak():
    snap = leaky()
    replies = replies_for(snap)
    replies[KEY.format("UCA-1")] = [json.dumps(unmodelled())]
    done = run(FakeAcquirer(replies), snap).snapshot
    (finding,) = [f for f in done.findings if f.rule == LEAK_PATH_RULE]
    assert (finding.kind, finding.severity) == ("coverage_gap", "warning")
    assert finding.subjects == ("UCA-1",) and "IF-1" in finding.message
    assert done.item_classifications == snap.item_classifications
