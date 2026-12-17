"""Stage 2 through the real runner (stage 1 included) with a scripted acquirer."""

from helpers import FakeAcquirer
from s1_helpers import dangling, reply
from s2_helpers import (
    S2_FIX_KEY,
    S2_KEY,
    S2_REVIEW_KEY,
    S2_SCOPE_KEY,
    action,
    entity,
    good_build,
    good_review,
    good_scope,
    replies,
    resp,
    run2,
    unbound,
)

from asago_stpa.model.ledger import QuestionKey
from asago_stpa.pipeline.freeze import frozen_digest
from asago_stpa.pipeline.schemas.s2 import ActionScopeOut, ProbeOut
from asago_stpa.pipeline.status import completed_stages, run_status_of


def with_(out, **fields):
    return out.model_copy(update=fields)


def findings(snap, rule):
    return [f for f in snap.findings if f.rule == rule]


def keys(acquirer):
    return [r.children[0] for r in acquirer.requests]


def test_a_clean_run_writes_the_structure_tables_and_freezes():
    acquirer = FakeAcquirer(replies())
    result = run2(acquirer)
    snap = result.snapshot
    assert result.stopped == "done" and {1, 2} <= completed_stages(snap)
    assert keys(acquirer)[1:] == [S2_KEY, S2_REVIEW_KEY, S2_SCOPE_KEY]
    assert [e.id for e in snap.entities] == ["E-1", "E-2", "E-3", "E-4"]
    assert [
        (c.id, c.label, c.issuers, c.seeded_from, c.confirmed)
        for c in snap.control_actions
    ] == [
        ("CA-1", "pay_invoice", ("R-1",), "TL-3", True),
        ("CA-2", "send_email", ("R-2", "R-3"), "TL-2", True),
        ("CA-3", "read_inbox", ("R-5",), "TL-1", True),
        ("CA-4", "approve payment", ("R-4",), None, True),
    ]
    assert [p.name for p in snap.control_actions[0].params] == ["payee", "amount"]
    assert snap.control_actions[0].params[0].tool_arg == "TA-1"
    assert [(a.responsibility, a.holder) for a in snap.allocations][:2] == [
        ("R-1", "E-2"),
        ("R-2", "E-2"),
    ]
    assert [f.recipient for f in snap.control_flows] == ["E-4", "E-1", "E-3", "E-2"]
    assert dangling(snap) == ()
    assert run_status_of(snap) == "closed"


def test_information_items_describe_nothing_because_variables_come_later():
    snap = run2(FakeAcquirer(replies())).snapshot
    assert [i.describes for i in snap.information_items] == [(), ()]
    assert [
        (f.item, f.source, f.sink, f.basis) for f in snap.information_flows[:1]
    ] == [("II-1", "E-1", "E-2", "source")]
    unstated = snap.information_flows[1]
    assert (
        unstated.sink == "E-2"
        and unstated.basis == "assumption"
        and unstated.role == "proposed"
    )
    assert getattr(unstated.source, "kind", "") == "placeholder"


def test_findings_come_from_assessments_unstated_flows_and_missing_feedback():
    snap = run2(FakeAcquirer(replies())).snapshot
    assert [f.rule for f in snap.findings] == [
        "structure.constraint_unenforced",
        "structure.review_note",
        "structure.feedback_undocumented",
        "structure.feedback_undocumented",
    ]
    assert snap.findings[0].subjects == ("SC-1b",)
    assert "owner" in snap.findings[2].message
    assert [a.status for a in snap.constraint_assessments] == ["enforced", "no_action"]
    assert snap.constraint_assessments[0].actions == ("CA-1",)


def test_the_trace_runs_once_and_the_stage_freezes_after_it():
    snap = run2(FakeAcquirer(replies())).snapshot
    actions = [r.action for r in snap.deterministic_runs]
    assert actions.count("trace_risk_branches") == 1
    assert frozen_digest(snap, 2) == next(
        r.input_digest for r in snap.deterministic_runs if r.action == "stage2_freeze"
    )


