"""What the default view of each structure question shows.

Everything a procedure or question of these families tells the model to read,
use or cite appears in the default view as text, and every id the answer can cite
has an alias there. A field group the family still offers as an extension stays
out of the default view.
"""

import pytest

from asago_stpa.method.registry import by_name
from asago_stpa.model.base import reference_fields
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import get, with_replaced
from asago_stpa.views.project import project as project_view
from asago_stpa.views.project import view_ids

BELIEF_FAMILY = "identify_beliefs_and_updates"
BELIEF_UPDATE_ACTIONS = (
    "identify_belief_updates",
    "trace_control_paths",
    "assess_belief_updates",
)
COORDINATION = "assess_coordination"
LOOP = "assess_loop_conditions"


def key_of(action: str, subject: str, scope: str = "") -> QuestionKey:
    return QuestionKey(action=action, subject=subject, scope=scope)


def view_of(snap, aliases, key, extensions=frozenset()):
    return project_view(snap, by_name(key.action).view, key, aliases, extensions)


def refs_of(items) -> list[str]:
    return [item.ref for item in items]


# The belief questions that read the sentences.


@pytest.mark.parametrize(
    ("action", "subject"),
    [
        ("identify_belief_updates", "B-1"),
        ("trace_control_paths", "CA-1"),
        ("assess_belief_updates", "BU-1"),
    ],
)
def test_a_belief_update_question_shows_every_sentence_by_default(
    pay_snap_requirements, pay_aliases, action, subject
):
    view = view_of(pay_snap_requirements, pay_aliases, key_of(action, subject))
    assert len(view.spans) == len(pay_snap_requirements.spans)
    assert all(line.text for line in view.spans)
    refs = view_ids(
        pay_snap_requirements, BELIEF_FAMILY, key_of(action, subject), frozenset()
    )
    assert refs.spans == {s.id for s in pay_snap_requirements.spans}


def test_the_belief_question_still_offers_its_sentences_as_an_extension(
    pay_snap_requirements, pay_aliases
):
    key = key_of("identify_beliefs", "R-2")
    plain = view_of(pay_snap_requirements, pay_aliases, key)
    wide = view_of(pay_snap_requirements, pay_aliases, key, frozenset({"spans"}))
    assert plain.spans is None and wide.spans
    assert by_name("identify_beliefs").allowed_extensions == ("spans", "tool_schema")


@pytest.mark.parametrize("action", BELIEF_UPDATE_ACTIONS)
def test_a_belief_update_action_no_longer_allows_the_sentence_extension(action):
    assert by_name(action).allowed_extensions == ("tool_schema",)


def test_the_update_question_shows_the_flows_about_the_variables_of_the_belief(
    pay_snap_requirements, pay_aliases
):
    key = key_of("identify_belief_updates", "B-1")
    view = view_of(pay_snap_requirements, pay_aliases, key)
    belief = get(pay_snap_requirements, "B-1")
    items = {
        item.id: item
        for item in pay_snap_requirements.information_items
        if set(item.describes) & set(belief.represents)
    }
    flows = {f.id for f in pay_snap_requirements.information_flows if f.item in items}
    assert flows and flows <= set(refs_of(view.flows))
    assert {e.ref for e in view.entities} == {
        e.id for e in pay_snap_requirements.entities
    }


def test_the_path_question_names_the_entities_a_path_can_cross(
    pay_snap_requirements, pay_aliases
):
    key = key_of("trace_control_paths", "CA-1")
    view = view_of(pay_snap_requirements, pay_aliases, key)
    assert all(e.text for e in view.entities)
    assert {e.ref for e in view.entities} == {
        e.id for e in pay_snap_requirements.entities
    }


def test_the_assessment_shows_the_flow_of_its_own_update(
    pay_snap_requirements, pay_aliases
):
    view = view_of(
        pay_snap_requirements, pay_aliases, key_of("assess_belief_updates", "BU-1")
    )
    assert refs_of(view.flows) == [get(pay_snap_requirements, "BU-1").flow]


# The profile.


def test_the_profile_view_shows_what_the_rows_name(pay_snap_requirements, pay_aliases):
    view = view_of(
        pay_snap_requirements,
        pay_aliases,
        key_of("profile_controllers", "E-2", "row=1"),
    )
    assert refs_of(view.updates) == ["BU-1"]
    assert refs_of(view.variables) == ["X-1", "X-2"]
    assert all(line.domain for line in view.variables)
    # The controller receives CF-1 and sends IF-1; the entities its flows name show.
    assert {"CF-1", "CF-2", "IF-1", "IF-2"} == set(refs_of(view.flows))
    assert refs_of(view.entities) == ["E-1", "E-3"]
    assert "E-2" not in refs_of(view.entities)


