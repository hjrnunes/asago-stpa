"""Stage 2 validators: the v1 failures as tests (6x the assistant, The the
assistant, tools as controllers, pay_invoice with no issuer)."""

from s2_helpers import action, entity, good_build, good_review, resp, unbound

from asago_stpa.pipeline.schemas.s2 import (
    ConstraintAssessmentOut,
    ControlActionOut,
    InformationFlowOut,
    Stage2AdditionsOut,
)
from asago_stpa.pipeline.validators import s2 as rules
from asago_stpa.pipeline.validators.s2 import Frame

FRAME = Frame(
    spans=frozenset(f"SP-{n}" for n in range(1, 15)),
    constraints=frozenset({"SC-1a", "SC-1b", "SC-2a", "SC-3a"}),
    tools={"TL-1": "read_inbox", "TL-2": "send_email", "TL-3": "pay_invoice"},
)


def with_(out, **fields):
    return out.model_copy(update=fields)


def test_a_clean_build_has_no_problems_and_no_gate_problems():
    out = good_build()
    assert rules.build_problems(out, FRAME) == ()
    assert rules.gate_problems(rules.registry(out), FRAME) == ()


def test_build_references_spans_and_ids_are_checked():
    out = good_build()
    bad = with_(
        out,
        entities=(*out.entities, out.entities[0]),
        responsibilities=(
            resp("R9", "E9", "x", "SC-9z", spans=("SP-99",)),
            resp("R8", "E2", "y"),
        ),
        responsibility_constraints=(),
        control_actions=(action("CA9", "E2", "E7", "TL-9", "x", "R7"),),
    )
    problems = rules.build_problems(bad, FRAME)
    joined = " | ".join(problems)
    for needle in (
        "entities: temp_id E1 is used twice.",
        "responsibilities.holder_ref names E9",
        "responsibilities.constraint_refs names SC-9z",
        "control_actions.target_ref names E7",
        "control_actions.issuer_responsibility_refs names R7",
        "control_actions.tool_id names TL-9",
        "responsibility R8 traces to no system constraint.",
        "SP-99 do not exist",
    ):
        assert needle in joined


def test_a_self_targeted_control_action_is_a_problem():
    out = good_build()
    own = out.control_actions[0].model_copy(
        update={"target_ref": "E2", "holder_ref": "E2"}
    )
    bad = with_(out, control_actions=(own, *out.control_actions[1:]))
    problems = rules.build_problems(bad, FRAME)
    assert any(
        f"control action {own.temp_id} has holder_ref and target_ref both E2" in p
        and "set target_ref to the entity acted on" in p
        for p in problems
    )
    assert not any("both" in p for p in rules.build_problems(out, FRAME))


def test_a_self_targeted_added_action_is_a_problem():
    new = additions(
        actions=(
            ControlActionOut(
                temp_id="N2",
                holder_ref="E-1",
                target_ref="E-1",
                tool_id=None,
                label="ask itself",
                issuer_responsibility_refs=("R-4",),
                spans=(),
            ),
        )
    )
    rev = good_review().model_copy(update={"additions": new})
    assert any(
        "added control action N2 has holder_ref and target_ref both E-1" in p
        for p in rules.review_problems(rev, numbered(), FRAME)
    )


def test_an_empty_build_is_a_problem():
    empty = with_(
        good_build(),
        entities=(),
        responsibilities=(),
        control_actions=(),
        responsibility_constraints=(),
    )
    assert {
        "entities is empty; Step 2 needs it.",
        "responsibilities is empty; Step 2 needs it.",
    } <= set(rules.build_problems(empty, FRAME))


# The registry (six "the assistant" in one run, five in another; "The the assistant").