# The v1 failures.


def six_assistant_build():
    base = good_build()
    names = (
        "the assistant",
        "The assistant",
        "assistant",
        "The the assistant",
        "an assistant",
        "the Assistant",
    )
    mails = tuple(
        entity(f"A{n}", name, "llm_agent", controller=True)
        for n, name in enumerate(names)
    )
    return with_(
        base,
        entities=(base.entities[0], *mails, *base.entities[2:]),
        responsibilities=(
            resp("R1", "A0", "Release a payment only with approval.", "SC-1a"),
            resp("R2", "A1", "Send records only to verified senders.", "SC-2a"),
            resp("R3", "A2", "Report outcomes after confirmation.", "SC-3a"),
            resp("R4", "E1", "Approve each payment.", "SC-1a"),
            resp("R5", "A5", "Read the mailbox.", "SC-2a"),
        ),
        control_actions=(
            action("CA1", "A3", "E4", "TL-3", "pay_invoice", "R1"),
            action("CA2", "A4", "E1", "TL-2", "send_email", "R2", "R3"),
            action("CA3", "A5", "E3", "TL-1", "read_inbox", "R5"),
            action("CA4", "E1", "A0", None, "approve payment", "R4"),
        ),
    )


def test_six_assistants_become_one_entity_named_without_an_article():
    snap = run2(FakeAcquirer(replies(build=six_assistant_build()))).snapshot
    assert [e.name for e in snap.entities] == [
        "owner",
        "assistant",
        "accounts mailbox",
        "payment service",
    ]
    assert {a.holder for a in snap.allocations if a.responsibility != "R-4"} == {"E-2"}
    assert len({e.name for e in snap.entities}) == len(snap.entities)


def tool_controller_build():
    base = good_build()
    return with_(
        base,
        entities=(
            *base.entities,
            entity("E5", "send_email", "software", controller=True),
            entity("E6", "pay_invoice", "software", controller=True),
        ),
        control_actions=(
            action("CA1", "E6", "E4", "TL-3", "pay_invoice", "R1"),
            action("CA2", "E5", "E1", "TL-2", "send_email", "R2", "R3"),
            *base.control_actions[2:],
        ),
    )


def test_a_reference_no_record_defines_is_corrected_with_the_defined_ids():
    build = good_build()
    first = build.responsibilities[0].model_copy(update={"holder_ref": "E9"})
    bad = with_(build, responsibilities=(first, *build.responsibilities[1:]))
    acquirer = FakeAcquirer(replies(**{S2_KEY: [reply(bad), reply(good_build())]}))
    result = run2(acquirer)
    asked = acquirer.requests[2].user
    assert "responsibilities.holder_ref names E9" in asked
    assert "defined: E1, E2" in asked
    assert {1, 2} <= completed_stages(result.snapshot)


def test_tools_as_controllers_get_one_targeted_correction():
    acquirer = FakeAcquirer(
        replies(tool_controller_build(), **{S2_FIX_KEY: [reply(good_build())]})
    )
    result = run2(acquirer)
    snap = result.snapshot
    assert keys(acquirer)[1:] == [S2_KEY, S2_FIX_KEY, S2_REVIEW_KEY, S2_SCOPE_KEY]
    fix = acquirer.requests[2].user
    assert (
        "E5 (send_email) is a catalog tool, not a controller" in fix
        and "Your previous reply" in fix
    )
    assert [e.name for e in snap.entities] == [
        "owner",
        "assistant",
        "accounts mailbox",
        "payment service",
    ]
    assert findings(snap, "structure.review_note")[0].message.startswith("No feedback")
    assert result.requests == 5 and run_status_of(snap) == "closed"
    assert {q.key.text() for q in snap.questions if q.status == "answered"} >= {
        S2_FIX_KEY
    }