def test_the_profile_view_shows_the_control_flows_a_controller_receives(
    pay_snap_requirements, pay_aliases
):
    flow = next(f for f in pay_snap_requirements.control_flows if f.recipient == "E-3")
    view = view_of(
        pay_snap_requirements,
        pay_aliases,
        key_of("profile_controllers", "E-3", "row=1"),
    )
    assert flow.id in refs_of(view.flows)


# The loop and the enforcement of a constraint.


def test_the_loop_view_shows_the_beliefs_responsibilities_and_holders(
    pay_snap_requirements, pay_aliases
):
    view = view_of(pay_snap_requirements, pay_aliases, key_of(LOOP, "X-1"))
    assert refs_of(view.vulnerabilities) == ["V-1"]
    assert refs_of(view.beliefs) == ["B-1", "B-2"]
    assert refs_of(view.updates) == ["BU-1", "BU-2"]
    assert set(refs_of(view.responsibilities)) == {"R-1", "R-2"}
    held = {(h.responsibility, h.holder) for h in view.holders}
    assert held == {("R-1", "E-1"), ("R-2", "E-2")}
    assert all(h.name and h.share for h in view.holders)


def test_the_loop_view_shows_every_vulnerability_that_names_the_variable(
    pay_snap_requirements, pay_aliases
):
    snap = pay_snap_requirements
    named = [v.id for v in snap.vulnerabilities if "X-1" in v.about]
    view = view_of(snap, pay_aliases, key_of(LOOP, "X-1"))
    assert refs_of(view.vulnerabilities) == named


def test_the_enforcement_view_shows_the_responsibilities_that_trace_to_the_constraint(
    pay_snap_requirements, pay_aliases
):
    key = key_of("assess_constraint_enforcement", "SC-1")
    view = view_of(pay_snap_requirements, pay_aliases, key)
    traced = [
        r.id for r in pay_snap_requirements.responsibilities if "SC-1" in r.traces_to
    ]
    assert traced and set(traced) <= set(refs_of(view.responsibilities))
    issued = {
        a.id for a in pay_snap_requirements.control_actions if a.issuer in set(traced)
    }
    assert issued <= set(refs_of(view.actions))
    assert refs_of(view.vulnerabilities) == ["V-1"]
    assert {h.responsibility for h in view.holders} >= set(traced)
    assert view.beliefs == () and view.updates == ()


# The coordination questions.


def test_a_coordination_action_shows_its_effect_claims_and_the_variables_at_risk(
    pay_snap_requirements, pay_aliases
):
    key = key_of(COORDINATION, "CA-1+F-1+V-1", "action_function_vulnerability")
    view = view_of(pay_snap_requirements, pay_aliases, key)
    assert view.effects and {c.attribute for c in view.effects} == {"effect"}
    assert refs_of(view.variables) == ["X-1"]
    assert view.variables[0].domain


def test_a_shared_process_model_shows_the_beliefs_and_what_updates_them(
    pay_snap_requirements, pay_aliases
):
    key = key_of(COORDINATION, "X-2", "shared_process_model")
    view = view_of(pay_snap_requirements, pay_aliases, key)
    shown = set(refs_of(view.records))
    assert {"B-1", "R-2", "E-2", "BU-1", "IF-1"} <= shown
    assert refs_of(view.variables) == ["X-2"]


def test_a_controller_with_several_processes_shows_what_it_issues_and_reaches(
    pay_snap_requirements, pay_aliases
):
    key = key_of(COORDINATION, "E-2", "multi_process")
    shown = set(refs_of(view_of(pay_snap_requirements, pay_aliases, key).records))
    assert {"R-2", "CA-1", "CA-3", "CF-1", "E-3"} <= shown


def test_a_shared_responsibility_shows_its_share_and_the_holders_by_name(
    pay_snap_requirements, pay_aliases
):
    snap = pay_snap_requirements
    snap = with_replaced(
        snap, get(snap, "RAL-1").model_copy(update={"share": "shared", "rev": 1})
    )
    key = key_of(COORDINATION, "R-1", "shared_responsibility")
    view = view_of(snap, pay_aliases, key)
    allocation = next(r for r in view.records if r.ref == "RAL-1")
    assert allocation.detail == "shared"
    holder = next(r for r in view.records if r.ref == "E-1")
    assert holder.text


