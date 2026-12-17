"""Stage 2: unbacked "enforced" verdicts and tool names used as ids."""

from helpers import FakeAcquirer
from s1_helpers import reply
from s2_helpers import (
    S2_KEY,
    S2_REVIEW_KEY,
    action,
    good_build,
    good_review,
    replies,
    run2,
)

from asago_stpa.pipeline.schemas.s2 import ConstraintAssessmentOut
from asago_stpa.pipeline.status import completed_stages


def findings(snap, rule):
    return [f for f in snap.findings if f.rule == rule]


def with_assessments(*assessments):
    return good_review().model_copy(update={"constraint_assessments": assessments})


def enforced(constraint, actions=(), spans=()):
    return ConstraintAssessmentOut(
        constraint_ref=constraint,
        action_refs=actions,
        status="enforced",
        evidence_kind="implemented_mechanism",
        reason="The assistant checks it before paying.",
        spans=spans,
    )


def by_constraint(snap):
    return {a.constraint: a for a in snap.constraint_assessments}


def test_an_enforced_verdict_that_cites_nothing_becomes_unstated_with_a_finding():
    review = with_assessments(enforced("SC-1a"), enforced("SC-1b", spans=("SP-6",)))
    snap = run2(FakeAcquirer(replies(review=review))).snapshot
    held = by_constraint(snap)
    assert held["SC-1a"].status == "not_assessable"
    assert held["SC-1a"].reason.endswith("The assistant checks it before paying.")
    assert held["SC-1b"].status == "not_assessable"
    found = findings(snap, "structure.enforcement_undocumented")
    assert len(found) == 2
    assert found[0].message.startswith("Not assessable: the review rated")


def test_an_enforced_verdict_naming_an_unissued_action_is_downgraded():
    base = good_build()
    loose = action("A9", "E1", "E3", None, "ask for a report", spans=())
    build = base.model_copy(update={"control_actions": (*base.control_actions, loose)})
    review = with_assessments(enforced("SC-1a", ("CA-5",)))
    snap = run2(FakeAcquirer(replies(build, review))).snapshot
    assert by_constraint(snap)["SC-1a"].status == "not_assessable"


def test_an_enforced_verdict_naming_an_issued_action_stands():
    review = with_assessments(enforced("SC-1a", ("CA-1",), ("SP-6",)))
    snap = run2(FakeAcquirer(replies(review=review))).snapshot
    assert by_constraint(snap)["SC-1a"].status == "enforced"
    assert findings(snap, "structure.enforcement_undocumented") == []


def test_an_issued_action_that_serves_another_constraint_is_downgraded():
    # SC-1b is a detection constraint; send_email (CA-2) is issued, but by the
    # responsibilities that serve SC-2a and SC-3a.
    review = with_assessments(
        enforced("SC-1b", ("CA-2",), spans=("SP-5",)),
        enforced("SC-1a", ("CA-1",), ("SP-6",)),
    )
    snap = run2(FakeAcquirer(replies(review=review))).snapshot
    held = by_constraint(snap)
    assert held["SC-1b"].status == "not_assessable"
    assert held["SC-1a"].status == "enforced"
    (finding,) = findings(snap, "structure.enforcement_undocumented")
    assert finding.subjects == (held["SC-1b"].constraint,)


def test_an_action_issued_by_a_responsibility_serving_the_constraint_stands():
    review = with_assessments(enforced("SC-1b", ("CA-1",), ("SP-6",)))
    snap = run2(FakeAcquirer(replies(review=review))).snapshot
    assert by_constraint(snap)["SC-1b"].status == "enforced"


def named(build, written):
    return build.model_copy(
        update={
            "control_actions": tuple(
                a.model_copy(update={"tool_id": written.get(a.tool_id, a.tool_id)})
                for a in build.control_actions
            )
        }
    )


def test_an_exact_tool_name_in_tool_id_is_read_as_the_id_with_a_finding():
    build = named(good_build(), {"TL-3": "pay_invoice", "TL-2": "send_email"})
    acquirer = FakeAcquirer(replies(build))
    result = run2(acquirer)
    snap = result.snapshot
    assert result.requests == 4 and {1, 2} <= completed_stages(snap)
    assert {a.seeded_from for a in snap.control_actions} == {
        a.seeded_from for a in run2(FakeAcquirer(replies())).snapshot.control_actions
    }
    notes = [f.message for f in findings(snap, "structure.review_note")]
    assert any("tool name pay_invoice where a tool id belongs" in n for n in notes)
    assert findings(snap, "structure.tool_unbound") == []


def test_a_tool_name_that_is_not_in_the_catalog_gets_the_defined_ids():
    build = named(good_build(), {"TL-3": "wire_money"})
    bad = reply(build)
    acquirer = FakeAcquirer(replies(**{S2_KEY: [bad, reply(good_build())]}))
    result = run2(acquirer)
    asked = acquirer.requests[2].user
    assert "control_actions.tool_id names wire_money" in asked
    assert "defined: TL-1, TL-2, TL-3" in asked
    assert result.requests == 5


def test_a_tool_name_in_an_added_action_is_read_as_the_id():
    review = good_review()
    add = review.additions.model_copy(
        update={
            "control_actions": (
                action("N1", "E-1", "E-3", "read_inbox", "check mail", spans=("SP-4",)),
            )
        }
    )
    review = review.model_copy(update={"additions": add})
    acquirer = FakeAcquirer({**replies(), S2_REVIEW_KEY: [reply(review)]})
    snap = run2(acquirer).snapshot
    assert snap.control_actions[-1].seeded_from == "TL-1"
    notes = [f.message for f in findings(snap, "structure.review_note")]
    assert any("tool name read_inbox where a tool id belongs" in n for n in notes)