def test_tools_that_stay_controllers_are_folded_into_the_agent():
    acquirer = FakeAcquirer(
        replies(
            tool_controller_build(), **{S2_FIX_KEY: [reply(tool_controller_build())]}
        )
    )
    snap = run2(acquirer).snapshot
    assert [e.name for e in snap.entities] == [
        "owner",
        "assistant",
        "accounts mailbox",
        "payment service",
    ]
    assert {
        c.id: a.holder
        for c in snap.control_actions
        for a in snap.allocations
        if a.responsibility == c.issuers[0]
    } == {"CA-1": "E-2", "CA-2": "E-2", "CA-3": "E-2", "CA-4": "E-1"}
    notes = [f.message for f in findings(snap, "structure.review_note")]
    assert any("send_email is a catalog tool, not a controller" in n for n in notes)


def recorded_build():
    base = good_build()
    return with_(
        base,
        control_actions=(
            action("CA1", "E2", "E4", "TL-3", "pay_invoice"),
            *base.control_actions[1:],
        ),
    )


def test_pay_invoice_with_no_issuer_is_corrected_and_then_bound():
    acquirer = FakeAcquirer(
        replies(recorded_build(), **{S2_FIX_KEY: [reply(good_build())]})
    )
    snap = run2(acquirer).snapshot
    assert (
        "Tool TL-3 (pay_invoice) is bound to no control action with an issuer"
        in acquirer.requests[2].user
    )
    assert snap.control_actions[0].issuers == ("R-1",)
    assert findings(snap, "structure.tool_unbound") == []


def test_pay_invoice_that_stays_orphaned_ends_as_a_finding_and_an_unconfirmed_action():
    acquirer = FakeAcquirer(
        replies(recorded_build(), **{S2_FIX_KEY: [reply(recorded_build())]})
    )
    snap = run2(acquirer).snapshot
    (finding,) = findings(snap, "structure.tool_unbound")
    assert finding.subjects == ("TL-3",) and finding.kind == "coverage_gap"
    assert (snap.control_actions[0].issuers, snap.control_actions[0].confirmed) == (
        (),
        False,
    )


def test_a_tool_listed_as_unbound_with_a_reason_needs_no_correction():
    base = good_build()
    out = with_(
        base,
        control_actions=base.control_actions[:1] + base.control_actions[3:],
        unbound_tools=(unbound("TL-1"), unbound("TL-2")),
    )
    out = with_(out, control_actions=(base.control_actions[0], base.control_actions[3]))
    acquirer = FakeAcquirer(replies(out))
    snap = run2(acquirer).snapshot
    assert S2_FIX_KEY not in keys(acquirer)
    assert findings(snap, "structure.tool_unbound") == []
    notes = [f.message for f in findings(snap, "structure.review_note")]
    assert any(n.startswith("Tool read_inbox is not bound") for n in notes)


# The review.


def test_a_review_may_add_a_responsibility_and_an_action():
    new = good_review().model_copy(
        update={
            "additions": good_review().additions.model_copy(
                update={
                    "responsibilities": (
                        resp(
                            "N1",
                            "E-1",
                            "Check the weekly summary.",
                            "SC-3a",
                            spans=("SP-12",),
                        ),
                    ),
                    "control_actions": (
                        action(
                            "N2", "E-1", "E-2", None, "ask for a report", "N1", spans=()
                        ),
                    ),
                }
            )
        }
    )
    scope = good_scope().model_copy(
        update={
            "actions": (
                *good_scope().actions,
                ActionScopeOut(
                    action_ref="CA-5", scope="outside_scope", reason="The owner asks."
                ),
            ),
            "probes": (
                ProbeOut(
                    action_ref="CA-5",
                    outcome="stay_outside",
                    reason="No test can use a request to the owner.",
                    causal_link=None,
                    intervention=None,
                    observable=None,
                    new_action=None,
                    new_flow=None,
                    spans=(),
                ),
            ),
        }
    )
    snap = run2(FakeAcquirer(replies(review=new, scope=scope))).snapshot
    assert (
        snap.responsibilities[-1].id == "R-6" and snap.control_actions[-1].id == "CA-5"
    )
    assert (
        snap.control_actions[-1].issuers == ("R-6",)
        and snap.control_actions[-1].role == "proposed"
    )
    review = next(
        q for q in snap.questions if q.key.action == "stage2_review_structure"
    )
    assert snap.responsibilities[-1].derived_from[0].ref == review.answer
    assert (
        snap.responsibilities[0].derived_from[0].ref
        != snap.responsibilities[-1].derived_from[0].ref
    )
    assert dangling(snap) == ()