def test_the_coordination_sentences_are_an_extension(
    pay_snap_requirements, pay_aliases
):
    key = key_of(COORDINATION, "R-1", "shared_responsibility")
    plain = view_of(pay_snap_requirements, pay_aliases, key)
    wide = view_of(pay_snap_requirements, pay_aliases, key, frozenset({"spans"}))
    assert plain.spans is None and wide.spans
    assert by_name(COORDINATION).allowed_extensions == ("other_controllers", "spans")
    assert view_ids(
        pay_snap_requirements, COORDINATION, key, frozenset({"spans"})
    ).spans


# The review.


def test_the_review_view_shows_the_share_of_an_allocation(
    pay_snap_requirements, pay_aliases
):
    view = view_of(
        pay_snap_requirements, pay_aliases, key_of("review_control_structure", "x")
    )
    allocation = next(i for i in view.structure if i.ref == "RAL-1")
    assert allocation.detail == "sole"


# The ids an answer can cite.

KEYS = (
    ("identify_beliefs", "R-2", ""),
    ("identify_belief_updates", "B-1", ""),
    ("trace_control_paths", "CA-1", ""),
    ("assess_belief_updates", "BU-1", ""),
    ("profile_controllers", "E-2", "row=1"),
    ("assess_loop_conditions", "X-1", ""),
    ("assess_constraint_enforcement", "SC-1", ""),
    ("assess_coordination", "CA-1+F-1+V-1", "action_function_vulnerability"),
    ("assess_coordination", "R-1", "shared_responsibility"),
    ("assess_coordination", "X-2", "shared_process_model"),
    ("assess_coordination", "E-2", "multi_process"),
    ("review_control_structure", "control_structure", ""),
)
# The answers whose sentences are an extension: they cite none by default.
SENTENCES_OFFERED = {
    "assess_loop_conditions",
    "assess_constraint_enforcement",
    "assess_coordination",
}


@pytest.mark.parametrize(("action", "subject", "scope"), KEYS)
def test_each_namespace_an_answer_cites_has_an_alias_in_the_default_view(
    pay_snap_requirements, action, subject, scope
):
    spec = by_name(action)
    refs = view_ids(
        pay_snap_requirements, spec.view, key_of(action, subject, scope), frozenset()
    )
    shown = {
        "element": refs.elements,
        "span": refs.spans,
        "tool": refs.tools,
        "tool_arg": refs.tool_args,
        "risk": refs.risks,
    }
    cited = {f.namespace for f in reference_fields(spec.answer.content)}
    missing = {ns for ns in cited if not shown.get(ns, True)}
    assert missing == ({"span"} if action in SENTENCES_OFFERED else set())


def test_the_review_view_names_every_record_a_review_may_edit(pay_snap_requirements):
    snap = pay_snap_requirements
    refs = view_ids(
        snap,
        "review_control_structure",
        key_of("review_control_structure", "control_structure"),
        frozenset(),
    )
    editable = {
        r.id
        for table in (
            snap.entities,
            snap.responsibilities,
            snap.allocations,
            snap.responsibility_constraints,
            snap.control_actions,
            snap.control_flows,
        )
        for r in table
    }
    assert editable <= refs.elements


def test_the_variables_and_flows_an_update_assessment_cites_are_shown(
    pay_snap_requirements,
):
    refs = view_ids(
        pay_snap_requirements,
        BELIEF_FAMILY,
        key_of("assess_belief_updates", "BU-1"),
        frozenset(),
    )
    snap = pay_snap_requirements
    assert {v.id for v in snap.variables} <= refs.elements
    assert {a.id for a in snap.control_actions if a.issuer == "R-2"} <= refs.elements
    assert get(snap, "BU-1").flow in refs.elements


def test_the_path_answer_can_cite_every_entity_and_variable(pay_snap_requirements):
    refs = view_ids(
        pay_snap_requirements,
        BELIEF_FAMILY,
        key_of("trace_control_paths", "CA-1"),
        frozenset(),
    )
    snap = pay_snap_requirements
    assert {e.id for e in snap.entities} <= refs.elements
    assert {v.id for v in snap.variables} <= refs.elements


def test_the_loop_answer_can_cite_what_it_shows_as_satisfying_a_condition(
    pay_snap_requirements,
):
    refs = view_ids(pay_snap_requirements, LOOP, key_of(LOOP, "X-1"), frozenset())
    assert {"R-1", "R-2", "CA-1", "CA-2", "B-1", "B-2", "CF-1", "IF-1"} <= refs.elements