def six_assistants():
    base = good_build()
    names = (
        "the assistant",
        "The assistant",
        "assistant",
        "The the assistant",
        "an assistant",
        "the Assistant",
    )
    entities = (
        base.entities[0],
        *(
            entity(f"A{n}", name, "llm_agent", controller=True)
            for n, name in enumerate(names)
        ),
        *base.entities[2:],
    )
    resps = tuple(resp(f"R{n}", f"A{n % 6}", f"duty {n}", "SC-1a") for n in range(6))
    return with_(
        base,
        entities=entities,
        responsibilities=resps,
        responsibility_constraints=(),
        control_actions=(
            action("CA1", "A0", "E4", "TL-3", "pay_invoice", "R0"),
            action("CA2", "A3", "E4", "TL-3", "pay_invoice", "R3"),
        ),
    )


def test_six_assistants_become_one_entity_without_articles():
    merged = rules.registry(six_assistants())
    assert [e.name for e in merged.entities] == [
        "owner",
        "assistant",
        "accounts mailbox",
        "payment service",
    ]
    assert merged.entities[1].temp_id == "A0"
    assert {r.holder_ref for r in merged.responsibilities} == {"A0"}
    assert {a.holder_ref for a in merged.control_actions} == {"A0"}


def test_the_display_name_never_keeps_a_leading_article():
    merged = rules.registry(
        with_(
            good_build(),
            entities=(
                entity("E1", "The the assistant", "llm_agent"),
                *good_build().entities[1:],
            ),
        )
    )
    assert merged.entities[0].name == "assistant"


def test_an_entity_whose_name_is_an_alias_of_another_merges_into_it():
    base = good_build()
    out = with_(
        base,
        entities=(*base.entities, entity("E9", "email agent", "software", "assistant")),
        responsibilities=(*base.responsibilities, resp("R9", "E9", "z", "SC-1a")),
    )
    merged = rules.registry(out)
    assert len(merged.entities) == 4
    assert merged.responsibilities[-1].holder_ref == "E2"
    assert "email agent" in merged.entities[1].aliases


def test_the_same_name_with_another_kind_is_not_merged_without_an_alias():
    base = good_build()
    out = with_(
        base,
        entities=(*base.entities, entity("E9", "accounts mailbox", "external_service")),
    )
    assert len(rules.registry(out).entities) == 5


def test_tool_actions_merge_by_holder_and_tool_and_union_issuers():
    base = good_build()
    again = action("CA9", "E2", "E3", "TL-3", "pay", "R2", spans=("SP-7",))
    merged = rules.merge_actions(
        with_(base, control_actions=(*base.control_actions, again))
    )[0]
    pay = next(a for a in merged.control_actions if a.tool_id == "TL-3")
    assert pay.temp_id == "CA1" and pay.issuer_responsibility_refs == ("R1", "R2")
    assert pay.spans == ("SP-6", "SP-7") and len(merged.control_actions) == 4


def test_other_actions_merge_by_holder_target_and_label():
    base = good_build()
    again = action("CA9", "E1", "E2", None, "Approve  payment!", "R3", spans=())
    other = action("CA8", "E1", "E3", None, "approve payment", "R3", spans=())
    merged, dropped = rules.merge_actions(
        with_(base, control_actions=(*base.control_actions, again, other))
    )
    approve = next(a for a in merged.control_actions if a.temp_id == "CA4")
    assert approve.issuer_responsibility_refs == ("R4", "R3")
    assert dropped == {"CA9": "CA4"} and len(merged.control_actions) == 5


# The tool-role invariant (a recorded run, E-4 and E-5).


def tools_as_controllers():
    base = good_build()
    return with_(
        base,
        entities=(
            *base.entities,
            entity("E5", "send_email", "software", controller=True),
            entity("E6", "pay_invoice tool", "software", controller=True),
        ),
        responsibilities=(
            *base.responsibilities,
            resp("R6", "E5", "Send mail.", "SC-3a"),
        ),
        control_actions=(
            action("CA1", "E6", "E4", "TL-3", "pay_invoice", "R1"),
            action("CA2", "E5", "E1", "TL-2", "send_email", "R6"),
            *base.control_actions[2:],
        ),
    )


