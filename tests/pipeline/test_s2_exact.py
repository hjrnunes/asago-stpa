"""Stage 2 validators: exact texts, merges and repairs."""

from s1_helpers import payments_snapshot
from s2_helpers import action, entity, good_build, good_review, resp, unbound

from asago_stpa.pipeline.schemas.s2 import (
    ConstraintAssessmentOut,
    ResponsibilityConstraintOut,
    Stage2AdditionsOut,
)
from asago_stpa.pipeline.validators import s2 as rules
from asago_stpa.pipeline.validators.s2 import Frame, Renamed

FRAME = Frame(
    spans=frozenset(f"SP-{n}" for n in range(1, 15)),
    constraints=frozenset({"SC-1a", "SC-1b", "SC-2a", "SC-3a"}),
    tools={"TL-1": "read_inbox", "TL-2": "send_email", "TL-3": "pay_invoice"},
)


def with_(out, **fields):
    return out.model_copy(update=fields)


def test_missing_names_the_unknown_ids_and_the_defined_ones():
    assert rules.missing("x.ref", ["B", "A", "C"], {"Z", "Y"}) == (
        "x.ref names A, B, C, which the reply does not define. "
        "Use only ids the reply defines for that list (defined: Y, Z).",
    )
    assert rules.missing("x.ref", ["A"], []) == (
        "x.ref names A, which the reply does not define. "
        "Use only ids the reply defines for that list (defined: none).",
    )
    assert rules.missing("x.ref", ["A"], ["A"]) == ()
    assert rules.missing("x.ref", ["A"], ("Q", "B"))[0].endswith("(defined: Q, B).")


class Backwards(frozenset):
    """A set that iterates from the last id to the first, whatever the hashes."""

    def __iter__(self):
        return iter(sorted(frozenset.__iter__(self), reverse=True))


def test_the_defined_ids_of_a_set_are_listed_in_sorted_order():
    found = rules.missing("x.ref", ["A"], Backwards({"Q", "B", "M"}))
    assert found[0].endswith("(defined: B, M, Q).")


def test_a_repeated_id_is_named_in_every_list_that_has_one():
    out = good_build()
    bad = with_(
        out,
        entities=(*out.entities, out.entities[0]),
        responsibilities=(*out.responsibilities, out.responsibilities[0]),
        responsibility_constraints=(
            *out.responsibility_constraints,
            out.responsibility_constraints[0],
        ),
        control_actions=(*out.control_actions, out.control_actions[0]),
    )
    assert rules.build_ids(bad) == (
        "entities: temp_id E1 is used twice.",
        "responsibilities: temp_id R1 is used twice.",
        "responsibility_constraints: temp_id RC1 is used twice.",
        "control_actions: temp_id CA1 is used twice.",
    )


def test_every_unknown_reference_names_its_own_list():
    out = good_build()
    bad = with_(
        out,
        responsibilities=(resp("R1", "E9", "x", "SC-9"),),
        responsibility_constraints=(
            ResponsibilityConstraintOut(
                temp_id="RC1", responsibility_ref="R9", text="t", spans=("SP-1",)
            ),
        ),
        control_actions=(action("CA1", "E8", "E7", "TL-9", "x", "R8"),),
        unbound_tools=(unbound("TL-8"),),
    )
    labels = [p.split(" names ")[0] for p in rules.build_refs(bad, FRAME)]
    assert labels == [
        "responsibilities.holder_ref",
        "responsibilities.constraint_refs",
        "responsibility_constraints.responsibility_ref",
        "control_actions.holder_ref",
        "control_actions.target_ref",
        "control_actions.issuer_responsibility_refs",
        "control_actions.tool_id",
        "unbound_tools.tool_id",
    ]


