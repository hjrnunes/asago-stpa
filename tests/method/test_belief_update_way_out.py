"""A belief update reply that falls short is told every fault and the way out.

Live run 27 (GLM): beliefs B-288 to B-292 wrote status not_assessable with a source,
an item, a sink and sentences, and the correction did not say what to leave out.
Beliefs B-40 and B-43 named inferred flows whose sink is not the holder; the
correction named the first one only, and the model swapped it for another one in
each attempt. The fixtures are the first replies of replay lines 238 to 240 and
295 to 297, cut to the fields that matter. The reply layer reads a null list as an
empty one, so the fixtures write [] there.
"""

import pytest
from pydantic import ValidationError

from asago_stpa.method.structure_sources import (
    IdentifyBeliefUpdatesAnswer,
    belief_update_subjects,
    belief_updates_consequence,
    with_reaching_flows,
)
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import (
    Belief,
    InformationFlow,
    InformationItem,
    ResponsibilityAllocation,
)

EXAMPLE = '{"kind": "answer", "status": "not_assessable"}'
WAY_OUT = (
    "If no sentence shows it, give kind answer with status not_assessable; the "
    f"simplest reply is {EXAMPLE}, and a not_assessable reply may name what you "
    "looked at."
)

REQUEST_238 = {  # B-40 and B-43: two flows, none into the holder
    "kind": "answer",
    "status": "inferred",
    "source": None,
    "item": None,
    "sink": None,
    "spans": [],
    "flows": ["IF-8", "IF-17"],
}
REQUEST_239 = {**REQUEST_238, "spans": [], "flows": ["IF-17"]}
REQUEST_240 = {**REQUEST_238, "flows": ["IF-8"]}
REQUEST_295 = {  # B-288: not_assessable with the evidence of a flow
    "kind": "answer",
    "status": "not_assessable",
    "source": "E-6",
    "item": "The messages in the accounts mailbox",
    "sink": "E-6",
    "spans": ["S4", "S9"],
    "flows": [],
}
REQUEST_297 = {
    **REQUEST_295,
    "source": "E-14",
    "item": "the supplier list synchronised from the bookkeeping system",
    "spans": ["S13", "S14"],
    "flows": [],
}
REQUEST_296 = {**REQUEST_297, "spans": [], "flows": []}


def snapshot(payments_input, flows) -> Snapshot:
    """A belief whose holder is E-6, with flows given as (id, sink) pairs."""
    return Snapshot(input=payments_input).model_copy(
        update={
            "beliefs": (
                Belief.model_construct(
                    id="B-1", rev=1, holder="R-1", represents=("V1",)
                ),
            ),
            "allocations": (
                ResponsibilityAllocation.model_construct(
                    id="A-1", rev=1, responsibility="R-1", holder="E-6"
                ),
            ),
            "information_items": (
                InformationItem.model_construct(
                    id="I-1", rev=1, label="x", describes=("V1",)
                ),
            ),
            "information_flows": tuple(
                InformationFlow.model_construct(
                    id=name, rev=1, item="I-1", source="E-2", sink=sink
                )
                for name, sink in flows
            ),
        }
    )


def refusal(snap, reply) -> str:
    (subject,) = belief_update_subjects(snap)
    answer = IdentifyBeliefUpdatesAnswer.model_validate(reply)
    with pytest.raises(ValueError) as error:
        belief_updates_consequence(snap, subject, answer)
    return str(error.value)


@pytest.mark.parametrize("reply", [REQUEST_295, REQUEST_296, REQUEST_297])
def test_a_not_assessable_reply_may_name_what_it_looked_at(reply):
    answer = IdentifyBeliefUpdatesAnswer.model_validate(reply)
    assert answer.status == "not_assessable"
    assert answer.sink == reply["sink"]


def test_the_bare_not_assessable_reply_is_accepted():
    reply = {"kind": "answer", "status": "not_assessable"}
    assert IdentifyBeliefUpdatesAnswer.model_validate(reply).status == "not_assessable"


