"""An action whose procedure cites sentences shows them in its base view.

A question that asks the model to cite sentences must not leave them out of its
view, or each question costs an extra request to ask for them. The table
`SHOWN_BY_DEFAULT` names those actions, and the action then offers no extension
for what its view shows.
"""

from depgraph import view_growth as vg

from asago_stpa.method.registry import ACTION_SPECS
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.prompts.render import offered_extensions
from asago_stpa.views import project

ENFORCEMENT = "assess_constraint_enforcement"
FAMILY = "assess_loop_conditions"


def _final() -> Snapshot:
    return dict(vg.snapshots())["payments-tools"]


def _key(snap: Snapshot) -> QuestionKey:
    constraint = snap.system_constraints[0].id
    return QuestionKey(action=ENFORCEMENT, subject=constraint)


def test_the_enforcement_view_shows_the_sentences_without_an_extension() -> None:
    snap = _final()
    base = vg.view_of(snap, FAMILY, _key(snap), frozenset())
    assert base.spans
    assert {line.text for line in base.spans} <= {s.text for s in snap.spans}


def test_the_enforcement_view_does_not_change_when_spans_are_named() -> None:
    snap = _final()
    base = vg.view_of(snap, FAMILY, _key(snap), frozenset())
    named = vg.view_of(snap, FAMILY, _key(snap), frozenset({"spans"}))
    assert base == named


def test_the_enforcement_action_offers_no_extension_for_its_sentences() -> None:
    spec = next(s for s in ACTION_SPECS if s.name == ENFORCEMENT)
    assert "spans" not in offered_extensions(FAMILY, spec)


def test_no_action_shows_a_kind_in_its_base_view_and_offers_it() -> None:
    snap = _final()
    for action, kinds in project.SHOWN_BY_DEFAULT:
        spec = next(s for s in ACTION_SPECS if s.name == action)
        offered = set(offered_extensions(spec.family, spec))
        assert not offered & set(kinds), action
        key = QuestionKey(action=action, subject=snap.system_constraints[0].id)
        base = vg.view_of(snap, spec.family, key, frozenset())
        assert all(getattr(base, kind) is not None for kind in kinds), action
