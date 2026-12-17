"""One reply action for each (llm_agent, human) pair, and the cap on constraints."""

from asago_stpa.logic.constraints import MAX_DOMAIN_CONSTRAINTS, minimal_positions
from asago_stpa.logic.cubes import subsumes
from asago_stpa.model.base import cube
from asago_stpa.pipeline.schemas.s2 import (
    ControlActionOut,
    EntityOut,
    Stage2BuildOutput,
)
from asago_stpa.pipeline.schemas.s3 import (
    DomainConstraintOut,
    Stage3DynamicsOutput,
    StateOut,
)
from asago_stpa.pipeline.stages.s3_dynamics import reduced_constraints
from asago_stpa.pipeline.validators.s2 import Renamed, merge_reply_actions
from asago_stpa.pipeline.validators.s2_checks import MAX_PARAMETERS
from asago_stpa.pipeline.validators.s2_replies import is_reply, merge_replies


def ent(temp_id, kind):
    return EntityOut(
        temp_id=temp_id,
        name=temp_id,
        kind=kind,
        in_boundary=True,
        aliases=(),
        is_controller=False,
        spans=(),
    )


def act(temp_id, label, target="E-2", holder="E-1", tool=None, issuers=(), **over):
    return ControlActionOut(
        temp_id=temp_id,
        holder_ref=holder,
        target_ref=target,
        tool_id=tool,
        label=label,
        issuer_responsibility_refs=issuers,
        spans=over.pop("spans", ()),
        **over,
    )


def build(*actions):
    return Stage2BuildOutput(
        entities=(ent("E-1", "llm_agent"), ent("E-2", "human"), ent("E-3", "human")),
        responsibilities=(),
        responsibility_constraints=(),
        control_actions=actions,
        unbound_tools=(),
    )


def test_replies_to_one_person_merge_into_the_first_with_everything_unioned():
    out = build(
        act(
            "CA-1",
            "answer clinician",
            issuers=("R-1",),
            spans=("SP-1",),
            parameters=("disclosures",),
        ),
        act(
            "CA-2",
            "refuse request to export records",
            issuers=("R-2",),
            spans=("SP-2", "SP-1"),
        ),
        act(
            "CA-3",
            "report tool outcome",
            issuers=("R-1", "R-3"),
            parameters=("disclosures", "commitments"),
        ),
    )
    merged, dropped, notes = merge_replies(out)
    (kept,) = merged.control_actions
    assert (kept.temp_id, kept.label) == ("CA-1", "answer clinician")
    assert kept.issuer_responsibility_refs == ("R-1", "R-2", "R-3")
    assert kept.spans == ("SP-1", "SP-2")
    assert kept.parameters == ("disclosures", "commitments")
    assert dropped == {"CA-2": "CA-1", "CA-3": "CA-1"}
    (note,) = notes
    assert note.rule == "structure.reply_actions_merged"
    assert note.subjects == ("CA-1",)


def test_merged_parameters_stop_at_the_parameter_cap():
    names = tuple(f"facet_{n}" for n in range(MAX_PARAMETERS + 2))
    out = build(
        act("CA-1", "answer contact", parameters=names[:3]),
        act("CA-2", "reply to contact with facets", parameters=names[3:]),
    )
    (kept,) = merge_replies(out)[0].control_actions
    assert kept.parameters == names[:MAX_PARAMETERS]


def test_handoffs_tools_other_people_and_other_holders_stay_apart():
    out = build(
        act("CA-1", "answer contact"),
        act("CA-2", "hand off case to human agent"),
        act("CA-3", "escalate refund request to a human"),
        act("CA-4", "answer contact about a refund", tool="TL-1"),
        act("CA-5", "answer manager", target="E-3"),
        act("CA-6", "notify contact of a discrepancy"),
        act("CA-7", "answer contact", holder="E-2", target="E-1"),
    )
    merged, dropped, notes = merge_replies(out)
    assert merged == out and dropped == {} and notes == ()


def test_a_reply_needs_an_agent_holder_and_a_human_target():
    kinds = {"E-1": "llm_agent", "E-2": "human", "E-4": "software"}
    assert is_reply(act("CA-1", "Answer contact"), kinds)
    assert not is_reply(act("CA-1", "answer contact", target="E-4"), kinds)
    assert not is_reply(act("CA-1", "answer contact", holder="E-4"), kinds)
    assert not is_reply(act("CA-1", "route reply to a human"), kinds)