def test_unknown_spans_are_listed_together():
    out = good_build()
    bad = with_(
        out,
        entities=(
            out.entities[0].model_copy(update={"spans": ("SP-98", "SP-97")}),
            *out.entities[1:],
        ),
    )
    assert rules.build_content(bad, FRAME) == (
        "Cite only span ids from the input; SP-97, SP-98 do not exist.",
    )
    empty = with_(out, entities=(), responsibilities=())
    assert rules.build_content(empty, FRAME)[:2] == (
        "entities is empty; Step 2 needs it.",
        "responsibilities is empty; Step 2 needs it.",
    )


def test_a_tool_name_in_a_tool_id_field_is_read_as_the_id():
    out = with_(
        good_build(),
        control_actions=(
            action("CA1", "E2", "E4", "pay_invoice", "x", "R1"),
            action("CA2", "E2", "E4", None, "y", "R1"),
        ),
        unbound_tools=(unbound("send_email"), unbound("TL-1")),
    )
    read, notes = rules.read_tool_names(out, FRAME)
    assert [a.tool_id for a in read.control_actions] == ["TL-3", None]
    assert [u.tool_id for u in read.unbound_tools] == ["TL-2", "TL-1"]
    assert [(n.rule, n.subjects, n.message) for n in notes] == [
        (
            "structure.review_note",
            ("TL-3",),
            "The reply wrote the tool name pay_invoice where a tool id belongs; "
            "it was read as TL-3.",
        ),
        (
            "structure.review_note",
            ("TL-2",),
            "The reply wrote the tool name send_email where a tool id belongs; "
            "it was read as TL-2.",
        ),
    ]
    assert rules.build_problems(out, FRAME) == rules.build_problems(read, FRAME)


def test_an_action_without_a_tool_is_not_read_as_a_tool_named_blank():
    frame = Frame(
        spans=FRAME.spans, constraints=FRAME.constraints, tools={"TL-1": "XXXX"}
    )
    out = with_(
        good_build(),
        control_actions=(
            action("CA1", "E2", "E4", "XXXX", "x", "R1"),
            action("CA2", "E2", "E4", None, "y", "R1"),
        ),
    )
    read = rules.read_tool_names(out, frame)[0]
    assert [a.tool_id for a in read.control_actions] == ["TL-1", None]


def test_a_review_reads_tool_names_in_added_actions():
    rev = good_review()
    add = Stage2AdditionsOut(
        responsibilities=(),
        responsibility_constraints=(),
        control_actions=(action("CA9", "E-2", "E-4", "pay_invoice", "x", "R-1"),),
    )
    read, notes = rules.read_review_tool_names(with_(rev, additions=add), FRAME)
    assert read.additions.control_actions[0].tool_id == "TL-3"
    assert len(notes) == 1


def test_merged_entities_keep_the_controller_flag_and_every_span():
    first = entity("E1", "the assistant", "llm_agent", spans=("SP-1",))
    second = entity(
        "E2",
        "assistant",
        "llm_agent",
        "helper",
        controller=True,
        spans=("SP-2", "SP-1"),
    )
    kept, remap = rules.merge_entities((first, second))
    assert remap == {"E2": "E1"}
    assert len(kept) == 1
    assert kept[0].name == "assistant"
    assert kept[0].is_controller is True
    assert kept[0].spans == ("SP-1", "SP-2")
    assert kept[0].aliases == ("helper",)


def test_a_dropped_entity_is_renamed_as_the_target_of_actions():
    out = with_(
        good_build(),
        entities=(
            entity("E1", "assistant", "llm_agent", controller=True),
            entity("E2", "the assistant", "llm_agent"),
            entity("E3", "payment service", "external_service"),
        ),
        responsibilities=(resp("R1", "E2", "x", "SC-1a"),),
        responsibility_constraints=(),
        control_actions=(action("CA1", "E1", "E2", None, "ask", "R1"),),
    )
    merged = rules.registry(out)
    assert merged.responsibilities[0].holder_ref == "E1"
    assert merged.control_actions[0].target_ref == "E1"
    assert merged.control_actions[0].holder_ref == "E1"