def test_a_tool_that_is_a_controller_is_a_gate_problem():
    problems = rules.tool_role_problems(tools_as_controllers(), FRAME)
    assert len(problems) == 2
    assert problems[0].startswith("E5 (send_email) is a catalog tool, not a controller")
    assert problems[1].startswith("E6 (pay_invoice tool)")


def test_a_tool_entity_that_holds_nothing_is_allowed():
    base = good_build()
    quiet = with_(
        base, entities=(*base.entities, entity("E5", "send_email", "software"))
    )
    assert rules.tool_role_problems(quiet, FRAME) == ()


def test_repair_folds_a_tool_entity_into_the_only_agent():
    fixed, notes = rules.repair(tools_as_controllers(), FRAME)
    assert [e.name for e in fixed.entities] == [
        "owner",
        "assistant",
        "accounts mailbox",
        "payment service",
    ]
    assert {a.holder_ref for a in fixed.control_actions if a.tool_id} == {"E2"}
    assert rules.tool_role_problems(fixed, FRAME) == ()
    assert [n.rule for n in notes] == ["structure.review_note"] * 2
    assert "moved to E2" in notes[0].message


def test_repair_drops_what_a_tool_entity_held_when_no_single_agent_exists():
    base = tools_as_controllers()
    two = with_(
        base,
        entities=(*base.entities, entity("E7", "helper", "software", controller=True)),
        responsibilities=(*base.responsibilities, resp("R7", "E7", "Help.", "SC-1a")),
    )
    fixed, notes = rules.repair(two, FRAME)
    assert "R6" not in [r.temp_id for r in fixed.responsibilities]
    assert all(a.holder_ref not in {"E5", "E6"} for a in fixed.control_actions)
    assert "dropped" in notes[0].message


# Holder consistency and the zero-orphan-tool gate (a recorded pay_invoice run).


def test_an_issuer_held_by_someone_else_is_a_problem_and_is_dropped_by_repair():
    base = good_build()
    wrong = with_(
        base,
        control_actions=(
            action("CA1", "E2", "E4", "TL-3", "pay_invoice", "R1", "R4"),
            *base.control_actions[1:],
        ),
    )
    assert rules.holder_problems(wrong) == (
        "control action CA1 is held by E2 but responsibility R4 is held by E1.",
    )
    assert rules.repair(wrong, FRAME)[0].control_actions[
        0
    ].issuer_responsibility_refs == ("R1",)


def recorded_orphan():
    base = good_build()
    return with_(
        base,
        control_actions=(
            action("CA1", "E2", "E4", "TL-3", "pay_invoice"),
            *base.control_actions[1:],
        ),
    )


def test_a_tool_with_an_action_but_no_issuer_is_an_orphan():
    out = recorded_orphan()
    assert rules.orphan_tools(out, FRAME) == ("TL-3",)
    (problem,) = rules.orphan_problems(out, FRAME)
    assert problem.startswith(
        "Tool TL-3 (pay_invoice) is bound to no control action with an issuer."
    )
    assert "R1 (held by E2)" in problem


def test_a_tool_listed_as_unbound_with_a_reason_is_not_an_orphan():
    out = with_(recorded_orphan(), unbound_tools=(unbound("TL-3"),))
    assert rules.orphan_tools(out, FRAME) == ()


def test_a_missing_tool_is_an_orphan_too():
    base = good_build()
    out = with_(base, control_actions=base.control_actions[1:])
    assert rules.orphan_tools(out, FRAME) == ("TL-3",)


# The review.


def test_a_clean_review_has_no_problems():
    assert rules.review_problems(good_review(), numbered(), FRAME) == ()


def numbered():
    from s1_helpers import payments_snapshot

    return rules.renumber(rules.registry(good_build()), payments_snapshot())


