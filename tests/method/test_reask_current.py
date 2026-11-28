"""A question asked again must leave one current allocation and one current flow.

`assign_responsibilities` makes the allocations of a responsibility and
`trace_control_paths` makes the control flow of an action. When a question is asked
again, the engine keeps what the new answer states again and gives the answer's
other records new ids, while the records of the replaced answer stay in the snapshot
as history. The readers that count allocations or union the flows of an action must
read what stands. Every test puts the replies through the engine as a run does.
"""

import pytest
from answer_helpers import answered
from ledger import ledger_helpers as h
from logic.logic_helpers import answer_record, ref
from method_helpers import rule_claim

from asago_stpa.aliasing import build_alias_table
from asago_stpa.core import apply, run_deterministic
from asago_stpa.inputs.tools import tool_elements
from asago_stpa.ledger.generate import questions_for
from asago_stpa.logic.candidates import _path_variables
from asago_stpa.logic.coordination import _shared_allocations, coordination_subjects
from asago_stpa.logic.current import live_snapshot
from asago_stpa.method.common import collection
from asago_stpa.method.derive_requirements import _effects_of
from asago_stpa.method.identify_loss_scenarios import _path_of, _process_reads
from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import QuestionDeps, QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added
from asago_stpa.model.structure import ResponsibilityAllocation
from asago_stpa.views.project import project, view_ids

ASSIGN = "assign_responsibilities"
TRACE = "trace_control_paths"
STATEMENT = "Approve an invoice before the assistant pays it."


def _assign(*holders: tuple[str, str], statement: str = STATEMENT) -> dict:
    return {
        "responsibilities": [
            {
                "handle": "n1",
                "statement": statement,
                "traces_to": ["SC-1a"],
                "serves": ["F-1"],
                "holders": [{"entity": e, "share": s} for e, s in holders],
            }
        ],
        "entities": [],
    }


def _holders_of(snap: Snapshot, responsibility: str = "R-1"):
    return [
        (a.holder, a.share)
        for a in snap.allocations
        if a.responsibility == responsibility
    ]


def _shared(snap: Snapshot) -> list[str]:
    return [s.subjects[0] for s in _shared_allocations(snap)]


# F4: allocations.


def test_an_assignment_asked_again_with_the_same_holder_keeps_one_allocation(
    pay_snapshot_candidates,
):
    one = answered(pay_snapshot_candidates, ASSIGN, "SC-1a", **_assign(("E-1", "sole")))
    two = answered(one, ASSIGN, "SC-1a", **_assign(("E-1", "sole")))
    assert two.allocations == one.allocations
    assert [a.id for a in two.allocations] == ["RAL-1"]
    assert _shared(two) == _shared(live_snapshot(two)) == []


def test_an_assignment_asked_again_with_another_holder_leaves_one_live_allocation(
    pay_snapshot_candidates,
):
    one = answered(pay_snapshot_candidates, ASSIGN, "SC-1a", **_assign(("E-1", "sole")))
    two = answered(one, ASSIGN, "SC-1a", **_assign(("E-1", "sole")))
    three = answered(two, ASSIGN, "SC-1a", **_assign(("E-2", "sole")))
    assert [r.id for r in three.responsibilities] == ["R-1"]
    assert [(a.id, a.holder) for a in three.allocations] == [
        ("RAL-1", "E-1"),
        ("RAL-2", "E-2"),
    ]
    live = live_snapshot(three)
    assert [(a.id, a.holder) for a in live.allocations] == [("RAL-2", "E-2")]
    assert _shared(live) == []


def test_a_holder_that_goes_back_is_the_only_live_holder(pay_snapshot_candidates):
    snap = pay_snapshot_candidates
    for holder in ("E-1", "E-2", "E-1"):
        snap = answered(snap, ASSIGN, "SC-1a", **_assign((holder, "sole")))
    assert [(a.id, a.holder) for a in snap.allocations] == [
        ("RAL-1", "E-1"),
        ("RAL-2", "E-2"),
        ("RAL-3", "E-1"),
    ]
    live = live_snapshot(snap)
    assert [a.id for a in live.allocations] == ["RAL-3"]
    assert _shared(live) == []