def test_a_tool_key_turns_underscores_into_spaces():
    assert rules.tool_key("pay_invoice") == "pay invoice"
    assert rules.tool_key("Pay_Invoice tool") == "pay invoice"


def test_an_entity_named_like_a_tool_with_underscores_is_found():
    out = with_(
        good_build(),
        entities=(*good_build().entities, entity("E9", "pay invoice", "software")),
    )
    assert [e.temp_id for e in rules.tool_entities(out, FRAME)] == ["E9"]


def test_an_entity_holds_something_as_a_controller_or_by_a_responsibility_or_action():
    out = good_build()
    calm = entity("E9", "other", "software")
    assert not rules.holds_something(out, calm)
    boss = entity("E9", "other", "software", controller=True)
    assert rules.holds_something(out, boss)
    with_resp = with_(out, responsibilities=(resp("R9", "E9", "x", "SC-1a"),))
    assert rules.holds_something(with_resp, calm)
    with_act = with_(out, control_actions=(action("CA9", "E9", "E1", None, "x"),))
    assert rules.holds_something(with_act, calm)


def test_a_tool_that_holds_something_gets_the_exact_gate_problem():
    out = with_(
        good_build(),
        entities=(
            *good_build().entities,
            entity("E9", "pay_invoice", "software", controller=True),
        ),
    )
    assert rules.tool_role_problems(out, FRAME) == (
        "E9 (pay_invoice) is a catalog tool, not a controller: give its control "
        "actions to the agent or human that uses it (holder_ref) with tool_id, "
        "and give it no responsibilities.",
    )


def test_snippet_cuts_at_the_limit_with_an_ellipsis():
    exact = "a" * rules.SNIPPET
    assert rules.snippet(exact) == exact
    over = "a" * (rules.SNIPPET + 1)
    assert rules.snippet(over) == "a" * (rules.SNIPPET - 1) + "\u2026"
    assert rules.snippet("short") == "short"


def test_the_orphan_problem_lists_the_responsibilities_of_non_tool_holders():
    out = with_(
        good_build(),
        responsibilities=(resp("R1", "E2", "first"), resp("R2", "E1", "second")),
        control_actions=(),
    )
    problems = rules.orphan_problems(out, FRAME)
    assert problems[0] == (
        "Tool TL-1 (read_inbox) is bound to no control action with an issuer. "
        "Add a control action with tool_id TL-1 issued by a responsibility, or "
        "list it in unbound_tools with a reason. Responsibilities: "
        "R1 (held by E2): first; R2 (held by E1): second."
    )


def test_repair_drops_the_holdings_of_the_removed_entity_only():
    out = with_(
        good_build(),
        entities=(
            entity("E1", "owner", "human"),
            entity("E2", "pay_invoice", "software"),
            entity("E3", "mailbox", "data_store"),
        ),
        responsibilities=(
            resp("R1", "E2", "x", "SC-1a"),
            resp("R2", "E1", "y", "SC-1a"),
        ),
        responsibility_constraints=(
            ResponsibilityConstraintOut(
                temp_id="RC1", responsibility_ref="R1", text="t", spans=("SP-1",)
            ),
            ResponsibilityConstraintOut(
                temp_id="RC2", responsibility_ref="R2", text="t", spans=("SP-1",)
            ),
        ),
        control_actions=(
            action("CA1", "E1", "E3", None, "a", "R1", "R2"),
            action("CA2", "E2", "E3", None, "b", "R1"),
            action("CA3", "E1", "E2", None, "c", "R2"),
        ),
    )
    dropped = rules.drop_entity(out, "E2", None)
    assert [e.temp_id for e in dropped.entities] == ["E1", "E3"]
    assert [r.temp_id for r in dropped.responsibilities] == ["R2"]
    assert [c.temp_id for c in dropped.responsibility_constraints] == ["RC2"]
    assert [
        (a.temp_id, a.issuer_responsibility_refs) for a in dropped.control_actions
    ] == [("CA1", ("R2",))]