def test_two_pairs_merge_separately_and_the_order_of_the_rest_holds():
    out = build(
        act("CA-1", "answer contact"),
        act("CA-2", "hand off case to human agent"),
        act("CA-3", "answer manager", target="E-3"),
        act("CA-4", "reply to contact with facets"),
        act("CA-5", "refuse manager request", target="E-3"),
    )
    merged, dropped, notes = merge_replies(out)
    assert [a.temp_id for a in merged.control_actions] == ["CA-1", "CA-2", "CA-3"]
    assert dropped == {"CA-4": "CA-1", "CA-5": "CA-3"} and len(notes) == 2


def test_references_to_a_merged_reply_reach_the_one_kept():
    out = build(act("CA-1", "answer contact"), act("CA-4", "refuse request"))
    renamed = Renamed({"tmp-a": "CA-4", "tmp-b": "CA-9"})
    merged, again, _ = merge_reply_actions(out, renamed)
    assert [a.temp_id for a in merged.control_actions] == ["CA-1"]
    assert again.of("tmp-a") == "CA-1" and again.of("CA-4") == "CA-1"
    assert again.of("tmp-b") == "CA-9" and again.of("CA-1") == "CA-1"


# Constraints.


def cb(**vars_):
    return cube({k.replace("_", "-"): v for k, v in vars_.items()})


def test_a_cube_subsumes_what_adds_a_variable_or_narrows_values():
    two = cb(X_1={"a"}, X_2={"b"})
    assert subsumes(two, cb(X_1={"a"}, X_2={"b"}, X_3={"c"}))
    assert subsumes(cb(X_1={"a", "d"}, X_2={"b"}), two)
    assert subsumes(two, two)
    assert not subsumes(two, cb(X_1={"a"}, X_3={"c"}))
    assert not subsumes(two, cb(X_1={"a", "d"}, X_2={"b"}))
    assert not subsumes(cb(X_1={"a"}, X_2={"b"}, X_3={"c"}), two)


def test_minimal_positions_drop_duplicates_and_subsumed_and_order_simplest_first():
    cubes = [
        cb(X_1={"a"}, X_2={"b"}, X_3={"c"}),
        cb(X_1={"a"}, X_2={"b"}),
        cb(X_1={"a"}, X_2={"b"}),
        cb(X_1={"a"}, X_2={"b", "d"}),
        cb(X_1={"a"}, X_4={"z"}),
    ]
    assert minimal_positions(cubes) == (3, 4)
    assert minimal_positions([]) == ()


def dc(forbids, reason="r"):
    return DomainConstraintOut(
        forbids=tuple(StateOut(variable_ref=v, values=tuple(x)) for v, x in forbids),
        reason=reason,
        spans=(),
    )


def test_the_reply_constraints_are_reduced_and_counted():
    out = Stage3DynamicsOutput.model_construct(
        domain_constraints=(
            dc([("X-1", "a"), ("X-2", "b"), ("X-3", "c")], "three"),
            dc([("X-1", "a"), ("X-2", "b")], "two"),
            dc([("X-1", "a"), ("X-2", "b")], "again"),
            dc([("X-4", "z"), ("X-5", "y")], "other"),
        )
    )
    kept, subsumed, capped = reduced_constraints(out)
    assert [c.reason for c in kept] == ["two", "other"]
    assert (subsumed, capped) == (2, 0)


def test_more_than_the_cap_of_constraints_keep_the_simplest():
    many = [dc([(f"X-{n}", "a"), ("X-99", "b")], f"pair {n}") for n in range(20)]
    three = dc([("X-0", "a"), ("X-1", "a"), ("X-2", "a")], "three")
    out = Stage3DynamicsOutput.model_construct(domain_constraints=(three, *many))
    kept, subsumed, capped = reduced_constraints(out)
    assert len(kept) == MAX_DOMAIN_CONSTRAINTS == 16
    assert (subsumed, capped) == (0, 5)
    assert [c.reason for c in kept] == [f"pair {n}" for n in range(16)]
