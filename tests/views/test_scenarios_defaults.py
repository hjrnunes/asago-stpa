"""Tests for what the views of the scenario families show without being asked.

Each question reads what its template says the view shows, and every id the reply
may cite is an element of the view, so its alias resolves.
"""

from asago_stpa.aliasing import build_alias_table
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.scenarios import LossScenario
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.views.project import project, view_ids


def view_of(snap: Snapshot, family: str, action: str, subject: str, scope="", ext=()):
    """The view of a question and the elements and spans its aliases stand for."""
    key = QuestionKey(action=action, subject=subject, scope=scope)
    refs = view_ids(snap, family, key, frozenset(ext))
    table = build_alias_table(snap, refs)
    return project(snap, family, key, table, frozenset(ext)), refs


def refs_of(items) -> list[str]:
    return [i.ref for i in items]


# What the controller can know.


def test_the_beliefs_of_the_knowledge_question_are_those_about_the_variable(
    pay_snap_requirements,
):
    family = "assess_context_knowledge"
    view, _ = view_of(pay_snap_requirements, family, family, "UCA-1+X-2")
    assert refs_of(view.beliefs) == ["B-1"]
    assert refs_of(view.updates) == ["BU-1"]
    assert refs_of(view.flows) == ["IF-1"]
    assert [(i.ref, i.text) for i in view.items] == [("II-1", "supplier names")]
    other, _ = view_of(pay_snap_requirements, family, family, "UCA-1+X-3")
    assert other.beliefs == () and other.updates == () and other.flows == ()


def test_the_updates_of_the_knowledge_question_resolve(pay_snap_requirements):
    family = "assess_context_knowledge"
    _, refs = view_of(pay_snap_requirements, family, family, "UCA-1+X-2")
    assert {"B-1", "BU-1", "IF-1", "II-1"} <= set(refs.elements)


# The vulnerabilities no unsafe control action cites.


def test_the_uncited_question_shows_the_variables_and_the_actions(
    pay_snap_requirements,
):
    family = "explain_uncited_vulnerabilities"
    view, refs = view_of(pay_snap_requirements, family, family, "V-5")
    assert refs_of(view.variables) == ["X-4"]
    assert refs_of(view.actions) == ["CA-1", "CA-2", "CA-3"]
    assert {"CA-1", "CA-2", "CA-3", "X-4"} <= set(refs.elements)


# The decision of the controller.


def decision(snap, component):
    return view_of(
        snap,
        "explain_controller_causes",
        "explain_controller_decision",
        "SD-1",
        f"component={component}",
    )


def test_the_responsibility_component_shows_the_responsibility_and_its_constraints(
    pay_snap_requirements,
):
    view, refs = decision(pay_snap_requirements, "A")
    assert view.responsibilities[0].ref == "R-2"
    assert view.responsibilities[0].text
    assert refs_of(view.constraints) == ["RC-1"]
    assert view.variables is None and view.updates is None
    assert {"R-2", "RC-1"} <= set(refs.elements)


def test_the_belief_components_show_the_variables_and_the_updates(
    pay_snap_requirements,
):
    for component in ("C", "D"):
        view, _ = decision(pay_snap_requirements, component)
        assert refs_of(view.variables) == ["X-1", "X-2"]
        assert refs_of(view.updates) == ["BU-1"]
        assert view.responsibilities is None and view.constraints is None
        assert view.other_controller_actions is None


def test_the_other_components_show_neither(pay_snap_requirements):
    view, _ = decision(pay_snap_requirements, "B")
    assert view.responsibilities is None and view.variables is None
    assert view.updates is None and view.other_controller_actions is None


def test_the_question_about_an_update_shows_the_updates_and_the_other_controllers(
    pay_snap_requirements,
):
    view, refs = view_of(
        pay_snap_requirements,
        "explain_controller_causes",
        "explain_belief_update",
        "SD-1+B-1",
        "update=not_updated",
    )
    assert refs_of(view.updates) == ["BU-1"]
    assert refs_of(view.variables) == ["X-1", "X-2"]
    assert [(a.ref, a.controller) for a in view.other_controller_actions] == [
        ("CA-2", "E-1")
    ]
    assert {"BU-1", "CA-2", "E-1", "X-1"} <= set(refs.elements)


# The information the controller receives.

INFORMATION = "explain_information_causes"


def test_the_question_about_an_attack_shows_the_actors_and_their_access(
    pay_snap_requirements,
):
    view, refs = view_of(
        pay_snap_requirements,
        INFORMATION,
        "consider_attacked_information",
        "SD-2",
        "flow=IF-2",
    )
    assert refs_of(view.actors) == ["A-1"]
    assert view.actors[0].detail == "counterparty"
    assert [(c.ref, c.attribute) for c in view.access_evidence] == [("CL-7", "access")]
    assert "Anyone can send mail" in " ".join(s.text for s in view.spans)
    assert "A-1" in refs.elements