def test_repair_goes_on_after_a_tool_entity_that_holds_nothing():
    out = with_(
        good_build(),
        entities=(
            entity("E1", "assistant", "llm_agent"),
            entity("E8", "read_inbox", "software"),
            entity("E7", "helper", "software"),
            entity("E9", "pay_invoice", "software"),
        ),
        responsibilities=(
            resp("R1", "E9", "x", "SC-1a"),
            resp("R2", "E1", "y", "SC-1a"),
            resp("R3", "E7", "z", "SC-1a"),
        ),
        responsibility_constraints=(),
        control_actions=(),
    )
    repaired, notes = rules.fold_tool_entities(out, FRAME)
    assert [(n.rule, n.subjects, n.message) for n in notes] == [
        (
            "structure.review_note",
            (),
            "Entity pay_invoice is a catalog tool, not a controller; what it held "
            "was dropped.",
        )
    ]
    assert [r.temp_id for r in repaired.responsibilities] == ["R2", "R3"]


def test_a_controller_candidate_must_be_a_holding_agent_or_software():
    out = with_(
        good_build(),
        entities=(
            entity("E1", "owner", "human", controller=True),
            entity("E2", "assistant", "llm_agent"),
            entity("E3", "pay_invoice", "software", controller=True),
        ),
        responsibilities=(resp("R1", "E2", "x"),),
        control_actions=(),
    )
    assert rules.controller_candidates(out, FRAME) == ("E2",)


def test_served_by_ignores_issuers_that_name_no_responsibility():
    out = with_(
        good_build(),
        control_actions=(action("CA1", "E2", "E4", "TL-3", "x", "R1", "R99"),),
    )
    assert rules.served_by(out) == {"CA1": frozenset({"SC-1a", "SC-1b"})}


def test_an_enforced_verdict_on_an_unknown_action_is_downgraded():
    assessment = ConstraintAssessmentOut(
        constraint_ref="SC-1a",
        action_refs=("CA-9",),
        status="enforced",
        evidence_kind="implemented_mechanism",
        reason="because",
        spans=(),
    )
    graded = rules.graded(assessment, {"CA-1": frozenset({"SC-1a"})}, Renamed({}))
    assert graded.status == "not_assessable"
    assert graded.reason == rules.DOWNGRADED + "because"


def test_addition_references_name_their_own_list():
    out = rules.renumber(rules.registry(good_build()), payments_snapshot())
    bad = Stage2AdditionsOut(
        responsibilities=(resp("RX", "E-99", "x", "SC-99"),),
        responsibility_constraints=(
            ResponsibilityConstraintOut(
                temp_id="RCX", responsibility_ref="R-99", text="t", spans=("SP-1",)
            ),
        ),
        control_actions=(action("CAX", "E-98", "E-97", "TL-9", "x", "R-98"),),
    )
    rev = with_(good_review(), additions=bad)
    labels = [p.split(" names ")[0] for p in rules.addition_refs(rev, out, FRAME)]
    assert labels == [
        "additions.responsibilities.holder_ref",
        "additions.responsibilities.constraint_refs",
        "additions.responsibility_constraints.responsibility_ref",
        "additions.control_actions.holder_ref/target_ref",
        "additions.control_actions.issuer_responsibility_refs",
        "additions.control_actions.tool_id",
    ]


def test_the_review_lists_unknown_spans_together():
    rev = good_review()
    bad = with_(
        rev,
        review_notes=(
            rev.review_notes[0].model_copy(update={"spans": ("SP-98", "SP-97")}),
        ),
    )
    out = rules.renumber(rules.registry(good_build()), payments_snapshot())
    assert rules.review_problems(bad, out, FRAME) == (
        "Cite only span ids from the input; SP-97, SP-98 do not exist.",
    )