def test_two_holders_in_one_answer_are_shared(pay_snapshot_candidates):
    snap = answered(
        pay_snapshot_candidates,
        ASSIGN,
        "SC-1a",
        **_assign(("E-1", "sole"), ("E-2", "backup")),
    )
    assert _shared(snap) == ["R-1"]


def test_one_holder_with_two_shares_is_not_shared(pay_snapshot_candidates):
    snap = answered(
        pay_snapshot_candidates,
        ASSIGN,
        "SC-1a",
        **_assign(("E-1", "sole"), ("E-1", "backup")),
    )
    assert _holders_of(snap) == [("E-1", "sole"), ("E-1", "backup")]
    assert _shared(snap) == []


def _replaced_allocation(snap: Snapshot) -> Snapshot:
    """`RAL-9`, the allocation of `R-2` to the owner `E-1`, cites the answer `ANS-8`
    that `ANS-9` replaced; `RAL-2` gives `R-2` to `E-2` and cites no answer."""
    asked = QuestionKey(action=ASSIGN, subject="SC-1a")
    older = ResponsibilityAllocation(
        id="RAL-9",
        responsibility="R-2",
        holder="E-1",
        share="sole",
        basis="inference",
        derived_from=(ref("answer", "ANS-8"),),
    )
    answers = (
        answer_record("ANS-8", asked, QuestionDeps()),
        answer_record("ANS-9", asked, QuestionDeps()),
    )
    held = with_added(snap, *answers)
    return held.model_copy(update={"allocations": (older, *snap.allocations)})


def _aliases(snap: Snapshot, family: str, key: QuestionKey):
    return build_alias_table(snap, view_ids(snap, family, key))


def test_the_loop_view_lists_the_live_holder_of_a_responsibility_once(
    pay_snapshot_loops,
):
    snap = _replaced_allocation(pay_snapshot_loops)
    key = QuestionKey(action="assess_loop_conditions", subject="X-1")
    view = project(
        snap,
        "assess_loop_conditions",
        key,
        _aliases(snap, "assess_loop_conditions", key),
    )
    held = [(line.responsibility, line.holder) for line in view.holders]
    assert ("R-2", "E-2") in held
    assert [line for line in held if line[0] == "R-2"] == [("R-2", "E-2")]


def _two_holders_one_replaced(snap: Snapshot) -> Snapshot:
    """`RAL-1` gave `R-1` to `E-1` by `ANS-8`, which `ANS-9` replaced; `RAL-3`
    gives it to `E-2`."""
    asked = QuestionKey(action=ASSIGN, subject="SC-1a")
    first = snap.allocations[0]
    older = first.model_copy(update={"derived_from": (ref("answer", "ANS-8"),)})
    held = with_added(
        snap,
        answer_record("ANS-8", asked, QuestionDeps()),
        answer_record("ANS-9", asked, QuestionDeps()),
    )
    rest = tuple(a for a in held.allocations if a.id != first.id)
    return held.model_copy(update={"allocations": (older, *rest)})


def test_a_responsibility_whose_other_allocation_is_replaced_is_no_coordination_subject(
    pay_snapshot_two_holders,
):
    plain = coordination_subjects(pay_snapshot_two_holders)
    assert ("R-1",) in [s.subjects for s in plain if s.kind == "shared_responsibility"]
    snap = _two_holders_one_replaced(pay_snapshot_two_holders)
    asked = questions_for(snap, by_name("assess_coordination"))
    assert ("shared_responsibility", "R-1") not in [
        (q.key.scope, q.key.subject) for q in asked
    ]