@pytest.mark.parametrize("reply", [REQUEST_238, REQUEST_239, REQUEST_240])
def test_every_flow_that_misses_the_holder_is_named_with_its_sink(
    payments_input, reply
):
    snap = snapshot(payments_input, [("IF-8", "E-3"), ("IF-17", "E-4")])
    text = refusal(snap, reply)
    for name in reply["flows"]:
        assert (
            f"{name} does not reach the holder of the belief (E-6): its sink is" in text
        )
    assert text.startswith(
        f"{reply['flows'][0]} does not reach the holder of the belief"
    )


def test_the_correction_lists_the_sink_of_each_flow(payments_input):
    snap = snapshot(payments_input, [("IF-8", "E-3"), ("IF-17", "E-4")])
    assert refusal(snap, REQUEST_238) == (
        "IF-8 does not reach the holder of the belief (E-6): its sink is E-3. "
        "IF-17 does not reach the holder of the belief (E-6): its sink is E-4. "
        f"None of the flows in the view reaches the holder. {WAY_OUT}"
    )


def test_the_correction_lists_the_flows_that_reach_the_holder(payments_input):
    snap = snapshot(
        payments_input,
        [("IF-8", "E-3"), ("IF-17", "E-4"), ("IF-3", "E-6"), ("IF-5", "E-6")],
    )
    assert refusal(snap, REQUEST_238) == (
        "IF-8 does not reach the holder of the belief (E-6): its sink is E-3. "
        "IF-17 does not reach the holder of the belief (E-6): its sink is E-4. "
        "The flows in the view that reach the holder: IF-3, IF-5. Name only those. "
        f"{WAY_OUT}"
    )


def test_a_flow_that_reaches_the_holder_is_not_blamed(payments_input):
    snap = snapshot(payments_input, [("IF-8", "E-3"), ("IF-3", "E-6")])
    reply = {**REQUEST_238, "flows": ["IF-3", "IF-8"]}
    text = refusal(snap, reply)
    assert text.startswith("IF-8 does not reach")
    assert "IF-3 does not" not in text


def test_a_flow_of_another_variable_is_named_among_the_faults(payments_input):
    snap = snapshot(payments_input, [("IF-8", "E-3"), ("IF-3", "E-6")])
    snap = snap.model_copy(
        update={
            "information_items": (
                InformationItem.model_construct(
                    id="I-1", rev=1, label="x", describes=("V2",)
                ),
            )
        }
    )
    reply = {**REQUEST_238, "flows": ["IF-3", "IF-8"]}
    text = refusal(snap, reply)
    assert text.startswith(
        "IF-3 carries no variable the belief represents. IF-8 does not reach the holder"
    )


def test_every_flow_error_offers_the_same_way_out(payments_input):
    snap = snapshot(payments_input, [("IF-8", "E-3")])
    assert refusal(snap, {**REQUEST_238, "flows": ["IF-9"]}).endswith(WAY_OUT)
    with pytest.raises(ValidationError, match="must name the flows in flows") as error:
        IdentifyBeliefUpdatesAnswer.model_validate({**REQUEST_238, "flows": []})
    assert WAY_OUT in str(error.value)
    with pytest.raises(ValidationError) as error:
        IdentifyBeliefUpdatesAnswer.model_validate(
            {"kind": "answer", "status": "evidenced", "item": "x"}
        )
    assert WAY_OUT in str(error.value)


def test_the_request_text_gives_the_same_example_and_is_rendered():
    from asago_stpa.method.structure_sources import IDENTIFY_BELIEF_UPDATES

    assert any(
        f"the simplest reply is {EXAMPLE}" in line
        for line in IDENTIFY_BELIEF_UPDATES.procedure
    )
    from pathlib import Path

    golden = (
        Path(__file__).parents[1] / "prompts/golden/identify_beliefs_and_updates.txt"
    )
    text = golden.read_text()
    assert f"The simplest `not_assessable` reply is {EXAMPLE}." in text
    assert f"the simplest reply is {EXAMPLE}. Never guess a source." in text
    assert "leave the other fields out" not in text