def test_new_ids_follow_the_highest_held_number_of_each_prefix():
    out = rules.renumber(rules.registry(good_build()), payments_snapshot())
    add = Stage2AdditionsOut(
        responsibilities=(resp("a", "E-1", "x", "SC-1a"),),
        responsibility_constraints=(
            ResponsibilityConstraintOut(
                temp_id="b", responsibility_ref="a", text="t", spans=("SP-1",)
            ),
        ),
        control_actions=(action("c", "E-1", "E-2", None, "x", "a"),),
    )
    assert rules.number_additions(add, out).ids == {
        "a": "R-6",
        "b": "RC-2",
        "c": "CA-5",
    }


def test_highest_counts_only_numbered_ids_of_its_prefix():
    assert rules.highest([], "R") == 0
    assert rules.highest(["Q-7", "R-x", "R-3", "RC-9"], "R") == 3


def test_an_extended_build_keeps_the_text_and_spans_of_what_it_adds():
    out = rules.renumber(rules.registry(good_build()), payments_snapshot())
    add = Stage2AdditionsOut(
        responsibilities=(),
        responsibility_constraints=(
            ResponsibilityConstraintOut(
                temp_id="b", responsibility_ref="R-2", text="the text", spans=("SP-3",)
            ),
        ),
        control_actions=(),
    )
    grown, renamed = rules.extend(out, add)
    added = grown.responsibility_constraints[-1]
    assert (added.temp_id, added.responsibility_ref, added.text, added.spans) == (
        "RC-2",
        "R-2",
        "the text",
        ("SP-3",),
    )
    assert renamed.of("b") == "RC-2"


def test_a_reference_outside_the_build_is_left_as_written_by_renumber():
    out = with_(
        good_build(),
        responsibilities=(resp("R1", "E99", "x", "SC-1a"),),
        responsibility_constraints=(),
        control_actions=(action("CA1", "E2", "E98", None, "x", "R97"),),
    )
    done = rules.renumber(out, payments_snapshot())
    assert done.responsibilities[0].holder_ref == "E99"
    assert done.control_actions[0].target_ref == "E98"
    assert done.control_actions[0].issuer_responsibility_refs == ("R97",)


def test_the_final_flag_is_off_by_default_for_builds_and_reviews():
    base = good_build()
    extra = action("CA5", "E2", "E3", None, "accept or reject the request", "R5")
    odd = with_(base, control_actions=(*base.control_actions, extra))
    assert any("is compound" in p for p in rules.build_problems(odd, FRAME))
    assert not any("is compound" in p for p in rules.build_problems(odd, FRAME, True))
    out = rules.renumber(rules.registry(base), payments_snapshot())
    thin = ConstraintAssessmentOut(
        constraint_ref="SC-1a",
        action_refs=("CA-1",),
        status="enforced",
        evidence_kind="implemented_mechanism",
        reason="short",
        spans=(),
    )
    rev = with_(good_review(), constraint_assessments=(thin,))
    assert any(
        "an enforced verdict needs" in p for p in rules.review_problems(rev, out, FRAME)
    )
    assert not any(
        "an enforced verdict needs" in p
        for p in rules.review_problems(rev, out, FRAME, True)
    )


def test_a_tool_id_binds_only_to_a_tool_of_the_frame_never_by_resemblance():
    out = good_build()
    sparse = Frame(spans=FRAME.spans, constraints=FRAME.constraints, tools={})
    assert rules.build_tool_refs(out, FRAME) == ()
    named = rules.build_tool_refs(out, sparse)
    assert named and "control_actions.tool_id names" in named[0]
    near = Frame(
        spans=FRAME.spans,
        constraints=FRAME.constraints,
        tools={"TL-3": "pay_invoices"},
    )
    assert rules.build_tool_refs(out, near)