def test_the_coordination_view_lists_no_replaced_allocation_and_no_replaced_holder(
    pay_snapshot_two_holders,
):
    snap = _two_holders_one_replaced(pay_snapshot_two_holders)
    key = QuestionKey(
        action="assess_coordination", subject="R-1", scope="shared_responsibility"
    )
    view = project(
        snap, "assess_coordination", key, _aliases(snap, "assess_coordination", key)
    )
    shown = [item.ref for item in view.records]
    assert "RAL-1" not in shown
    assert "RAL-3" in shown
    assert "E-2" in shown
    assert shown.count("E-2") == 1


# F3: control flows.


def _path(recipient="E-3", via="same", item="payment instruction"):
    return {
        "recipient": recipient,
        "path": [recipient] if via == "same" else via,
        "effects": [{"variable": "X-4", "result": "the payment settles"}],
        "dispatch_delay": None,
        "delay": {"amount": 2, "unit": "minute"},
        "withdrawable": False,
        "binding": "unknown",
        "carried": [{"item": item, "describes": ["X-4"]}],
        "spans": [],
    }


@pytest.fixture
def traceable(pay_snapshot_rendered: Snapshot, pay_catalog) -> Snapshot:
    """The rendered snapshot with the tool inventory and no control flow, so the
    path question of `CA-1` is the first to make one. `UCA-1` and `UCA-2` have no
    seed yet."""
    source = pay_snapshot_rendered.input.model_copy(update={"tools": pay_catalog})
    held = pay_snapshot_rendered.model_copy(
        update={"input": source, "control_flows": ()}
    )
    return with_added(held, *tool_elements(pay_catalog))


def _flows_of(snap: Snapshot, action: str = "CA-1"):
    return [
        (f.id, f.recipient, f.via) for f in snap.control_flows if f.action == action
    ]


def _seeded_paths(snap: Snapshot) -> set:
    """The paths of the class 3 seeds the seeding step makes on `snap`, as the
    engine runs it: on the whole snapshot."""
    seeded = apply(snap, run_deterministic(snap, h.item(snap, "seed_scenarios")))
    return {
        s.path if isinstance(s.path, tuple) else "open"
        for s in seeded.seeds
        if s.scenario_class == 3
    }


def test_a_path_asked_again_with_the_same_answer_keeps_one_flow(traceable):
    one = answered(traceable, TRACE, "CA-1", **_path())
    two = answered(one, TRACE, "CA-1", **_path())
    assert two.control_flows == one.control_flows
    assert two.information_items == one.information_items
    assert two.claims == one.claims
    assert _flows_of(two) == [("CF-1", "E-3", ("E-3",))]
    assert _path_of(two, get(two, "CA-1")) == ("E-3",)
    assert _effects_of(two, "CA-1") == ("CF-1|effect",)
    assert _seeded_paths(two) == {("E-3",)}


def test_a_path_asked_again_with_another_recipient_has_the_new_path(traceable):
    one = answered(traceable, TRACE, "CA-1", **_path())
    two = answered(one, TRACE, "CA-1", **_path(recipient="E-4"))
    assert [f[0] for f in _flows_of(two)] == ["CF-1", "CF-2"]
    assert [f.id for f in live_snapshot(two).control_flows] == ["CF-2"]
    assert _path_of(two, get(two, "CA-1")) == ("E-4",)
    assert _effects_of(two, "CA-1") == ("CF-2|effect",)
    assert _seeded_paths(two) == {("E-4",)}


def test_a_path_asked_again_with_another_carried_item_keeps_the_flow(traceable):
    one = answered(traceable, TRACE, "CA-1", **_path())
    two = answered(one, TRACE, "CA-1", **_path(item="a refund instruction"))
    assert _flows_of(two) == _flows_of(one)
    assert [i.label for i in live_snapshot(two).information_items][-1:] == [
        "a refund instruction"
    ]
    assert _path_of(two, get(two, "CA-1")) == ("E-3",)
    assert _effects_of(two, "CA-1") == ("CF-1|effect",)
    assert _seeded_paths(two) == {("E-3",)}