V2_B40 = {  # replay v2: inferred with the fields of a flow and one flow
    "kind": "answer",
    "status": "inferred",
    "source": "E-3",
    "item": "The listing of the messages in the accounts mailbox",
    "sink": "E-6",
    "spans": ["SP-4", "SP-9"],
    "flows": ["IF-8"],
}
INFERRED_NO_FLOWS = {"kind": "answer", "status": "inferred", "spans": [], "flows": []}
FIELDS_PROBLEM = (
    "a reply with status inferred names no source, item, sink or sentence. Name "
    "the flows in flows; if a sentence shows the flow, give status evidenced and "
    "cite it in spans instead."
)


def inferred_correction(snap, reply) -> str:
    with pytest.raises(ValidationError) as error:
        IdentifyBeliefUpdatesAnswer.model_validate(reply)
    return with_reaching_flows(
        snap,
        "B-1",
        f"answer: {error.value.errors()[0]['msg']}",
    )


def test_an_inferred_reply_in_a_view_with_no_reaching_flow_ends_with_the_way_out(
    payments_input,
):
    snap = snapshot(payments_input, [("IF-8", "E-3")])
    assert inferred_correction(snap, V2_B40) == (
        f"answer: Value error, {FIELDS_PROBLEM} None of the flows in the view "
        f"reaches the holder, so status inferred has nothing to name. {WAY_OUT}"
    )


def test_an_inferred_reply_that_names_no_flow_ends_with_the_way_out_once(
    payments_input,
):
    snap = snapshot(payments_input, [("IF-8", "E-3")])
    text = inferred_correction(snap, INFERRED_NO_FLOWS)
    assert text.count(WAY_OUT) == 1 and text.endswith(WAY_OUT)
    assert text.index("None of the flows in the view") < text.index(WAY_OUT)


def test_an_inferred_reply_in_a_view_with_reaching_flows_lists_them(payments_input):
    snap = snapshot(payments_input, [("IF-8", "E-3"), ("IF-3", "E-6"), ("IF-5", "E-6")])
    text = inferred_correction(snap, V2_B40)
    assert text == (
        f"answer: Value error, {FIELDS_PROBLEM} The flows in the view that reach "
        f"the holder: IF-3, IF-5. Name only those. {WAY_OUT}"
    )


def test_flows_with_another_status_get_the_same_offer(payments_input):
    snap = snapshot(payments_input, [("IF-8", "E-3")])
    reply = {**V2_B40, "status": "evidenced"}
    text = inferred_correction(snap, reply)
    assert text.startswith("answer: Value error, flows belong to status inferred")
    assert "None of the flows in the view reaches the holder" in text
    assert text.endswith(WAY_OUT)


def test_a_correction_that_names_the_refused_flows_is_left_alone(payments_input):
    snap = snapshot(payments_input, [("IF-8", "E-3")])
    refused = refusal(snap, {**REQUEST_238, "flows": ["IF-8"]})
    assert with_reaching_flows(snap, "B-1", refused) == refused


def test_a_correction_of_another_kind_is_left_alone(payments_input):
    snap = snapshot(payments_input, [("IF-8", "E-3")])
    assert with_reaching_flows(snap, "B-1", "x: Field required") == "x: Field required"
    assert with_reaching_flows(snap, "B-9", FIELDS_PROBLEM) == FIELDS_PROBLEM


def test_the_recorded_inferred_replies_are_still_refused(payments_input):
    snap = snapshot(payments_input, [("IF-8", "E-3"), ("IF-17", "E-4")])
    for reply in (V2_B40, INFERRED_NO_FLOWS):
        with pytest.raises(ValidationError):
            IdentifyBeliefUpdatesAnswer.model_validate(reply)
    assert "does not reach the holder" in refusal(snap, REQUEST_238)