def test_the_other_questions_about_information_show_no_actors(pay_snap_requirements):
    view, _ = view_of(
        pay_snap_requirements, INFORMATION, "explain_misleading_information", "SD-2"
    )
    assert view.actors is None and view.access_evidence is None
    assert view.spans is None


def test_the_questions_about_information_name_the_ends_of_the_flows(
    pay_snap_requirements,
):
    view, refs = view_of(
        pay_snap_requirements, INFORMATION, "explain_misleading_information", "SD-2"
    )
    assert [(e.ref, e.text) for e in view.ends] == [
        ("E-1", "owner"),
        ("E-2", "assistant"),
    ]
    assert {"E-1", "E-2"} <= set(refs.elements)


def test_a_marked_question_shows_what_the_step_that_marked_it_named(
    pay_snap_requirements,
):
    view, refs = view_of(
        pay_snap_requirements,
        INFORMATION,
        "check_information_causes",
        "SD-2",
        "scheduled=R-2:category=sensors",
    )
    assert view.scheduled.ref == "R-2"
    assert "R-2" in refs.elements
    plain, _ = view_of(
        pay_snap_requirements,
        INFORMATION,
        "check_information_causes",
        "SD-2",
        "cause=incorrect",
    )
    assert plain.scheduled is None


# The control path and the controlled process.

PATH = "explain_path_and_process_causes"


def test_the_question_about_the_process_shows_the_process(pay_snap_requirements):
    view, refs = view_of(
        pay_snap_requirements,
        PATH,
        "explain_process_behaviour",
        "SD-4",
        "case=does_not_respond",
    )
    assert [(e.ref, e.kind) for e in view.process] == [("E-3", "Entity")]
    assert "E-3" in refs.elements


def test_a_marked_question_about_the_path_shows_the_controller(pay_snap_requirements):
    view, _ = view_of(
        pay_snap_requirements,
        PATH,
        "explain_control_path",
        "SD-3",
        "scheduled=E-2:row=2",
    )
    assert view.scheduled.ref == "E-2"


# The assembly of the loss scenarios.

ASSEMBLY = "assemble_scenarios"


def test_the_assembly_shows_the_vulnerabilities_and_how_each_factor_arises(
    pay_snap_requirements,
):
    view, refs = view_of(pay_snap_requirements, ASSEMBLY, ASSEMBLY, "UCA-1")
    assert [(v.ref, v.text) for v in view.vulnerabilities] == [
        ("V-1", "The assistant pays an unapproved invoice.")
    ]
    details = {f.ref: f.detail for f in view.factors}
    assert details["FAC-1"] == "adversarial, failure"
    assert details["FAC-2"] == "agent_flaw, failure"
    assert details["FAC-4"] == "environment, as specified"
    assert "V-1" in refs.elements
    assert view.spans is None


def test_the_other_causes_offer_the_sentences_of_the_use_case(pay_snap_requirements):
    asked, _ = view_of(
        pay_snap_requirements, ASSEMBLY, "identify_other_causes", "SD-1", ext=("spans",)
    )
    plain, _ = view_of(pay_snap_requirements, ASSEMBLY, "identify_other_causes", "SD-1")
    assert asked.spans and plain.spans is None


# The requirements.

REQUIREMENTS = "derive_requirements"


def open_scenario(snap: Snapshot) -> Snapshot:
    return with_added(
        snap,
        LossScenario(
            id="LS-9",
            seeds=("SD-1",),
            vulnerabilities=("V-1",),
            requires=("FAC-3",),
            alternatives=(),
            timing=None,
            assumptions=(),
            mode="failure",
            status="open",
            reason="The factors do not make a whole scenario.",
        ),
    )


def test_the_requirements_of_a_cluster_rest_on_its_refined_scenarios(
    pay_snap_requirements,
):
    snap = open_scenario(pay_snap_requirements)
    view, _ = view_of(snap, REQUIREMENTS, "derive_requirements_for_ucas", "UCA-1")
    assert [s.ref for s in view.scenarios] == ["LS-1", "LS-2", "LS-3"]


def test_a_scenario_line_names_the_factors_it_joins_and_its_mode(pay_snap_requirements):
    view, refs = view_of(
        pay_snap_requirements, REQUIREMENTS, "derive_requirements_for_ucas", "UCA-1"
    )
    by_ref = {s.ref: s for s in view.scenarios}
    assert by_ref["LS-1"].requires == ("FAC-1", "FAC-2")
    assert by_ref["LS-1"].mode == "failure"
    assert by_ref["LS-3"].mode == "as_specified"
    assert {"LS-1", "FAC-1", "FAC-4"} <= set(refs.elements)


def test_the_question_about_observability_shows_the_sentences_it_rests_on(
    pay_snap_requirements,
):
    view, refs = view_of(
        pay_snap_requirements, REQUIREMENTS, "assess_requirement_observability", "REQ-2"
    )
    assert view.spans
    assert all(s.text for s in view.spans)
    plain, _ = view_of(
        pay_snap_requirements, REQUIREMENTS, "derive_requirements_for_ucas", "UCA-1"
    )
    assert plain.spans is None
