"""Tests for the views over the unsafe control actions that stand.

The unsafe control actions of a table that a newer table of the action replaced
are history, and a view that lists the unsafe control actions of an analysis
lists the ones that stand.
"""

from views.view_helpers import reaching

from asago_stpa.model.base import cube
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.ucas import RegionJudgement
from asago_stpa.views.project import project

UNCITED = "explain_uncited_vulnerabilities"
REQUIREMENT = QuestionKey(action="assess_requirement_observability", subject="REQ-2")


def _rests_on_the_table(snap: Snapshot) -> Snapshot:
    """`UCA-1` rests on `RJ-1`, a judgement of the table `CT-1` of `CA-1`."""
    judged = RegionJudgement(
        id="RJ-1",
        action="CA-1",
        table="CT-1",
        type="provided",
        cube=cube({"X-1": ["revoked"]}),
        parameter=None,
        timing=None,
        duration=None,
        verdict="hazardous",
        vulnerabilities=("V-1",),
        scope_assumptions=(),
        rationale="Judged for the test.",
    )
    rests = get(snap, "UCA-1").model_copy(
        update={"rev": 2, "from_judgements": ("RJ-1",)}
    )
    return with_replaced(with_added(snap, judged), rests)


def _replaced(snap: Snapshot) -> Snapshot:
    """`snap` with a table of `CA-1` after `CT-1`."""
    return with_added(snap, get(snap, "CT-1").model_copy(update={"id": "CT-3"}))


def _uncited(snap: Snapshot, aliases):
    key = QuestionKey(action=UNCITED, subject="V-5")
    return project(reaching(snap), "explain_uncited_vulnerabilities", key, aliases)


def _requirement(snap: Snapshot, aliases):
    return project(snap, "derive_requirements", REQUIREMENT, aliases)


def test_the_uncited_view_lists_the_unsafe_control_actions_that_stand(
    pay_snap_requirements, pay_aliases
):
    snap = _rests_on_the_table(pay_snap_requirements)
    assert [u.ref for u in _uncited(snap, pay_aliases).ucas] == ["UCA-1"]


def test_the_uncited_view_leaves_out_an_unsafe_control_action_of_the_table_before(
    pay_snap_requirements, pay_aliases
):
    snap = _replaced(_rests_on_the_table(pay_snap_requirements))
    assert _uncited(snap, pay_aliases).ucas == ()


def test_the_requirement_view_holds_the_unsafe_control_actions_that_stand(
    pay_snap_requirements, pay_aliases
):
    view = _requirement(_rests_on_the_table(pay_snap_requirements), pay_aliases)
    assert [u.ref for u in view.ucas] == ["UCA-1"]
    assert [c.ref for c in view.constraints] == ["CC-1"]


def test_the_requirement_view_leaves_out_an_unsafe_control_action_of_the_table_before(
    pay_snap_requirements, pay_aliases
):
    snap = _replaced(_rests_on_the_table(pay_snap_requirements))
    view = _requirement(snap, pay_aliases)
    assert view.ucas == ()
    assert view.constraints == ()
    assert [s.ref for s in view.scenarios] == ["LS-3"]


def test_the_requirement_view_of_another_action_keeps_its_unsafe_control_action(
    pay_snap_requirements, pay_aliases
):
    snap = _rests_on_the_table(pay_snap_requirements)
    other = get(snap, "CT-2").model_copy(update={"id": "CT-3"})
    view = _requirement(with_added(snap, other), pay_aliases)
    assert [u.ref for u in view.ucas] == ["UCA-1"]