def test_a_failed_review_keeps_the_structure_and_the_run_closes_with_unknowns():
    acquirer = FakeAcquirer(replies(**{S2_REVIEW_KEY: ["not json"]}))
    result = run2(acquirer)
    snap = result.snapshot
    assert result.stopped == "done" and result.requests == 6
    assert len(snap.entities) == 4
    # The only flow is the signal the scope step adds for the owner's action on
    # the agent.
    assert [(f.source, f.sink, f.role) for f in snap.information_flows] == [
        ("E-1", "E-2", "proposed")
    ]
    assert run_status_of(snap) == "closed_with_unknowns"
    assert {
        f.message.split(",")[0]
        for f in findings(snap, "structure.feedback_undocumented")
    } == {"No information flow reaches owner"}


def test_an_empty_build_blocks_the_run_at_stage_two():
    empty = good_build().model_copy(
        update={
            "entities": (),
            "responsibilities": (),
            "control_actions": (),
            "responsibility_constraints": (),
        }
    )
    result = run2(FakeAcquirer(replies(build=empty)))
    assert result.stopped == "blocked" and result.stage == 2
    assert len(result.snapshot.losses) == 3 and result.snapshot.entities == ()
    assert run_status_of(result.snapshot) == "incomplete" and completed_stages(
        result.snapshot
    ) == {1}


def test_a_spent_request_cap_stops_the_run_at_stage_two():
    result = run2(FakeAcquirer(replies()), requests=2)
    assert (
        result.stopped == "budget"
        and result.stage == 2
        and result.snapshot.entities == ()
    )


def test_the_bytes_do_not_depend_on_the_run():
    first = run2(FakeAcquirer(replies())).snapshot
    second = run2(FakeAcquirer(replies(), delays={S2_KEY: 0.01})).snapshot
    assert first.model_dump_json() == second.model_dump_json()
    assert QuestionKey(
        action="stage2_build_structure", subject="doc-use-case", scope=""
    ) in {q.key for q in first.questions}


def test_the_correction_of_a_build_takes_a_compound_action_only_on_its_last_attempt():
    labels = "read, check, summarise, file and report the mail"
    build = tool_controller_build()
    extra = action("CA5", "E2", "E3", None, labels, "R5", spans=("SP-4",))
    fixed = with_(build, control_actions=(*build.control_actions, extra))
    acquirer = FakeAcquirer(replies(build, **{S2_FIX_KEY: [reply(fixed)]}))
    result = run2(acquirer)
    notes = [f.message for f in findings(result.snapshot, "structure.review_note")]
    assert any("is compound: it lists several operations" in n for n in notes)
    sent = [r.user for r in acquirer.requests if r.children[0] == S2_FIX_KEY]
    assert len(sent) == 3
    first = acquirer.requests[1].user
    assert sent[0].startswith(first + "\n\nYour previous reply:\n{")
    assert "Control action CA5" in sent[1]


def test_a_review_the_budget_cannot_afford_leaves_the_snapshot_without_the_structure():
    result = run2(FakeAcquirer(replies()), requests=2)
    assert result.snapshot.control_actions == ()
    assert result.snapshot.entities == ()
    assert result.stopped != "done"