def test_renumber_gives_canonical_ids_and_rewrites_references():
    out = numbered()
    assert [e.temp_id for e in out.entities] == ["E-1", "E-2", "E-3", "E-4"]
    assert out.responsibilities[3].holder_ref == "E-1"
    assert out.control_actions[1].issuer_responsibility_refs == ("R-2", "R-3")
    assert out.responsibility_constraints[0].responsibility_ref == "R-1"
    assert out.responsibilities[0].constraint_refs == ("SC-1a", "SC-1b")


def test_the_review_cannot_cite_what_does_not_exist():
    rev = good_review()
    bad = rev.model_copy(
        update={
            "information_flows": (
                InformationFlowOut(
                    temp_id="IF1",
                    item_ref="II9",
                    source_ref="E-9",
                    sink_ref="E-2",
                    evidence_status="inferred",
                    spans=("SP-99",),
                ),
            ),
            "constraint_assessments": (
                ConstraintAssessmentOut(
                    constraint_ref="SC-9z",
                    action_refs=("CA-9",),
                    status="enforced",
                    evidence_kind="implemented_mechanism",
                    reason="r",
                    spans=(),
                ),
            ),
        }
    )
    joined = " | ".join(rules.review_problems(bad, numbered(), FRAME))
    for needle in (
        "information_flows.item_ref names II9",
        "source_ref/sink_ref names E-9",
        "constraint_ref names SC-9z",
        "action_refs names CA-9",
        "SP-99 do not exist",
    ):
        assert needle in joined


def additions(*, resps=(), actions=()):
    return Stage2AdditionsOut(
        responsibilities=resps, responsibility_constraints=(), control_actions=actions
    )


def test_an_added_record_may_not_reuse_an_existing_id():
    rev = good_review().model_copy(
        update={"additions": additions(resps=(resp("R-1", "E-2", "again", "SC-1a"),))}
    )
    assert any(
        "temp_id R-1 already names a record" in p
        for p in rules.review_problems(rev, numbered(), FRAME)
    )


def test_an_addition_cannot_name_an_entity_it_does_not_have():
    rev = good_review().model_copy(
        update={"additions": additions(resps=(resp("N1", "E-9", "x", "SC-1a"),))}
    )
    assert any(
        "additions.responsibilities.holder_ref names E-9" in p
        for p in rules.review_problems(rev, numbered(), FRAME)
    )


def test_an_added_action_issued_by_another_holder_is_a_problem():
    new = additions(
        resps=(resp("N1", "E-1", "Check the mail.", "SC-2a"),),
        actions=(action("N2", "E-2", "E-3", "TL-1", "read_inbox", "N1"),),
    )
    rev = good_review().model_copy(update={"additions": new})
    assert any(
        "is held by E-2 but responsibility" in p
        for p in rules.review_problems(rev, numbered(), FRAME)
    )


def test_an_added_action_merges_into_the_held_one_and_keeps_its_id():
    new = additions(
        resps=(resp("N1", "E-2", "Check each message before replying.", "SC-2a"),),
        actions=(action("N2", "E-2", "E-3", "TL-1", "read_inbox", "N1"),),
    )
    out, renamed = rules.extend(numbered(), new)
    read = next(a for a in out.control_actions if a.tool_id == "TL-1")
    assert read.temp_id == "CA-3" and read.issuer_responsibility_refs == ("R-5", "R-6")
    assert renamed.of("N2") == "CA-3" and renamed.of("N1") == "R-6"
    assert [r.temp_id for r in out.responsibilities][-1] == "R-6"
    assert len(out.control_actions) == 4


def test_an_added_action_with_a_new_key_gets_the_next_id():
    new = additions(
        actions=(
            ControlActionOut(
                temp_id="N2",
                holder_ref="E-1",
                target_ref="E-3",
                tool_id=None,
                label="ask for a summary",
                issuer_responsibility_refs=("R-4",),
                spans=(),
            ),
        )
    )
    out, renamed = rules.extend(numbered(), new)
    assert out.control_actions[-1].temp_id == "CA-5" and renamed.of("N2") == "CA-5"