def test_a_path_that_was_open_and_is_closed_has_a_path(traceable):
    one = answered(traceable, TRACE, "CA-1", **_path(via=None))
    assert _path_of(one, get(one, "CA-1")) is None
    assert _seeded_paths(one) == {"open"}
    two = answered(one, TRACE, "CA-1", **_path())
    assert [f[0] for f in _flows_of(two)] == ["CF-1", "CF-2"]
    assert _path_of(two, get(two, "CA-1")) == ("E-3",)
    assert _seeded_paths(two) == {("E-3",)}


def test_a_path_that_was_closed_and_is_open_has_no_path(traceable):
    one = answered(traceable, TRACE, "CA-1", **_path())
    two = answered(one, TRACE, "CA-1", **_path(via=None))
    assert _path_of(two, get(two, "CA-1")) is None
    assert _seeded_paths(two) == {"open"}


def test_a_replaced_flow_that_a_claim_still_names_is_no_current_flow(traceable):
    """The decision rule of the controller names `CF-1`, and the claim stands until
    the profile question is asked again, so the live snapshot still holds `CF-1`."""
    one = answered(traceable, TRACE, "CA-1", **_path(via=None))
    two = answered(one, TRACE, "CA-1", **_path())
    named = with_added(two, rule_claim("CL-90", "CF-1", "issue"))
    live = live_snapshot(named)
    assert [f.id for f in live.control_flows] == ["CF-1", "CF-2"]
    assert _path_of(live, get(live, "CA-1")) == ("E-3",)
    assert _path_of(named, get(named, "CA-1")) == ("E-3",)
    assert _effects_of(live, "CA-1") == ("CF-2|effect",)
    assert _seeded_paths(named) == {("E-3",)}


@pytest.fixture
def renamed(traceable: Snapshot) -> Snapshot:
    """The live snapshot after the path of `CA-1` went from `E-3` to `E-4` and a
    decision rule that stands still names the replaced flow `CF-1`."""
    one = answered(traceable, TRACE, "CA-1", **_path())
    two = answered(one, TRACE, "CA-1", **_path(recipient="E-4"))
    live = live_snapshot(with_added(two, rule_claim("CL-90", "CF-1", "issue")))
    assert [f.id for f in live.control_flows] == ["CF-1", "CF-2"]
    return live


def test_the_variables_of_the_path_are_those_of_the_current_flow(renamed):
    """`X-4` is a variable of `E-3`, the recipient of the replaced flow."""
    assert _path_variables(renamed, "CA-1") == frozenset()


def test_a_replaced_flow_makes_no_process_of_the_controller(renamed):
    """`E-2` holds the issuer of `CA-1`; `E-3` and `E-4` would be two processes."""
    kinds = [s.kind for s in coordination_subjects(renamed)]
    assert "multi_process" not in kinds


def test_the_seed_reads_the_entity_of_the_current_flow_only(renamed):
    seeded = apply(
        renamed, run_deterministic(renamed, h.item(renamed, "seed_scenarios"))
    )
    seed = next(s for s in seeded.seeds if s.scenario_class == 3)
    entities, reads = _process_reads(seeded, seed)
    assert [e.id for e in entities] == ["E-4"]
    assert reads == (collection("control_flows", (get(seeded, "CF-2"),)),)


def test_the_coordination_view_lists_the_current_flow_only(renamed):
    key = QuestionKey(
        action="assess_coordination", subject="E-2", scope="multi_process"
    )
    view = project(
        renamed,
        "assess_coordination",
        key,
        _aliases(renamed, "assess_coordination", key),
    )
    shown = [item.ref for item in view.records]
    assert "CF-2" in shown
    assert "CF-1" not in shown
